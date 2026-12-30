// Typen für den Kacheln-Q-Modus (Nahtlos-Q, UC-TilesQ).
//
// Eigene Datei (statt Reuse aus ``tilesTypes.ts``), weil die Struktur- entscheidung
// Cross-Modul-Imports zwischen den Modus-State-Schichten verbietet. Selbe Konzepte (Sample, Crop,
// Grid), aber eigener Namespace — sonst muss man jede Modus-Erweiterung in beiden Files anfassen,
// und der ESLint-Boundaries-Vertrag erlaubt das ohnehin nicht.
//
// Import-Regel: ``lib → lib``, ``state → lib``, ``ui → lib`` — Typen sitzen in der Leaf-Schicht.

/** Geladenes Sample-Foto.
 *
 * Strukturell identisch zu :type:`TilesSampleSlice` aus ``tilesTypes.ts``. */
export interface TilesQSampleSlice {
  file: File;
  width: number;
  height: number;
  objectUrl: string;
}

/** Rechteckiger Pan+Zoom-Crop-State.
 *
 * Strukturgleich zu :type:`TilesCropSlice`. ``tileWPx``/``tileHPx`` sind die Pixelmaße der
 * Eingangskachel nach Crop + Resampling — Backend kopiert sie pixelgenau ins Grid. Pan ``x``/``y``
 * ist der Bildschirm-Pixel-Offset des Sample-Top-Left relativ zum Viewport-Top-Left, ``zoom`` die
 * Skalierung des Sample-Layers (1.0 = native Pixel).
 *
 * Crop-Rect in Foto-Pixeln wird per :func:`computeTilesCropRectInPhotoPx` aus diesen Werten +
 * Viewport + Tile-Aspekt abgeleitet. */
export interface TilesQCropSlice {
  x: number;
  y: number;
  zoom: number;
  tileWPx: number;
  tileHPx: number;
  /** Optionaler Override für die visuelle Rahmen-Höhe als Anteil der
   * Viewport-Höhe — siehe :type:`TilesCropSlice.frameHShare`. */
  frameHShare?: number | null;
  /** Offset des Rahmen-Mittelpunkts vom Viewport-Mittelpunkt in CSS-Pixeln
   * (Asymmetrischer Edge-Drag) — siehe :type:`TilesCropSlice.frameOffsetX`. */
  frameOffsetX?: number;
  frameOffsetY?: number;
}

/** Per-Zellen-Transform im Grid.
 *
 * Bewusst dieselbe Form wie :type:`CellTransform` aus ``tilesTypes.ts``
 * — beide Modi nutzen die gleiche Backend-:class:`CellTransform`-Datenform
 * (Cross-Schema-Reexport aus :mod:`backend.api.schemas.tiles_q`). Eigener
 * Namespace hält die UI-Schichten getrennt. */
export interface CellTransformQ {
  row: number;
  col: number;
  rot90: 0 | 1 | 2 | 3;
  flip_x: boolean;
  flip_y: boolean;
  /** Per-Kachel-Zoom: skaliert den Zell-Inhalt **zentriert** im festen Zell-Fenster. Weggelassen
   * oder ``1.0`` = keine Skalierung (bit-identischer Kopier-Pfad im Backend). Bereich
   * ``[TILES_Q_MIN_CELL_ZOOM, TILES_Q_MAX_CELL_ZOOM]``. Nach ``rot90 → flip_x → flip_y``
   * angewandt. 1:1 zu :type:`CellTransform.zoom`. */
  zoom?: number;
  /** Per-Kachel-Fein-Drehung in Grad: dreht den Zell-Inhalt **zentriert** (zusätzlich zur
   * 90°-Stufung ``rot90``). Weggelassen oder ``0.0`` = keine Drehung. Bereich
   * ``[TILES_Q_MIN_CELL_FINE_ANGLE_DEG, TILES_Q_MAX_CELL_FINE_ANGLE_DEG]``. Fein-Winkel + Zoom
   * bilden eine gemeinsame Affin-Matrix (zuletzt angewandt). 1:1 zu
   * :type:`CellTransform.fine_angle_deg`. */
  fine_angle_deg?: number;
}

/** Grid-Layout = Liste von Zell-Transformen. */
export type GridLayoutQ = CellTransformQ[];

