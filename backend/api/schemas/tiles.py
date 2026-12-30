"""Pydantic-Schemas für ``POST /api/v1/tiles-compose``.

Kacheln-Modus: aus einer A x B-Eingangskachel + einem M x N-Grid mit
pro-Zellen-Transformationen (rot90/flip_x/flip_y) baut das Backend ein
Komposit zusammen und fällt die inneren Nahtlinien per LaMa-Inpainting
aus (siehe :mod:`backend.core.tile_compose`).

Schicht-Hinweis: rein API-Schicht, kein Core-/File-IO-Import. Die
Pixelmass-Bounds spiegeln die Core-Limits aus :data:`backend.core.lama_canvas.MAX_CANVAS_PX`
(4096 px pro Achse) wider — der Limit-Check im Endpoint liefert beim
Überschreiten einen RFC-7807-:class:`ProblemDetail` 400.

Bewusst getrennt von :class:`backend.api.schemas.compose.MasterMetadata`: beide JSONs liegen unter
demselben Sidecar-Dateinamen ``master.json`` im gemeinsamen Master-Pool, aber die Felder
unterscheiden sich strukturell (Kacheln trägt Grid-Layout statt ``master_cm``). Der UI-Lesepfad
entscheidet anhand des Modus, welches Schema er parst.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

# --- Pixelmass-Bounds -------------------------------------------------------
#
# ``lama_canvas.MAX_CANVAS_PX`` ist die harte Backend-Grenze (4096 px pro Achse). Eine einzelne
# Kachel kann theoretisch bis 4096 groß sein (wäre dann ein 1x1-Grid). 16 px ist die untere
# Sanity-Grenze, analog :data:`backend.api.schemas.compose.MIN_CROP_SIZE_PX`.

MIN_TILE_PX: int = 16
"""Untere Pixelgrenze für ``tile_w_px``/``tile_h_px``."""

MAX_TILE_PX: int = 4096
"""Obere Pixelgrenze für ``tile_w_px``/``tile_h_px`` (= ``MAX_CANVAS_PX``)."""

MIN_CROP_SIZE_PX: int = 16
"""Untere Grenze für Crop-Kantenlängen. Synchron zu
:data:`backend.api.schemas.compose.MIN_CROP_SIZE_PX`."""

MAX_CROP_SIZE_PX: int = 8192
"""Obere Grenze für Crop-Kantenlängen. Synchron zu
:data:`backend.api.schemas.compose.MAX_CROP_SIZE_PX`."""

MIN_SEAM_WIDTH_PX: int = 8
"""Untere Grenze für die Naht-Maskenbreite."""

MAX_SEAM_WIDTH_PX: int = 64
"""Obere Grenze für die Naht-Maskenbreite."""

DEFAULT_SEAM_WIDTH_PX: int = 24
"""Default-Naht-Maskenbreite."""

MIN_CELL_ZOOM: float = 0.5
"""Untere Grenze für den Per-Kachel-Zoom."""

MAX_CELL_ZOOM: float = 4.0
"""Obere Grenze für den Per-Kachel-Zoom."""

DEFAULT_CELL_ZOOM: float = 1.0
"""Default-Per-Kachel-Zoom = keine Skalierung (bit-identischer Kopier-Pfad)."""

MIN_CELL_FINE_ANGLE_DEG: float = -45.0
"""Untere Grenze für die Per-Kachel-Fein-Drehung."""

MAX_CELL_FINE_ANGLE_DEG: float = 45.0
"""Obere Grenze für die Per-Kachel-Fein-Drehung."""

DEFAULT_CELL_FINE_ANGLE_DEG: float = 0.0
"""Default-Per-Kachel-Fein-Winkel = keine Drehung (bit-identischer Kopier-Pfad)."""

GRID_MAX_CELLS: int = 256
"""Sanity-Cap für die Anzahl Zellen im Grid.

