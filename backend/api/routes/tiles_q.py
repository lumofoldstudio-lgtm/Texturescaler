"""``POST /api/v1/tiles-q-compose`` — Kacheln-Q-Modus-Endpoint.

Pipeline:

1. Multipart-Body parsen: ``source`` (Sample-Foto), ``params``
   (:class:`backend.api.schemas.tiles_q.TilesQComposeRequest` als JSON-
   String).
2. Sample laden (:func:`backend.utils.image_io.load_image`).
3. Crop-Rect gegen Sample-Dimensionen validieren (out-of-bounds → 400).
5. **Constraint** prüfen: ``patch_px <= min(tile_h_px, tile_w_px) // 2``. Verstoss → 400 mit
   Hinweis.
6. ``overlap_px`` aus ``patch_px`` ableiten.
7. :func:`backend.core.tile_compose_q.compose_tiles_q` rufen —
   orchestriert Grid-Komposition, Naht-Masken-Ableitung, Quilting-Lauf,
   Mask-Clipping.
8. Komposit als PNG + Sidecar-JSON unter
   ``$TEMP/texturescaler-masters/<master_id>/`` persistieren. Schreib-
   Reihenfolge: **JSON zuerst, dann PNG** (Crash-Recovery — analog
   :mod:`backend.api.routes.tiles` und :mod:`backend.api.routes.compose`).

Master-Storage teilt sich die Wurzel mit Compose- und Tiles-Route. Die GET-Endpoints
``/api/v1/master/{id}`` und ``/api/v1/master/{id}/meta`` aus :mod:`backend.api.routes.compose`
greifen generisch über die UUID4-hex-ID; das Tiles-Q-Sidecar liest sich strukturell
unterschiedlich vom Sidecar (``patch_px``/``tolerance`` statt ``soft_edge``), aber beide JSONs
werden vom UI-Lesepfad anhand des Modus disambiguiert (nicht anhand eines Disk-Diskriminators).

Endpoint ist **synchron** wie :mod:`backend.api.routes.tiles`: Quilting auf 2x2-Komposit bei
512-px-Kachel läuft in wenigen Sekunden auf CPU (vier Naht-Streifen je ein paar Patches). Kein
LaMa-Modell-Handle — :func:`compose_tiles_q` braucht nur die Eingangskachel als Patch-Quelle.
Cancel-Token bleibt im Core-Vertrag verfügbar; der Endpoint reicht aktuell ``None`` durch.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api` und darf
:mod:`backend.core` und :mod:`backend.utils` importieren. Kein
LaMa-Pipeline-Factory-Hook nötig — der Quilting-Pfad ist
**modell-frei**, ein Mock-Anker für Tests entfällt.
"""

from __future__ import annotations

import logging
from typing import Annotated

import numpy as np
from fastapi import APIRouter, File, Form, UploadFile

from backend.api.routes._shared import (
    COMPOSITE_BYTES_PER_PX,
    check_composite,
    new_id,
    now_iso,
    parse_params,
    persist_master,
    process_upload,
    resize_to_tile,
    sanitize_filename,
    to_cell_spec,
)
from backend.api.routes.tiles import load_baked_cell, persist_cell, run_tiles_cell_fill
from backend.api.schemas.tiles_q import (
    CellTransform,
    CropRectAB,
    TilesQCellFillRequest,
    TilesQCellFillResponse,
    TilesQComposeRequest,
    TilesQComposeResponse,
    TilesQMasterMetadata,
)
from backend.core.quilting import QuiltError
from backend.core.seamless_offset import OffsetError
from backend.core.tile_compose_q import compose_tiles_q

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tiles-q"])


# --- Worker -----------------------------------------------------------------


