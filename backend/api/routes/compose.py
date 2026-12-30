"""``POST /api/v1/compose`` — Single-Tile-Composer-Endpoint.

Pipeline:

1. Multipart-Body parsen: ``source`` (Sample-Foto), ``params``
   (:class:`backend.api.schemas.compose.ComposeRequest` als JSON-String).
2. Sample laden (``backend.utils.image_io.load_image``).
3. Crop-Rect gegen Sample-Dimensionen validieren (out-of-bounds → 400).
4. Sample auf das quadratische Crop reduzieren.
5. Crop isotrop auf 512² resampeln (Aspekt ist konstruktiv 1:1) — diesen
   Schritt übernimmt :func:`backend.core.seamless_offset.generate_seamless_tile`
   intern via ``_compute_target_size``/``_resize_to_target``.
6. Offset + LaMa + undo_offset via :func:`generate_seamless_tile`.
7. **Master-Upscale Schritt 1**: die 512²-Master auf ``crop.size``-Pixel hochskalieren, damit die
   Master-Pixel-Dichte zur Sample-Pixel-Dichte passt. Schritt 2 (Output-Pixel-Dichte-Anpassung)
   wandert in :func:`backend.api.routes.generate.run_generate_job`.
8. Master als PNG + Sidecar-JSON unter ``$TEMP/texturescaler-masters/<master_id>/`` persistieren.
   Schreib-Reihenfolge: **JSON zuerst, dann PNG**.

Endpoint ist **synchron**: LaMa auf 512² braucht ~50-100 MB RAM und läuft auf CPU in ~1-3 s. Kein
Job-Pool nötig (kein WebSocket-Progress, kein Cancel-Token-Polling) — die Compose-Operation ist
eine einzelne LaMa-Inferenz, der gesamte ``POST`` blockiert kurz.

GET-Pendant: :func:`get_master` und :func:`get_master_meta` liefern PNG
bzw. Sidecar-JSON. Beide validieren das ``master_id``-Format gegen
UUID4-hex, bevor sie die Disk anfassen — verhindert Path-Traversal
über präparierte IDs.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api` und darf
:mod:`backend.core` und :mod:`backend.utils` importieren. LaMa-Pipeline-
Factory-Hook (analog :mod:`backend.api.routes.generate`) liegt
modul-lokal, damit Tests die echte ONNX-Pipeline durch einen Mock
ersetzen können, ohne die Pipeline der Generate-Route mitzubeeinflussen.
"""

from __future__ import annotations

import logging
from typing import Annotated

import cv2
import numpy as np
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, Response

from backend.api.lama import LAMA_BYTES, get_lama
from backend.api.routes._shared import (
    HEX_ID_PATTERN,
    master_paths,
    new_id,
    now_iso,
    parse_params,
    persist_master,
    process_upload,
    sanitize_filename,
)
from backend.api.schemas.compose import (
    ComposeRequest,
    ComposeResponse,
    CropRect,
    MasterMetadata,
)
from backend.api.schemas.errors import problem_response
from backend.api.workspace import mark_used
from backend.core.lama_filler import LamaSession
from backend.core.seamless_offset import (
    MIN_SIDE_PX,
    OffsetError,
    generate_seamless_tile,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["compose"])

# --- Worker -----------------------------------------------------------------


def _resize_isotropic(image: np.ndarray, target_size: int) -> np.ndarray:
    """Resamplet ein quadratisches ``image`` isotrop auf ``target_size``.

    Lanczos beim Upscale, Area beim Downscale (gleiche Heuristik wie
    :func:`backend.core.seamless_offset._resize_to_target` und
    :func:`backend.utils.image_io.resize_for_preview`).
    """
    src_size = image.shape[0]
    if src_size == target_size:
        return image.copy()
    interp = cv2.INTER_LANCZOS4 if target_size > src_size else cv2.INTER_AREA
    return cv2.resize(image, (target_size, target_size), interpolation=interp)