Hart auf 256 statt 64 (= 8x8 bei Min-Tile-Größe 512), damit auch
nicht-quadratische Eingangskacheln mit kleinen Pixelmassen ein
realistisches Grid zulassen. Das eigentliche Limit pro Achse (4096 px)
wird in :func:`backend.core.tile_compose.compose_tiles` geprüft.
"""


class CropRectAB(BaseModel):
    """Rechteckiges Crop-Rechteck in Foto-Pixeln.

    Im Gegensatz zu :class:`backend.api.schemas.compose.CropRect` (quadratisch via ``size``-Skalar)
    trägt Kacheln zwei getrennte Kantenmasse ``w`` und ``h`` — der Composer-Crop war konstruktiv
    1:1, der Kacheln-Crop ist frei rechteckig.

    Out-of-bounds-Prüfung gegen das Sample-Bild liegt im Endpoint-Handler
    (:mod:`backend.api.routes.tiles`), nicht im Schema.
    """

    x: int = Field(..., ge=0, description="X-Position der oberen linken Crop-Ecke in Foto-Pixeln.")
    y: int = Field(..., ge=0, description="Y-Position der oberen linken Crop-Ecke in Foto-Pixeln.")
    w: int = Field(
        ...,
        ge=MIN_CROP_SIZE_PX,
        le=MAX_CROP_SIZE_PX,
        description="Breite des Crops in Foto-Pixeln.",
    )
    h: int = Field(
        ...,
        ge=MIN_CROP_SIZE_PX,
        le=MAX_CROP_SIZE_PX,
        description="Höhe des Crops in Foto-Pixeln.",
    )


class CellTransform(BaseModel):
    """Per-Zellen-Transformations-Spec im Grid.

    Reihenfolge der Operationen: **rot90 -> flip_x -> flip_y -> (fine_angle_deg + zoom)**.
    Frontend-CSS-Transforms müssen dieselbe Reihenfolge spiegeln.

    Bei nicht-quadratischer Eingangskachel sind ``rot90 in {1, 3}`` nur
    sinnvoll, wenn die transformierte Kachel weiterhin in den
    ``tile_h_px x tile_w_px``-Slot passt. Sonst liefert
    :func:`backend.core.tile_compose.compose_grid` einen ``OffsetError``.
    """

    row: int = Field(..., ge=0, description="Zeilenindex der Zelle im Grid (0-basiert).")
    col: int = Field(..., ge=0, description="Spaltenindex der Zelle im Grid (0-basiert).")
    rot90: int = Field(
        0,
        ge=0,
        le=3,
        description="Rotation in 90deg-Schritten im Uhrzeigersinn (0/1/2/3 = 0/90/180/270 Grad).",
    )
    flip_x: bool = Field(False, description="Horizontale Spiegelung nach der Rotation.")
    flip_y: bool = Field(False, description="Vertikale Spiegelung nach der Rotation und Flip-X.")
    zoom: float = Field(
        DEFAULT_CELL_ZOOM,
        ge=MIN_CELL_ZOOM,
        le=MAX_CELL_ZOOM,
        description=(
            "Per-Kachel-Zoom: skaliert den Zell-Inhalt zentriert im festen Slot. "
            "1.0 (Default) = keine Skalierung."
        ),
    )
    fine_angle_deg: float = Field(
        DEFAULT_CELL_FINE_ANGLE_DEG,
        ge=MIN_CELL_FINE_ANGLE_DEG,
        le=MAX_CELL_FINE_ANGLE_DEG,
        description=(
            "Per-Kachel-Fein-Drehung in Grad: dreht den Zell-Inhalt zentriert "
            "(zusätzlich zur 90deg-Stufung rot90). 0.0 (Default) = keine Drehung."
        ),
    )
    filled_cell_id: str | None = Field(
        None,
        description=(
            "Optionale ID eines vorab gebackenen Zell-Rasters (aus "
            "POST /tiles-cell-fill). Ist sie gesetzt, platziert der "
            "Compose-Lauf das gebackene Raster statt die Voids neu zu füllen; "
            "ungesetzte Nicht-Identitäts-Zellen behalten ihre schwarzen Voids "
            "(das Backen ist ein expliziter Per-Zellen-Schritt). Bei "
            "Transform-Änderung invalidiert das Frontend die ID."
        ),
    )


class TilesComposeRequest(BaseModel):
    """Pipeline-Parameter für ``POST /tiles-compose``.

    Wird im Multipart-Body als JSON-String im ``params``-Form-Feld
    eingereicht (analog :class:`backend.api.schemas.compose.ComposeRequest`).
    Das Sample-Foto kommt parallel im ``source``-File-Feld.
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
    soft_edge: bool = Field(
        False,
        description=(
            "Wenn True, wird die Naht-Maske gausstisch weichgezeichnet und das "
            "LaMa-Ergebnis per Alpha-Blend an den Naht-Rändern eingeblendet."
        ),
    )
    seed: int = Field(
        0,
        description=(
            "Basis-Seed. Daraus leitet der Per-Kachel-"
            "Quilting-Void-Füller daraus seinen Zell-Seed ab (seed_for_tile pro "
            "col/row) — gleicher Seed + gleiches Grid = bit-identisches Komposit. "
            "Die LaMa-Naht ist davon unabhängig deterministisch. Identitäts-Grids "
            "(kein Zoom/Fein-Winkel) haben keinen Void und ignorieren den Seed."
        ),
    )


