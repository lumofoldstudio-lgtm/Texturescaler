// Typen für den Kacheln-Modus (UC-Tiles).
//
// Eigene Datei (statt Inline im ``tilesStore.ts``), weil mehrere
// Konsumenten dasselbe Format lesen müssen:
// - ``src/state/tilesStore.ts``         — hält den State.
// - ``src/lib/tiles_crop_geometry.ts``  — pure rechteckige Pan+Zoom-Crop-Mathematik.
// - ``src/lib/buildTilesComposeRequest.ts`` — Multipart-Body-Builder.
// - ``src/ui/tiles/*`` — Render-Komponenten.
//
// Import-Regel: ``lib → lib``, ``state → lib``, ``ui → lib`` — die Typen sitzen in der
// Leaf-Schicht, damit jede höhere Schicht sie ohne Bruch importieren kann (analog
// ``composerTypes.ts``).
//
// Struktur-Vertrag: Kacheln teilt **keinen** State mit Composer oder
// Generieren. Diese Datei reused nichts aus ``composerTypes.ts`` — dieselben Konzepte (Sample,
// Crop) existieren bewusst doppelt, weil die Slices unterschiedliche Felder tragen (rechteckiger
// Crop statt quadratisch; ``masterCm`` gibt es im Kacheln-Modus nicht).

/** Geladenes Sample-Foto.
 *
 * Spiegelt absichtlich :type:`SampleSlice` aus ``composerTypes.ts``, lebt aber als eigener Type,
 * damit Kacheln und Composer unabhängig weiterentwickelt werden können. */
export interface TilesSampleSlice {
  file: File;
  width: number;
  height: number;
  objectUrl: string;
}

/** Rechteckiger Pan+Zoom-Crop-State.
 *
 * Im Gegensatz zu :type:`CropSlice` aus ``composerTypes.ts`` (quadratisch
 * via ``masterCm``-Eingabe) tragen Kacheln zwei Pixelmass-Felder
 * ``tileWPx``/``tileHPx`` — die Pixelmaße der Eingangskachel **nach**
 * Crop + Resampling, die das Backend pixelgenau ins Grid kopiert.
 *
 * Pan ``x``/``y`` ist der Bildschirm-Pixel-Offset des Sample-Top-Left
 * relativ zum Viewport-Top-Left, ``zoom`` die Skalierung des Sample-
 * Layers (1.0 = native Pixel). Das Crop-Rechteck in Foto-Pixeln wird
 * per :func:`computeTilesCropRectInPhotoPx` (``tiles_crop_geometry.ts``)
 * aus diesen Werten + Viewport + Tile-Aspekt abgeleitet. */
export interface TilesCropSlice {
  x: number;
  y: number;
  zoom: number;
  tileWPx: number;
  tileHPx: number;
  /** Optionaler Override für die visuelle Rahmen-Höhe als Anteil der
   * Viewport-Höhe (``frame.h = viewport.h * frameHShare``). Wird vom
   * Edge-Drag im Crop-Canvas gesetzt, damit der orange Rahmen den
   * 70 %-Share-Cap für beide Achsen überschreiten kann. ``null``
   * oder weggelassen = Default-Share-basierte Geometrie. */
  frameHShare?: number | null;
  /** Offset des Rahmen-Mittelpunkts vom Viewport-Mittelpunkt in CSS-Pixeln.
   * Asymmetrischer Edge-Drag schreibt hier rein: beim Ziehen nur einer
   * Kante wandert der gegenüberliegende Rand nicht mit — die Differenz
   * landet als Offset, sodass der Frame off-center sitzen kann. ``0``
   * oder weggelassen = mittig (Standard-Verhalten vor Drag). */
  frameOffsetX?: number;
  frameOffsetY?: number;
}

/** Per-Zellen-Transform im Grid.
 *
 * Spiegel-Typ zu :class:`backend.api.schemas.tiles.CellTransform` und
 * :class:`backend.core.tile_compose.CellSpec`. Bewusst manuell deklariert
 * (nicht aus ``api/types`` importiert), weil die Form als JSON im
 * ``params``-Form-Feld geht und nicht direkt vom openapi-fetch-Client
 * serialisiert wird (vgl. ``buildComposeRequest.ts``-Header).
 *
 * **Reihenfolge der Operationen**: ``rot90 → flip_x → flip_y``. CSS-Transforms im GridEditor
 * müssen dieselbe Reihenfolge spiegeln. */
