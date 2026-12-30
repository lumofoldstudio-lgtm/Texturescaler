"""``POST /api/v1/tiles-compose`` — Kacheln-Modus-Endpoint.

Pipeline:

1. Multipart-Body parsen: ``source`` (Sample-Foto), ``params``
   (:class:`backend.api.schemas.tiles.TilesComposeRequest` als JSON-String).
2. Sample laden (:func:`backend.utils.image_io.load_image`).
3. Crop-Rect gegen Sample-Dimensionen validieren (out-of-bounds → 400).
4. Crop auf die Eingangskachel-Pixelmaße ``(tile_h_px, tile_w_px)``
   resampeln — Lanczos beim Upscale, Area beim Downscale (gleiche
   Heuristik wie :func:`backend.api.routes.compose._resize_isotropic`,
   aber rechteckig).
5. :func:`backend.core.tile_compose.compose_tiles` rufen — orchestriert
   Grid-Komposition, Naht-Masken-Ableitung, Padding auf Vielfaches-von-512,
   LaMa-Inpainting, optional Soft-Edge-Alpha-Blend.
6. Komposit als PNG + Sidecar-JSON unter
   ``$TEMP/texturescaler-masters/<master_id>/`` persistieren. Schreib-
   Reihenfolge: **JSON zuerst, dann PNG** (Crash-Recovery — analog
   :mod:`backend.api.routes.compose`).

Master-Storage teilt sich die Wurzel mit der Compose-Route. Die GET-Endpoints
``/api/v1/master/{id}`` und ``/api/v1/master/{id}/meta`` aus :mod:`backend.api.routes.compose`
greifen generisch über die UUID4-hex-ID; das Tiles-Sidecar liest sich strukturell unterschiedlich
vom Compose-Sidecar, aber beide JSONs werden vom UI-Lesepfad anhand des Modus disambiguiert (nicht
anhand eines Disk-Diskriminators).

Endpoint ist **synchron** wie :mod:`backend.api.routes.compose`: bei einem typischen 2x2-Komposit
auf 1024-px-Kachel läuft :func:`fill_canvas_with_lama` auf einem 2048x2048-Canvas (=16
Sub-Tile-LaMa-Calls a 512x512, ~50-100 MB RAM pro Call) in wenigen Sekunden. Cancel-Token bleibt im
Core-Vertrag verfügbar; der Endpoint reicht aktuell ``None`` durch.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api` und darf
:mod:`backend.core` und :mod:`backend.utils` importieren. LaMa-Pipeline-
Factory-Hook ist modul-lokal (analog Compose/Generate), damit Tests die
echte ONNX-Pipeline durch einen Mock ersetzen können, ohne die anderen
Routen-Factories mitzubeeinflussen. Die Master-Pfad-Konstruktion
(:func:`_master_paths`) wird aus :mod:`backend.api.routes.compose`
importiert — beide Routen teilen sich den gleichen Pool, kein Code-Duplikat.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse, Response

from backend.api.lama import LAMA_BYTES, get_lama
from backend.api.routes._shared import (
    COMPOSITE_BYTES_PER_PX,
    HEX_ID_PATTERN,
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
from backend.api.schemas.errors import problem_response
from backend.api.schemas.tiles import (
    CellTransform,
    CropRectAB,
    TilesCellFillRequest,
    TilesCellFillResponse,
    TilesComposeRequest,
    TilesComposeResponse,
    TilesMasterMetadata,
)
from backend.api.workspace import cells_dir, mark_used
from backend.core.lama_filler import LamaSession
from backend.core.seamless_offset import OffsetError
from backend.core.tile_compose import compose_tiles, render_cell
from backend.utils.image_io import InvalidImageError, load_image, save_image

logger = logging.getLogger(__name__)

router = APIRouter(tags=["tiles"])


# Per-Zellen-Raster-Storage ----------------------------------
#
# Das „Ecken füllen"-Backen persistiert pro Zelle ein gerendertes PNG in
# einem eigenen Pool (getrennt vom Master-Pool — es ist kein Master, sondern
# ein Zwischenraster, das der spätere Compose-Lauf platziert). Alter und
# Größe begrenzt :func:`backend.api.workspace.prune_pool`.


def cell_path(cell_id: str) -> Path:
    """PNG-Pfad für eine geprüfte Cell-ID."""
    return cells_dir() / f"{cell_id}.png"


# --- Worker -----------------------------------------------------------------


def load_baked_cell(cell_id: str, tile_h_px: int, tile_w_px: int) -> np.ndarray:
    """Lädt ein vorab gebackenes Zell-Raster aus dem Cell-Pool.

    Validiert die ID-Form (Path-Traversal-Schutz), lädt das PNG und prüft die
    Slot-Shape. Wirft :class:`ValueError` (Endpoint → 400) bei ungültiger ID,
    fehlender Datei oder Shape-Mismatch — eine stale ``filled_cell_id`` (z. B.
    nach Server-Neustart oder Transform-Änderung) ist ein Client-Fehler.
    """
    if not HEX_ID_PATTERN.match(cell_id):
        raise ValueError(f"filled_cell_id ``{cell_id}`` ist kein UUID4-hex (32 Zeichen).")
    png_path = cell_path(cell_id)
    if not png_path.is_file():
        raise ValueError(
            f"filled_cell_id ``{cell_id}`` ist auf Disk nicht vorhanden "
            "(evtl. abgelaufen oder Server-Neustart) — Zelle neu backen."
        )
    mark_used(png_path)
    try:
        raster = load_image(png_path)
    except InvalidImageError as exc:
        raise ValueError(f"gebackenes Zell-Raster ``{cell_id}`` ist ungültig: {exc}") from exc
    if raster.shape != (tile_h_px, tile_w_px, 3):
        raise ValueError(
            f"gebackenes Zell-Raster ``{cell_id}`` hat Shape {raster.shape}, "
            f"erwartet ({tile_h_px}, {tile_w_px}, 3) — Zelle neu backen."
        )
    return np.ascontiguousarray(raster)


def run_tiles_compose(
    sample: np.ndarray,
    *,
    crop: CropRectAB,
    tile_w_px: int,
    tile_h_px: int,
    grid: list[CellTransform],
    seam_width_px: int,
    soft_edge: bool,
    pipeline: LamaSession,
    base_seed: int = 0,
) -> np.ndarray:
    """Pipeline-Worker für ``POST /tiles-compose``.

    Füllt der Compose-Lauf die Per-Zellen-Voids **nicht** mehr selbst (``fill_voids=False``):
    gedrehte/gezoomte Zellen behalten ihre schwarzen Voids, **außer** sie tragen eine
    ``filled_cell_id`` — dann wird das vorab gebackene Raster (aus ``POST /tiles-cell-fill``)
    platziert. Das „Ecken füllen" ist ein expliziter Per-Zellen-Schritt geworden.

    Wirft :class:`ValueError` (vom Endpoint zu RFC-7807-400 gemappt),
    wenn das Crop-Rect außerhalb des Samples liegt, eine ``filled_cell_id``
    ungueltig/abgelaufen ist oder
    :func:`backend.core.tile_compose.compose_tiles` einen Vertragsbruch
    meldet (:class:`OffsetError` ist ``ValueError``-Subklasse). Wirft
    :class:`backend.core.OperationCancelledError`, wenn ein Cancel-Token
    gesetzt würde — der Endpoint reicht aktuell keines durch, aber der
    Vertrag bleibt im Core-Pfad erhalten (siehe Modul-Header zu Cancel-UI).

    :returns: Komposit als ``uint8``-Array ``(M*tile_h_px, N*tile_w_px, 3)``.
    """
    h_src, w_src = sample.shape[:2]
    if crop.x + crop.w > w_src or crop.y + crop.h > h_src:
        raise ValueError(
            f"crop ({crop.x}, {crop.y}, w={crop.w}, h={crop.h}) liegt außerhalb "
            f"des Sample-Bildes ({w_src}x{h_src})."
        )

    cropped = sample[crop.y : crop.y + crop.h, crop.x : crop.x + crop.w]
    # ``np.ascontiguousarray`` schützt vor stride-View-Side-Effects in
    # nachgelagerten cv2-Aufrufen (gleicher Defensiv-Schritt wie in
    # :func:`backend.api.routes.compose.run_compose`).
    cropped = np.ascontiguousarray(cropped)

    tile = resize_to_tile(cropped, tile_h_px, tile_w_px)

    baked: dict[tuple[int, int], np.ndarray] = {
        (cell.row, cell.col): load_baked_cell(cell.filled_cell_id, tile_h_px, tile_w_px)
        for cell in grid
        if cell.filled_cell_id is not None
    }

    layout = [to_cell_spec(cell) for cell in grid]
    composite = compose_tiles(
        tile,
        layout,
        seam_width_px=seam_width_px,
        soft_edge=soft_edge,
        pipeline=pipeline,
        base_seed=base_seed,
        fill_voids=False,
        baked=baked or None,
    )
    return composite


def run_tiles_cell_fill(
    sample: np.ndarray,
    *,
    crop: CropRectAB,
    tile_w_px: int,
    tile_h_px: int,
    cell: CellTransform,
    base_seed: int = 0,
) -> np.ndarray:
    """Pipeline-Worker für ``POST /tiles-cell-fill``.

    Rendert **eine** Zelle inkl. Quilting-Void-Füllung — die „Ecken
    füllen"-Stufe der 3-Stufen-Pipeline. Crop + Resampling sind identisch
    zu :func:`run_tiles_compose`; statt eines ganzen Grids geht genau eine
    :class:`CellTransform` durch :func:`backend.core.tile_compose.render_cell`.
    ``cell.row``/``cell.col`` bestimmen die Seed-Ableitung, sodass das Raster
    bit-identisch zum entsprechenden Slot eines vollen Compose-Laufs ist.

    Wirft :class:`ValueError` (Endpoint → RFC-7807-400), wenn das Crop-Rect
    außerhalb des Samples liegt oder :func:`render_cell` einen Vertragsbruch
    meldet (:class:`OffsetError` ist ``ValueError``-Subklasse).

    :returns: gerendertes Zell-Raster als ``uint8``-Array.
    """
    h_src, w_src = sample.shape[:2]
    if crop.x + crop.w > w_src or crop.y + crop.h > h_src:
        raise ValueError(
            f"crop ({crop.x}, {crop.y}, w={crop.w}, h={crop.h}) liegt außerhalb "
            f"des Sample-Bildes ({w_src}x{h_src})."
        )

    cropped = np.ascontiguousarray(sample[crop.y : crop.y + crop.h, crop.x : crop.x + crop.w])
    tile = resize_to_tile(cropped, tile_h_px, tile_w_px)

    return render_cell(tile, to_cell_spec(cell), base_seed=base_seed)


def persist_cell(raster: np.ndarray, cell_id: str) -> None:
    """Schreibt das gebackene Zell-Raster als PNG.

    Kein Sidecar-JSON: den Transform hält das Frontend (`tilesStore`), die
    Verwendung bestimmt der spätere Compose-Lauf über ``filled_cell_id``.
    """
    save_image(raster, cell_path(cell_id))


# --- Endpoint ---------------------------------------------------------------


@router.post("/tiles-compose", response_model=TilesComposeResponse, status_code=200)
async def post_tiles_compose(
    source: Annotated[UploadFile, File(description="Sample-Foto (PNG/JPEG/...).")],
    params: Annotated[str, Form(description="TilesComposeRequest als JSON-String.")],
) -> TilesComposeResponse:
    """Komponiert ein M x N-Grid aus einer Eingangskachel + LaMa-Naht-Inpainting.

    Synchron: ``POST`` blockiert je nach Komposit-Größe einige Sekunden
    (LaMa-Sub-Tile-Calls a 512x512) und liefert ``200`` mit
    :class:`TilesComposeResponse`. Bei ungültigem Body, out-of-bounds-
    Crop oder Komposit-Limit-Überschreitung ``400`` mit RFC-7807-
    :class:`backend.api.schemas.errors.ProblemDetail` (Mapping über den
    ``ValueError``-Handler in :mod:`backend.main`).
    """
    parsed = parse_params(params, TilesComposeRequest)
    need = check_composite(parsed.grid, parsed.tile_h_px, parsed.tile_w_px)

    def _work(sample: np.ndarray) -> TilesMasterMetadata:
        try:
            composite = run_tiles_compose(
                sample,
                crop=parsed.crop,
                tile_w_px=parsed.tile_w_px,
                tile_h_px=parsed.tile_h_px,
                grid=parsed.grid,
                seam_width_px=parsed.seam_width_px,
                soft_edge=parsed.soft_edge,
                pipeline=get_lama(),
                base_seed=parsed.seed,
            )
        except OffsetError as exc:
            # OffsetError ist ValueError-Subklasse; expliziter Branch macht
            # die Fehlerquelle im Log lesbar (analog compose.py).
            raise ValueError(f"tiles-compose: Komposition scheiterte: {exc}") from exc
        composite_h_px, composite_w_px = composite.shape[:2]
        metadata = TilesMasterMetadata(
            master_id=new_id(),
            tile_w_px=parsed.tile_w_px,
            tile_h_px=parsed.tile_h_px,
            composite_w_px=composite_w_px,
            composite_h_px=composite_h_px,
            crop_rect=parsed.crop,
            grid=parsed.grid,
            seam_width_px=parsed.seam_width_px,
            soft_edge=parsed.soft_edge,
            source_filename=sanitize_filename(source.filename),
            seed=parsed.seed,
            created_at=now_iso(),
        )
        persist_master(composite, metadata)
        return metadata

    metadata = await process_upload(
        source, _work, extra_bytes=need + LAMA_BYTES, what="Das Kachel-Komposit"
    )
    master_id = metadata.master_id

    return TilesComposeResponse(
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
        soft_edge=metadata.soft_edge,
        source_filename=metadata.source_filename,
        seed=metadata.seed,
        created_at=metadata.created_at,
    )


@router.post("/tiles-cell-fill", response_model=TilesCellFillResponse, status_code=200)
async def post_tiles_cell_fill(
    source: Annotated[UploadFile, File(description="Sample-Foto (PNG/JPEG/...).")],
    params: Annotated[str, Form(description="TilesCellFillRequest als JSON-String.")],
) -> TilesCellFillResponse:
    """Backt **eine** Zelle: Transform + Quilting-Void-Füllung.

    Die „Ecken füllen"-Stufe der 3-Stufen-Pipeline. Synchron und ohne LaMa
    (reine Quilting-Füllung, kein Naht-Inpainting). Persistiert das gerenderte
    Raster als PNG und liefert ``200`` mit :class:`TilesCellFillResponse`
    (``cell_id`` + GET-URL). Bei ungültigem Body, out-of-bounds-Crop oder
    Core-Vertragsbruch ``400`` mit RFC-7807-:class:`ProblemDetail` (Mapping
    über den ``ValueError``-Handler in :mod:`backend.main`).
    """
    parsed = parse_params(params, TilesCellFillRequest)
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
            raise ValueError(f"tiles-cell-fill: Render scheiterte: {exc}") from exc
        persist_cell(raster, cell_id)

    await process_upload(
        source,
        _work,
        extra_bytes=parsed.tile_w_px * parsed.tile_h_px * COMPOSITE_BYTES_PER_PX,
        what="Das Füllen der Zelle",
    )

    return TilesCellFillResponse(
        cell_id=cell_id,
        cell_url=f"/api/v1/tiles-cell/{cell_id}",
        tile_w_px=parsed.tile_w_px,
        tile_h_px=parsed.tile_h_px,
        cell=parsed.cell,
        seed=parsed.seed,
        created_at=now_iso(),
    )


@router.get("/tiles-cell/{cell_id}", response_class=FileResponse)
async def get_tiles_cell(cell_id: str) -> Response:
    """Liefert ein per ``POST /tiles-cell-fill`` gebackenes Zell-Raster-PNG.

    Validiert ``cell_id`` gegen UUID4-hex, bevor ``Path``-Operationen auf den
    Cell-Pool laufen (Path-Traversal-Schutz, analog ``GET /master/{id}``).
    """
    if not HEX_ID_PATTERN.match(cell_id):
        return problem_response(
            status=400,
            type_="/errors/invalid-cell-id",
            title="Cell-ID ungültig",
            detail=f"Cell-ID ``{cell_id}`` ist kein UUID4-hex (32 Zeichen).",
        )
    png_path = cell_path(cell_id)
    if not png_path.is_file():
        return problem_response(
            status=404,
            type_="/errors/cell-not-found",
            title="Zell-Raster nicht gefunden",
            detail=f"Cell-ID ``{cell_id}`` ist auf Disk nicht vorhanden.",
        )
    mark_used(png_path)
    filename = f"cell-{cell_id[:8]}.png"
    return FileResponse(path=png_path, media_type="image/png", filename=filename)