class TilesMasterMetadata(BaseModel):
    """Persistente Tiles-Master-Metadaten (Sidecar-JSON ``master.json``).

    Disk-Layout: ``$TEMP/texturescaler-masters/<master_id>/master.json`` — gemeinsamer Pool mit
    :class:`backend.api.schemas.compose.MasterMetadata`. Beide Pipelines schreiben in denselben
    Wurzel-Pfad mit eigenen UUID4-IDs; der Reader entscheidet anhand der Modus-Information im
    Frontend, welches Schema zu parsen ist.

    Bewusst **keine** ``tile_cm``/``master_cm``-Felder: Tiles-Output ist Pixel-Auflosung.
    """

    master_id: str = Field(..., description="UUID4-hex (32 Zeichen).")
    tile_w_px: int = Field(..., description="Breite der Eingangskachel in Pixeln.")
    tile_h_px: int = Field(..., description="Höhe der Eingangskachel in Pixeln.")
    composite_w_px: int = Field(..., description="Breite des Komposits in Pixeln.")
    composite_h_px: int = Field(..., description="Höhe des Komposits in Pixeln.")
    crop_rect: CropRectAB = Field(..., description="Rechteckiges Crop-Rect im Sample-Foto.")
    grid: list[CellTransform] = Field(..., description="Grid-Layout der Tiles-Komposition.")
    seam_width_px: int = Field(..., description="Naht-Maskenbreite.")
    soft_edge: bool = Field(..., description="Soft-Edge-Toggle.")
    source_filename: str = Field(
        ..., description="Original-Dateiname des Samples (aus Multipart, kein Pfad)."
    )
    seed: int = Field(..., description="Basis-Seed des Tiles-Compose-Laufs.")
    created_at: str = Field(
        ..., description="ISO-8601-UTC-Timestamp der Master-Erzeugung (Sekunden-Präzision)."
    )


class TilesCellFillRequest(BaseModel):
    """Pipeline-Parameter für ``POST /tiles-cell-fill``.

    Rendert **eine** Zelle der Kacheln-Pipeline inkl. Quilting-Void-Füllung
    (das „Ecken füllen"-Backen aus der 3-Stufen-Pipeline). Wie
    :class:`TilesComposeRequest` wird der Body als JSON-String im
    ``params``-Form-Feld eingereicht; das Sample-Foto kommt parallel im
    ``source``-File-Feld.

    Das gerenderte Raster hat die Slot-Maße ``(tile_h_px, tile_w_px)`` (bzw.
    achsen-getauscht bei ``rot90 in {1, 3}``). ``cell.row``/``cell.col``
    bestimmen die Seed-Ableitung — das gebackene Raster ist damit bit-identisch
    zu dem Slot, den :func:`backend.core.tile_compose.compose_grid` bei gleichem
    ``seed`` erzeugt.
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
            "seinen Zell-Seed ab (seed_for_tile pro col/row) — gleicher Seed + "
            "gleiche Zelle = bit-identisches Raster wie der entsprechende Slot in "
            "compose_grid. Identitäts-Zellen (kein Zoom/Fein-Winkel) ignorieren "
            "den Seed (kein Void)."
        ),
    )


class TilesCellFillResponse(BaseModel):
    """Response-Body für ``POST /tiles-cell-fill``.

    Liefert die ID + GET-URL des persistierten, gebackenen Zell-Rasters (PNG). Das Frontend trägt
    ``cell_id`` später als ``filled_cell_id`` im Compose-Request, damit ``compose_grid`` statt neu
    zu füllen das gebackene Raster platziert. ``cell`` spiegelt den verwendeten Transform zurück
    — das Frontend invalidiert das Raster, sobald sich der Transform der Zelle ändert.
    """

    cell_id: str = Field(..., description="UUID4-hex (32 Zeichen) des gebackenen Rasters.")
    cell_url: str = Field(..., description="GET-Pfad zum gebackenen Raster-PNG (FileResponse).")
    tile_w_px: int = Field(..., description="Breite des gerenderten Rasters in Pixeln.")
    tile_h_px: int = Field(..., description="Höhe des gerenderten Rasters in Pixeln.")
    cell: CellTransform = Field(..., description="Verwendeter Per-Zellen-Transform.")
    seed: int = Field(..., description="Verwendeter Basis-Seed.")
    created_at: str = Field(
        ..., description="ISO-8601-UTC-Timestamp der Raster-Erzeugung (Sekunden-Präzision)."
    )


class TilesComposeResponse(BaseModel):
    """Response-Body für ``POST /tiles-compose``.

    Inline-Metadaten doppeln :class:`TilesMasterMetadata`. ``master_url`` und ``master_meta_url``
    sind server-relative GET-Pfade, identisch zur Compose-Route.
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
    soft_edge: bool = Field(..., description="Soft-Edge-Toggle.")
    source_filename: str = Field(..., description="Original-Dateiname des Samples.")
    seed: int = Field(..., description="Basis-Seed.")
    created_at: str = Field(..., description="ISO-8601-UTC-Timestamp.")