def run_compose(
    source: np.ndarray,
    crop: CropRect,
    master_cm: float,
    *,
    seed: int,
    seam_width_pct: float,
    seam_width_px: tuple[int, int] | None,
    pipeline: LamaSession,
) -> np.ndarray:
    """Pipeline-Worker für ``POST /compose``.

    Wirft :class:`ValueError` (vom Endpoint zu RFC-7807-400 gemappt),
    wenn das Crop-Rect außerhalb des Samples liegt oder
    :func:`generate_seamless_tile` einen Vertragsbruch meldet
    (:class:`OffsetError` ist ``ValueError``-Subklasse).

    :param seam_width_px: ``(sw_y, sw_x)``-Override. Wenn gesetzt, überschreibt ``seam_width_pct``
        (Composer-Pixel-Slider).

    :returns: Master-Kachel als ``uint8``-Array
        ``(crop.size, crop.size, 3)`` im Sample-Pixel-Dichte-Raster
        (Master-Upscale Schritt 1).
    """
    h_src, w_src = source.shape[:2]
    if crop.x + crop.size > w_src or crop.y + crop.size > h_src:
        raise ValueError(
            f"crop ({crop.x}, {crop.y}, size={crop.size}) liegt außerhalb des Sample-Bildes "
            f"({w_src}x{h_src})."
        )

    cropped = source[crop.y : crop.y + crop.size, crop.x : crop.x + crop.size]
    # Slicing kann einen non-contiguous View liefern; ``generate_seamless_tile``
    # ruft intern ``np.roll``/``cv2.resize``, die mit Views umgehen, aber
    # eine echte Kopie schützt vor versteckten Side-Effects (z. B. wenn
    # spätere Pipeline-Schritte die Eingabe in-place anfassen).
    cropped = np.ascontiguousarray(cropped)

    # Schritte 2-6 der Pipeline (Resize 512 + apply_offset + Maske + LaMa
    # + undo_offset) macht ``generate_seamless_tile``. Der ``source_cm``-
    # Parameter ist im Algorithmus ohne Wirkung,
    # bekommt aber ``(master_cm, master_cm)`` durchgereicht, damit der
    # Pipeline-Aufruf semantisch konsistent ist.
    master_512 = generate_seamless_tile(
        cropped,
        source_cm=(master_cm, master_cm),
        pipeline=pipeline,
        seed=seed,
        seam_width_pct=seam_width_pct,
        seam_width_px=seam_width_px,
    )
    assert master_512.shape == (MIN_SIDE_PX, MIN_SIDE_PX, 3), (
        f"generate_seamless_tile lieferte unerwartete Shape {master_512.shape} "
        f"(erwartet ({MIN_SIDE_PX}, {MIN_SIDE_PX}, 3))."
    )

    # Master-Upscale Schritt 1: 512 → crop.size. Sample-Pixel-Dichte bleibt erhalten — wenn der
    # User per Pan+Zoom z. B. 1024 Foto-Pixel ins Crop-Quadrat gezogen hat, persistiert der Master
    # mit 1024 px, nicht mit 512.
    return _resize_isotropic(master_512, crop.size)


# --- Endpoints --------------------------------------------------------------