def _derive_overlap_px(patch_px: int) -> int:
    """Wir senken den Mindest-Overlap auf 4 — bei ``patch_px >= 32`` greift der ``// 4``-Zweig
    sowieso, in der Praxis ist der Unterschied unsichtbar. Die Heuristik bleibt deterministisch und
    braucht keinen UI-Hebel.
    """
    return max(4, patch_px // 4)


def run_tiles_q_compose(
    sample: np.ndarray,
    *,
    crop: CropRectAB,
    tile_w_px: int,
    tile_h_px: int,
    grid: list[CellTransform],
    seam_width_px: int,
    patch_px: int,
    tolerance: float,
    seed: int,
) -> np.ndarray:
    """Pipeline-Worker für ``POST /tiles-q-compose``.

    Wirft :class:`ValueError` (vom Endpoint zu RFC-7807-400 gemappt), wenn das Crop-Rect außerhalb
    des Samples liegt oder der Constraint verletzt wird. :class:`OffsetError` ist
    ``ValueError``-Subklasse und propagiert direkt; :class:`QuiltError` ist ``Exception``-Subklasse
    — der Endpoint fasst ihn unten explizit als ``ValueError`` neu, damit der globale
    RFC-7807-Handler greift.

    :returns: Komposit als ``uint8``-Array ``(M*tile_h_px, N*tile_w_px, 3)``.
    """
    h_src, w_src = sample.shape[:2]
    if crop.x + crop.w > w_src or crop.y + crop.h > h_src:
        raise ValueError(
            f"crop ({crop.x}, {crop.y}, w={crop.w}, h={crop.h}) liegt außerhalb "
            f"des Sample-Bildes ({w_src}x{h_src})."
        )

    cropped = sample[crop.y : crop.y + crop.h, crop.x : crop.x + crop.w]
    cropped = np.ascontiguousarray(cropped)

    tile = resize_to_tile(cropped, tile_h_px, tile_w_px)

    # Explizite Prüfung mit lesbarer Message, damit die 400-Antwort dem User klar sagt, was er
    # ändern muss (Slider-Range). :func:`fill_with_quilting._validate_inputs` würde ebenfalls
    # werfen, aber ohne den Bezug zur Tile-Achse.
    max_patch_px = min(tile_h_px, tile_w_px) // 2
    if patch_px > max_patch_px:
        raise ValueError(
            f"patch_px ({patch_px}) überschreitet min(tile_h_px, tile_w_px) // 2 "
            f"({max_patch_px}). Naht-Streifen würde in übernächste Zelle ragen."
        )

    # Gebackene Per-Zellen-Raster (``filled_cell_id``) aus dem geteilten Cell-Pool laden und an
    # ``compose_tiles_q`` → ``compose_grid`` durchreichen. Stale/ungueltige IDs werfen ValueError
    # (→ 400). 1:1 zu :func:`backend.api.routes.tiles.run_tiles_compose`.
    baked: dict[tuple[int, int], np.ndarray] = {
        (cell.row, cell.col): load_baked_cell(cell.filled_cell_id, tile_h_px, tile_w_px)
        for cell in grid
        if cell.filled_cell_id is not None
    }

    overlap_px = _derive_overlap_px(patch_px)
    layout = [to_cell_spec(cell) for cell in grid]
    composite = compose_tiles_q(
        tile,
        layout,
        seam_width_px=seam_width_px,
        patch_px=patch_px,
        overlap_px=overlap_px,
        tolerance=tolerance,
        seed=seed,
        baked=baked or None,
    )
    return composite


# --- Endpoint ---------------------------------------------------------------


@router.post("/tiles-q-compose", response_model=TilesQComposeResponse, status_code=200)
async def post_tiles_q_compose(
    source: Annotated[UploadFile, File(description="Sample-Foto (PNG/JPEG/...).")],
    params: Annotated[str, Form(description="TilesQComposeRequest als JSON-String.")],
) -> TilesQComposeResponse:
    """Komponiert ein M x N-Grid mit Image-Quilting-Naht-Filler.

    Synchron: ``POST`` blockiert je nach Komposit-Größe und ``patch_px`` einige Sekunden
    (Quilting auf 2x2-Komposit, 512²-Kachel, ``patch_px=128`` ~1-3 s) und liefert ``200`` mit
    :class:`TilesQComposeResponse`.
    """
    parsed = parse_params(params, TilesQComposeRequest)
    # Vor dem Laden der gebackenen Zellen prüfen — die kämen sonst schon
    # vollständig in den Speicher, bevor der Core das Limit sieht.
    need = check_composite(parsed.grid, parsed.tile_h_px, parsed.tile_w_px)

    def _work(sample: np.ndarray) -> TilesQMasterMetadata:
        try:
            composite = run_tiles_q_compose(
                sample,
                crop=parsed.crop,
                tile_w_px=parsed.tile_w_px,
                tile_h_px=parsed.tile_h_px,
                grid=parsed.grid,
                seam_width_px=parsed.seam_width_px,
                patch_px=parsed.patch_px,
                tolerance=parsed.tolerance,
                seed=parsed.seed,
            )
        except OffsetError as exc:
            raise ValueError(f"tiles-q-compose: Komposition scheiterte: {exc}") from exc
        except QuiltError as exc:
            # QuiltError ist keine ValueError-Subklasse; der globale Handler
            # in :mod:`backend.main` fängt nur ValueError.
            raise ValueError(f"tiles-q-compose: Quilting scheiterte: {exc}") from exc
        composite_h_px, composite_w_px = composite.shape[:2]
        metadata = TilesQMasterMetadata(
            master_id=new_id(),
            tile_w_px=parsed.tile_w_px,
            tile_h_px=parsed.tile_h_px,
            composite_w_px=composite_w_px,
            composite_h_px=composite_h_px,
            crop_rect=parsed.crop,
            grid=parsed.grid,
            seam_width_px=parsed.seam_width_px,
            patch_px=parsed.patch_px,
            tolerance=parsed.tolerance,
            source_filename=sanitize_filename(source.filename),
            seed=parsed.seed,
            created_at=now_iso(),
        )
        persist_master(composite, metadata)
        return metadata

    metadata = await process_upload(source, _work, extra_bytes=need, what="Das Kachel-Komposit")
    master_id = metadata.master_id

    return TilesQComposeResponse(
        master_id=master_id,
        master_url=f"/api/v1/master/{master_id}",
        master_meta_url=f"/api/v1/master/{master_id}/meta",
        tile_w_px=metadata.tile_w_px,
        tile_h_px=metadata.tile_h_px,
        composite_w_px=metadata.composite_w_px,
        composite_h_px=metadata.composite_h_px,
        crop_rect=metadata.crop_rect,
        grid=metadata.grid,
        seam_width_px=metadata.seam_width_px,
        patch_px=metadata.patch_px,
        tolerance=metadata.tolerance,
        source_filename=metadata.source_filename,
        seed=metadata.seed,
        created_at=metadata.created_at,
    )


@router.post("/tiles-q-cell-fill", response_model=TilesQCellFillResponse, status_code=200)
async def post_tiles_q_cell_fill(
    source: Annotated[UploadFile, File(description="Sample-Foto (PNG/JPEG/...).")],
    params: Annotated[str, Form(description="TilesQCellFillRequest als JSON-String.")],
) -> TilesQCellFillResponse:
    """Backt **eine** Q-Zelle: Transform + Quilting-Void-Füllung.

    Das „Ecken füllen" der Kacheln-(Q)-Pipeline. Dünner Q-Endpoint, der den **geteilten**,
    modus-agnostischen Worker :func:`backend.api.routes.tiles.run_tiles_cell_fill` ruft — derselbe
    Quilting-Void-Fill wie auf der KI-Seite, **kein** LaMa. Das Raster landet im geteilten
    Cell-Pool; ``cell_url`` zeigt auf den geteilten GET ``/api/v1/tiles-cell/{id}`` (kein eigener
    Q-GET nötig). Das Frontend trägt ``cell_id`` später als ``filled_cell_id`` im
    ``tiles-q-compose``-Request.

    Synchron; bei ungültigem Body, out-of-bounds-Crop oder Core-Vertragsbruch
    ``400`` mit RFC-7807-:class:`ProblemDetail` (``ValueError``-Handler in
    :mod:`backend.main`).
    """
    parsed = parse_params(params, TilesQCellFillRequest)
    cell_id = new_id()

    def _work(sample: np.ndarray) -> None:
        try:
            raster = run_tiles_cell_fill(
                sample,
                crop=parsed.crop,
                tile_w_px=parsed.tile_w_px,
                tile_h_px=parsed.tile_h_px,
                cell=parsed.cell,
                base_seed=parsed.seed,
            )
        except OffsetError as exc:
            raise ValueError(f"tiles-q-cell-fill: Render scheiterte: {exc}") from exc
        except QuiltError as exc:
            raise ValueError(f"tiles-q-cell-fill: Quilting scheiterte: {exc}") from exc
        persist_cell(raster, cell_id)

    await process_upload(
        source,
        _work,
        extra_bytes=parsed.tile_w_px * parsed.tile_h_px * COMPOSITE_BYTES_PER_PX,
        what="Das Füllen der Zelle",
    )

    return TilesQCellFillResponse(
        cell_id=cell_id,
        cell_url=f"/api/v1/tiles-cell/{cell_id}",
        tile_w_px=parsed.tile_w_px,
        tile_h_px=parsed.tile_h_px,
        cell=parsed.cell,
        seed=parsed.seed,
        created_at=now_iso(),
    )