/** Per-Zellen-Backe-Zustand („Ecken füllen", Q).
 *
 * 1:1 zu :type:`CellBake` (KI). Hält das Ergebnis eines
 * ``POST /tiles-q-cell-fill``-Roundtrips für **eine** Zelle: die persistierte
 * Raster-ID (``cellId``, wird beim Komponieren als ``filled_cell_id``
 * mitgeschickt) + den lokalen ``previewObjectUrl`` fürs ``<img>`` im Editor.
 *
 * Bewusst **getrennt** vom :type:`CellTransformQ` (eigener Store-Slice
 * ``cellBakes``, key ``"row/col"``): der Transform bleibt rein geometrisch,
 * der Backe-Zustand ist ein Render-Cache. **Invalidierung:** Sobald sich der
 * Transform der Zelle (rot90/flip/zoom/fine_angle) **oder** der Crop
 * (Pan/Zoom/Tile-Maße) ändert, ist das Raster stale — der Store droppt den
 * Bake (+ ``revokeObjectURL``). */
export interface CellBakeQ {
  cellId: string;
  previewObjectUrl: string;
}

/** Persistierte Tiles-Q-Komposition aus ``POST /api/v1/tiles-q-compose``. Spiegelt
 * :class:`backend.api.schemas.tiles_q.TilesQComposeResponse` und trägt zusätzlich den lokalen
 * ``previewObjectUrl`` für den ``<img src>``-Lifecycle.
 *
 * Unterschied zu :type:`CompositionEntry`:
 * * ``softEdge`` raus.
 * * ``patchPx`` + ``tolerance`` rein. */
export interface CompositionQEntry {
  masterId: string;
  url: string;
  metaUrl: string;
  tileWPx: number;
  tileHPx: number;
  compositeWPx: number;
  compositeHPx: number;
  cropRect: { x: number; y: number; w: number; h: number };
  grid: GridLayoutQ;
  seamWidthPx: number;
  patchPx: number;
  tolerance: number;
  sourceFilename: string;
  seed: number;
  createdAt: string;
  previewObjectUrl: string;
}

/** Bounds-Konstanten gespiegelt von :mod:`backend.api.schemas.tiles_q`. Frontend-Inputs clampen
 * darauf, damit der ``POST`` nicht mit einem 400 zurückkommt. */
export const TILES_Q_MIN_TILE_PX = 16;
export const TILES_Q_MAX_TILE_PX = 4096;
export const TILES_Q_MIN_SEAM_WIDTH_PX = 8;
export const TILES_Q_MAX_SEAM_WIDTH_PX = 64;
export const TILES_Q_DEFAULT_SEAM_WIDTH_PX = 24;
export const TILES_Q_MIN_PATCH_PX = 16;
export const TILES_Q_MAX_PATCH_PX = 1024;
export const TILES_Q_DEFAULT_PATCH_PX = 128;
export const TILES_Q_MIN_TOLERANCE = 0;
export const TILES_Q_MAX_TOLERANCE = 1;
export const TILES_Q_DEFAULT_TOLERANCE = 0.1;

/** Backend-Hard-Cap pro Achse aus :data:`backend.core.tile_compose_q.MAX_COMPOSITE_PX`. Wird vom Edge-Add-Pfeil-Disable und vom Builder gegen ``N*tileWPx`` /
 * ``M*tileHPx`` geprüft. */
export const TILES_Q_MAX_COMPOSITE_PX = 4096;

/** Default-Pixelmasse für eine frische Eingangskachel. */
export const TILES_Q_DEFAULT_TILE_PX = 512;

/** Per-Kachel-Zoom-Bounds (gespiegelt von der geteilten
 * :class:`backend.api.schemas.tiles.CellTransform`). Default 1.0 = keine Skalierung. 1:1 zu
 * ``TILES_MIN/MAX/DEFAULT_CELL_ZOOM`` (KI). */
export const TILES_Q_MIN_CELL_ZOOM = 0.5;
export const TILES_Q_MAX_CELL_ZOOM = 4.0;
export const TILES_Q_DEFAULT_CELL_ZOOM = 1.0;

/** Per-Kachel-Fein-Drehung-Bounds in Grad (gespiegelt von der geteilten
 * :class:`backend.api.schemas.tiles.CellTransform`). Default 0.0. ±45° wie KI — der
 * Quilting-Void-Füller trägt die größeren Eck-Dreiecke. */
export const TILES_Q_MIN_CELL_FINE_ANGLE_DEG = -45.0;
export const TILES_Q_MAX_CELL_FINE_ANGLE_DEG = 45.0;
export const TILES_Q_DEFAULT_CELL_FINE_ANGLE_DEG = 0.0;

/** Reine Helfer-Funktion (kein State-Read) — wird vom Slider-Range im
 * UI und vom Builder-Pre-Check gerufen, damit die Validation an einer
 * Stelle definiert ist. */
export function maxPatchPxForTile(tileWPx: number, tileHPx: number): number {
  return Math.floor(Math.min(tileWPx, tileHPx) / 2);
}