export interface CellTransform {
  row: number;
  col: number;
  rot90: 0 | 1 | 2 | 3;
  flip_x: boolean;
  flip_y: boolean;
  /** Per-Kachel-Zoom: skaliert den Zell-Inhalt **zentriert** im festen Zell-Fenster. Weggelassen
   * oder ``1.0`` = keine Skalierung (bit-identischer Kopier-Pfad im Backend). Bereich
   * ``[TILES_MIN_CELL_ZOOM, TILES_MAX_CELL_ZOOM]``. Im Transform-Vertrag **nach** ``rot90 → flip_x
   * → flip_y`` angewandt. */
  zoom?: number;
  /** Per-Kachel-Fein-Drehung in Grad: dreht den Zell-Inhalt **zentriert** (zusätzlich zur
   * 90deg-Stufung ``rot90``). Weggelassen oder ``0.0`` = keine Drehung (bit-identischer
   * Kopier-Pfad im Backend). Bereich ``[TILES_MIN_CELL_FINE_ANGLE_DEG,
   * TILES_MAX_CELL_FINE_ANGLE_DEG]``. Fein-Winkel + Zoom bilden eine gemeinsame Affin-Matrix,
   * zuletzt angewandt. */
  fine_angle_deg?: number;
}

/** Grid-Layout = Liste von Zell-Transformen. */
export type GridLayout = CellTransform[];

/** Per-Zellen-Backe-Zustand („Ecken füllen").
 *
 * Hält das Ergebnis eines ``POST /tiles-cell-fill``-Roundtrips für **eine**
 * Zelle: die persistierte Raster-ID (``cellId``, wird beim Komponieren als
 * :member:`CellTransform.filled_cell_id` mitgeschickt) plus den lokalen
 * ``previewObjectUrl`` fürs ``<img src>`` im GridEditor.
 *
 * Bewusst **getrennt** von :type:`CellTransform` gehalten (eigener Store-Slice
 * ``cellBakes``, key ``"row/col"``): ``CellTransform`` bleibt rein geometrisch
 * (= was die CSS-Vorschau anzeigt), der Backe-Zustand ist ein Render-Cache.
 * ``filled_cell_id`` wird erst beim Bauen des Compose-Bodys injiziert
 * (:func:`buildTilesComposeRequest`), nicht im Grid-State doppelt geführt.
 *
 * **Invalidierung:** Sobald sich der Transform der Zelle (rot90/flip/zoom/ fine_angle) **oder**
 * der Crop (Pan/Zoom/Tile-Maße) ändert, ist das Raster stale — der Store droppt den Bake (+
 * ``revokeObjectURL``), damit Anzeige und Backen nicht auseinanderlaufen. */
export interface CellBake {
  cellId: string;
  previewObjectUrl: string;
}

/** Persistierte Tiles-Komposition aus ``POST /api/v1/tiles-compose``. Spiegelt die Antwort von
 * :class:`TilesComposeResponse` und trägt zusätzlich den lokalen ``previewObjectUrl`` für den
 * ``<img src>``-Lifecycle (Revoke beim Sample-Wechsel). */
export interface CompositionEntry {
  masterId: string;
  url: string;
  metaUrl: string;
  tileWPx: number;
  tileHPx: number;
  compositeWPx: number;
  compositeHPx: number;
  cropRect: { x: number; y: number; w: number; h: number };
  grid: GridLayout;
  seamWidthPx: number;
  softEdge: boolean;
  sourceFilename: string;
  seed: number;
  createdAt: string;
  previewObjectUrl: string;
}

/** Bounds-Konstanten gespiegelt von :mod:`backend.api.schemas.tiles`. Frontend-Inputs clampen
 * darauf, damit der ``POST`` nicht mit einem 400 zurückkommt. */
export const TILES_MIN_TILE_PX = 16;
export const TILES_MAX_TILE_PX = 4096;
export const TILES_MIN_SEAM_WIDTH_PX = 8;
export const TILES_MAX_SEAM_WIDTH_PX = 64;
export const TILES_DEFAULT_SEAM_WIDTH_PX = 24;

/** Backend-Hard-Cap pro Achse aus :data:`backend.core.lama_canvas.MAX_CANVAS_PX`. Wird vom
 * Edge-Add-Pfeil-Disable und vom Builder gegen ``N*tileWPx`` / ``M*tileHPx`` geprüft. */
export const TILES_MAX_COMPOSITE_PX = 4096;

export const TILES_DEFAULT_TILE_PX = 512;

/** Per-Kachel-Zoom-Bounds (gespiegelt von :mod:`backend.api.schemas.tiles`). Default 1.0 = keine
 * Skalierung. */
export const TILES_MIN_CELL_ZOOM = 0.5;
export const TILES_MAX_CELL_ZOOM = 4.0;
export const TILES_DEFAULT_CELL_ZOOM = 1.0;

/** Per-Kachel-Fein-Drehung-Bounds in Grad (gespiegelt von :mod:`backend.api.schemas.tiles`).
 * Default 0.0 = keine Drehung. Von ±10° auf ±45° aufgebohrt — der Quilting-Void-Füller trägt die
 * größeren Eck-Dreiecke. */
export const TILES_MIN_CELL_FINE_ANGLE_DEG = -45.0;
export const TILES_MAX_CELL_FINE_ANGLE_DEG = 45.0;
export const TILES_DEFAULT_CELL_FINE_ANGLE_DEG = 0.0;
