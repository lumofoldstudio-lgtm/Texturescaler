"""Pydantic-Schemas für ``POST /api/v1/tiles-q-compose``.

Kacheln-Q-Modus: Schwester von ``POST /api/v1/tiles-compose``, aber mit Image-Quilting statt
LaMa-Inpainting als Naht-Füller. Vollständig offline, ohne ONNX-Modell.

Strukturell parallel zu :mod:`backend.api.schemas.tiles`:

* :class:`CellTransform` und :class:`CropRectAB` werden aus :mod:`backend.api.schemas.tiles`
  **importiert**.
* Pixel-Bounds (Tile, Crop, Seam) werden ebenfalls aus
  :mod:`backend.api.schemas.tiles` gespiegelt.
* Neu sind die Quilting-Parameter ``patch_px`` und ``tolerance``; ``soft_edge`` entfällt.

Cross-Field-Constraint ``patch_px <= min(tile_h_px, tile_w_px) // 2`` wird **im Endpoint-Worker**
geprüft, nicht im Schema — Pydantic-Cross-Field-Validatoren komplizieren den Fehlerpfad ohne
Mehrwert (drei Felder, lineare Prüfung).

Schicht-Hinweis: rein API-Schicht, kein Core-/File-IO-Import. Sidecar-JSON unterscheidet sich
strukturell vom Sidecar (zusätzliche Quilting-Felder); der UI-Lesepfad disambiguiert über den
Modus, nicht über ein Disk-Flag.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.api.schemas.tiles import (
    DEFAULT_SEAM_WIDTH_PX,
    GRID_MAX_CELLS,
    MAX_CROP_SIZE_PX,
    MAX_SEAM_WIDTH_PX,
    MAX_TILE_PX,
    MIN_CROP_SIZE_PX,
    MIN_SEAM_WIDTH_PX,
    MIN_TILE_PX,
    CellTransform,
    CropRectAB,
)

__all__ = [
    "CellTransform",
    "CropRectAB",
    "DEFAULT_PATCH_PX",
    "DEFAULT_SEAM_WIDTH_PX",
    "DEFAULT_TOLERANCE",
    "GRID_MAX_CELLS",
    "MAX_CROP_SIZE_PX",
    "MAX_PATCH_PX",
    "MAX_SEAM_WIDTH_PX",
    "MAX_TILE_PX",
    "MAX_TOLERANCE",
    "MIN_CROP_SIZE_PX",
    "MIN_PATCH_PX",
    "MIN_SEAM_WIDTH_PX",
    "MIN_TILE_PX",
    "MIN_TOLERANCE",
    "TilesQCellFillRequest",
    "TilesQCellFillResponse",
    "TilesQComposeRequest",
    "TilesQComposeResponse",
    "TilesQMasterMetadata",
]


# --- Quilting-Parameter-Bounds ---------------------------------------------

MIN_PATCH_PX: int = 16
"""Untere Grenze für ``patch_px``."""

MAX_PATCH_PX: int = 1024
"""Obere Grenze für ``patch_px``. Der harte Cross-Field-Constraint ``patch_px <= min(tile_*) // 2``
wird im Endpoint-Worker geprüft; das Schema-Bound ist nur eine Sanity-Obergrenze."""

DEFAULT_PATCH_PX: int = 128
"""Default-``patch_px``. Frontend setzt diesen Wert in der Toolbar; das Schema markiert das Feld
trotzdem als ``required``, damit nicht jeder API-Client einen Default annimmt."""

MIN_TOLERANCE: float = 0.0
"""Untere Grenze für Quilting-Tolerance (siehe :func:`backend.core.quilting.quilt`)."""

MAX_TOLERANCE: float = 1.0
"""Obere Grenze für Quilting-Tolerance."""

DEFAULT_TOLERANCE: float = 0.1
"""Default-Tolerance. Identisch zu :data:`backend.core.quilting_filler.DEFAULT_TOLERANCE`."""


class TilesQComposeRequest(BaseModel):
    """Pipeline-Parameter für ``POST /tiles-q-compose``.

    Wird im Multipart-Body als JSON-String im ``params``-Form-Feld
    eingereicht (analog :class:`backend.api.schemas.tiles.TilesComposeRequest`).
    Das Sample-Foto kommt parallel im ``source``-File-Feld.

    **Cross-Field-Constraint:** ``patch_px`` muss ``<= min(tile_h_px, tile_w_px) // 2`` sein. Wird
    im Endpoint geprüft und auf 400 gemappt — Pydantic kann Cross-Field-Validatoren, aber die
    Fehlernachricht verwischt die Quelle, und der Prüf-Aufwand ist linear.
    """

    tile_w_px: int = Field(
        ...,
        ge=MIN_TILE_PX,
        le=MAX_TILE_PX,
        description="Breite der Eingangskachel in Pixeln (nach Crop + Resampling).",
    )
    tile_h_px: int = Field(
        ...,
        ge=MIN_TILE_PX,
        le=MAX_TILE_PX,
        description="Höhe der Eingangskachel in Pixeln (nach Crop + Resampling).",
    )
    crop: CropRectAB = Field(
        ...,
        description="Rechteckiges Crop-Rect im Sample-Foto (Pixel-Koordinaten).",
    )
    grid: list[CellTransform] = Field(
        ...,
        min_length=1,
        max_length=GRID_MAX_CELLS,
        description=(
            "Grid-Layout: Liste von Zell-Transformen, je {row, col, rot90, flip_x, flip_y}."
        ),
    )
    seam_width_px: int = Field(
        DEFAULT_SEAM_WIDTH_PX,
        ge=MIN_SEAM_WIDTH_PX,
        le=MAX_SEAM_WIDTH_PX,
        description="Breite der inneren Naht-Maske in Pixeln.",
    )
    patch_px: int = Field(
        ...,
        ge=MIN_PATCH_PX,
        le=MAX_PATCH_PX,
        description=(
            "Quilting-Patch-Kantenlänge in Pixeln. Muss <= min(tile_h_px, tile_w_px) // 2 sein."
        ),
    )
    tolerance: float = Field(
        DEFAULT_TOLERANCE,
        ge=MIN_TOLERANCE,
        le=MAX_TOLERANCE,
        description="L2-Toleranz für das Patch-Sampling. Höhere Werte = mehr Patch-Vielfalt.",
    )
    seed: int = Field(
        0,
        description=(
            "Basis-Seed für reproduzierbares Patch-Sampling. Gleicher Seed + "
            "gleiche Eingaben = bit-identisches PNG (Determinismus-Vertrag)."
        ),
    )


class TilesQCellFillRequest(BaseModel):
    """Pipeline-Parameter für ``POST /tiles-q-cell-fill``.

    Q-Pendant zu :class:`backend.api.schemas.tiles.TilesCellFillRequest`. Eigenes Q-Schema, aber
    **strukturell identisch**: der Per-Zellen-Void-Fill ist modus-agnostisch
    (:func:`backend.api.routes.tiles.run_tiles_cell_fill` →
    :func:`backend.core.tile_compose.render_cell`, Quilting). Keine Quilting-Naht-Parameter
    (``patch_px``/``tolerance``) nötig — die Per-Kachel-Void-Füllung nutzt die Core-Defaults; die
    Naht-Quilting-Parameter wirken nur im Compose-Lauf, nicht im Cell-Fill.

    Body als JSON-String im ``params``-Form-Feld, Sample parallel im
    ``source``-File-Feld (wie der Compose-Request).
    """

    tile_w_px: int = Field(
        ...,
        ge=MIN_TILE_PX,
        le=MAX_TILE_PX,
        description="Breite der Eingangskachel in Pixeln (nach Crop + Resampling).",
    )
    tile_h_px: int = Field(
        ...,
        ge=MIN_TILE_PX,
        le=MAX_TILE_PX,
        description="Höhe der Eingangskachel in Pixeln (nach Crop + Resampling).",
    )
    crop: CropRectAB = Field(
        ...,
        description="Rechteckiges Crop-Rect im Sample-Foto (Pixel-Koordinaten).",
    )
    cell: CellTransform = Field(
        ...,
        description="Per-Zellen-Transform der zu backenden Zelle (inkl. row/col für den Seed).",
    )
    seed: int = Field(
        0,
        description=(
            "Basis-Seed. Der Per-Kachel-Quilting-Void-Füller leitet daraus "
            "seinen Zell-Seed ab (gleicher Seed + gleiche Zelle = bit-identisches "
            "Raster wie der entsprechende Compose-Slot)."
        ),
    )


class TilesQCellFillResponse(BaseModel):
    """Response-Body für ``POST /tiles-q-cell-fill``.

    Q-Pendant zu :class:`backend.api.schemas.tiles.TilesCellFillResponse`. ``cell_url`` zeigt auf
    den **geteilten** GET-Endpoint ``/api/v1/tiles-cell/{id}`` (Cell-Pool ist modus-neutral); das
    Frontend trägt ``cell_id`` später als ``filled_cell_id`` im ``tiles-q-compose``-Request.
    """

    cell_id: str = Field(..., description="UUID4-hex (32 Zeichen) des gebackenen Rasters.")
    cell_url: str = Field(..., description="GET-Pfad zum gebackenen Raster-PNG (geteilter Pool).")
    tile_w_px: int = Field(..., description="Breite des gerenderten Rasters in Pixeln.")
    tile_h_px: int = Field(..., description="Höhe des gerenderten Rasters in Pixeln.")
    cell: CellTransform = Field(..., description="Verwendeter Per-Zellen-Transform.")
    seed: int = Field(..., description="Verwendeter Basis-Seed.")
    created_at: str = Field(
        ..., description="ISO-8601-UTC-Timestamp der Raster-Erzeugung (Sekunden-Präzision)."
    )


class TilesQMasterMetadata(BaseModel):
    """Persistente Tiles-Q-Master-Metadaten (Sidecar-JSON ``master.json``).

    Disk-Layout: ``$TEMP/texturescaler-masters/<master_id>/master.json`` — geteilter Master-Pool
    mit :class:`backend.api.schemas.tiles.TilesMasterMetadata` und
    :class:`backend.api.schemas.compose.MasterMetadata`. Alle drei Pipelines schreiben in denselben
    Wurzel-Pfad mit eigenen UUID4-IDs; der UI-Lesepfad entscheidet anhand der Modus-Information im
    Frontend, welches Schema zu parsen ist.

    Unterscheidet sich strukturell vom Sidecar durch ``patch_px``, ``tolerance`` und das Fehlen von
    ``soft_edge``.
    """

    master_id: str = Field(..., description="UUID4-hex (32 Zeichen).")
    tile_w_px: int = Field(..., description="Breite der Eingangskachel in Pixeln.")
    tile_h_px: int = Field(..., description="Höhe der Eingangskachel in Pixeln.")
    composite_w_px: int = Field(..., description="Breite des Komposits in Pixeln.")
    composite_h_px: int = Field(..., description="Höhe des Komposits in Pixeln.")
    crop_rect: CropRectAB = Field(..., description="Rechteckiges Crop-Rect im Sample-Foto.")
    grid: list[CellTransform] = Field(..., description="Grid-Layout der Tiles-Q-Komposition.")
    seam_width_px: int = Field(..., description="Naht-Maskenbreite.")
    patch_px: int = Field(..., description="Quilting-Patch-Kantenlänge.")
    tolerance: float = Field(..., description="L2-Toleranz für Patch-Sampling.")
    source_filename: str = Field(
        ..., description="Original-Dateiname des Samples (aus Multipart, kein Pfad)."
    )
    seed: int = Field(..., description="Basis-Seed des Tiles-Q-Compose-Laufs.")
    created_at: str = Field(
        ..., description="ISO-8601-UTC-Timestamp der Master-Erzeugung (Sekunden-Präzision)."
    )


class TilesQComposeResponse(BaseModel):
    """Response-Body für ``POST /tiles-q-compose``.

    Inline-Metadaten doppeln :class:`TilesQMasterMetadata`. ``master_url`` und ``master_meta_url``
    sind server-relative GET-Pfade, identisch zur Compose- und Tiles-Route.
    """

    master_id: str = Field(..., description="UUID4-hex (32 Zeichen).")
    master_url: str = Field(..., description="GET-Pfad zum Komposit-PNG (FileResponse).")
    master_meta_url: str = Field(..., description="GET-Pfad zur Sidecar-JSON (FileResponse).")
    tile_w_px: int = Field(..., description="Breite der Eingangskachel in Pixeln.")
    tile_h_px: int = Field(..., description="Höhe der Eingangskachel in Pixeln.")
    composite_w_px: int = Field(..., description="Breite des Komposits in Pixeln.")
    composite_h_px: int = Field(..., description="Höhe des Komposits in Pixeln.")
    crop_rect: CropRectAB = Field(..., description="Verwendetes Crop-Rect.")
    grid: list[CellTransform] = Field(..., description="Grid-Layout.")
    seam_width_px: int = Field(..., description="Naht-Maskenbreite.")
    patch_px: int = Field(..., description="Quilting-Patch-Kantenlänge.")
    tolerance: float = Field(..., description="L2-Toleranz für Patch-Sampling.")
    source_filename: str = Field(..., description="Original-Dateiname des Samples.")
    seed: int = Field(..., description="Basis-Seed.")
    created_at: str = Field(..., description="ISO-8601-UTC-Timestamp.")