@router.post("/compose", response_model=ComposeResponse, status_code=200)
async def post_compose(
    source: Annotated[UploadFile, File(description="Sample-Foto (PNG/JPEG/...).")],
    params: Annotated[str, Form(description="ComposeRequest als JSON-String.")],
) -> ComposeResponse:
    """Erzeugt eine nahtlose Master-Kachel aus einem quadratischen Crop.

    Synchron: ``POST`` blockiert ~1-3 s (LaMa auf 512²) und liefert
    ``200`` mit :class:`ComposeResponse`. Bei ungültigem Body oder
    out-of-bounds-Crop ``400`` mit RFC-7807-:class:`ProblemDetail`
    (Mapping über den ``ValueError``-Handler in :mod:`backend.main`).
    """
    parsed = parse_params(params, ComposeRequest)

    # Effektive Naht-Breite auflösen: Pixel-Pair gewinnt gegen pct.
    # Schema garantiert per ``_check_seam_width_px_pair``, dass beide
    # Pixel-Felder gleichzeitig gesetzt oder beide ``None`` sind.
    if parsed.seam_width_px_x is not None and parsed.seam_width_px_y is not None:
        seam_width_px: tuple[int, int] | None = (
            parsed.seam_width_px_y,
            parsed.seam_width_px_x,
        )
        effective_px_x = parsed.seam_width_px_x
        effective_px_y = parsed.seam_width_px_y
        effective_pct = round((effective_px_x + effective_px_y) / 2.0) / MIN_SIDE_PX
    else:
        seam_width_px = None
        effective_pct = parsed.seam_width_pct
        effective_px = max(int(round(MIN_SIDE_PX * effective_pct)), 1)
        effective_px_x = effective_px
        effective_px_y = effective_px

    metadata = MasterMetadata(
        master_id=new_id(),
        master_cm=parsed.master_cm,
        master_size_px=parsed.crop.size,
        crop_rect=parsed.crop,
        source_filename=sanitize_filename(source.filename),
        seed=parsed.seed,
        seam_width_pct=effective_pct,
        seam_width_px_x=effective_px_x,
        seam_width_px_y=effective_px_y,
        created_at=now_iso(),
    )

    def _work(sample: np.ndarray) -> None:
        try:
            master = run_compose(
                sample,
                crop=parsed.crop,
                master_cm=parsed.master_cm,
                seed=parsed.seed,
                seam_width_pct=parsed.seam_width_pct,
                seam_width_px=seam_width_px,
                pipeline=get_lama(),
            )
        except OffsetError as exc:
            raise ValueError(f"compose: seamless-tile-Erzeugung scheiterte: {exc}") from exc
        persist_master(master, metadata)

    await process_upload(source, _work, extra_bytes=LAMA_BYTES, what="Die nahtlose Kachel")

    master_id = metadata.master_id
    return ComposeResponse(
        master_id=master_id,
        master_url=f"/api/v1/master/{master_id}",
        master_meta_url=f"/api/v1/master/{master_id}/meta",
        master_cm=metadata.master_cm,
        master_size_px=metadata.master_size_px,
        crop_rect=metadata.crop_rect,
        source_filename=metadata.source_filename,
        seed=metadata.seed,
        seam_width_pct=metadata.seam_width_pct,
        seam_width_px_x=metadata.seam_width_px_x,
        seam_width_px_y=metadata.seam_width_px_y,
        created_at=metadata.created_at,
    )


@router.get("/master/{master_id}", response_class=FileResponse)
async def get_master(master_id: str) -> Response:
    """Liefert das Master-PNG eines per ``POST /compose`` erzeugten Masters.

    Validiert ``master_id`` gegen UUID4-hex, bevor ``Path``-Operationen
    auf den Master-Dir laufen — verhindert Path-Traversal über
    präparierte IDs.
    """
    if not HEX_ID_PATTERN.match(master_id):
        return problem_response(
            status=400,
            type_="/errors/invalid-master-id",
            title="Master-ID ungültig",
            detail=f"Master-ID ``{master_id}`` ist kein UUID4-hex (32 Zeichen).",
        )
    png_path, _ = master_paths(master_id)
    if not png_path.is_file():
        return problem_response(
            status=404,
            type_="/errors/master-not-found",
            title="Master nicht gefunden",
            detail=f"Master-ID ``{master_id}`` ist auf Disk nicht vorhanden.",
        )
    mark_used(png_path.parent)
    filename = f"master-{master_id[:8]}.png"
    return FileResponse(path=png_path, media_type="image/png", filename=filename)


@router.get("/master/{master_id}/meta", response_class=FileResponse)
async def get_master_meta(master_id: str) -> Response:
    """Liefert die Sidecar-JSON eines Masters (``MasterMetadata``-Body)."""
    if not HEX_ID_PATTERN.match(master_id):
        return problem_response(
            status=400,
            type_="/errors/invalid-master-id",
            title="Master-ID ungültig",
            detail=f"Master-ID ``{master_id}`` ist kein UUID4-hex (32 Zeichen).",
        )
    _, json_path = master_paths(master_id)
    if not json_path.is_file():
        return problem_response(
            status=404,
            type_="/errors/master-not-found",
            title="Master-Metadaten nicht gefunden",
            detail=f"Master-Metadaten zu ID ``{master_id}`` sind auf Disk nicht vorhanden.",
        )
    return FileResponse(path=json_path, media_type="application/json")
