// Pure-Helfer für Zoom-/Pan-/Tiling-Mathematik.
//
// Liegt in ``src/lib/`` (Leaf-Schicht), damit ``state`` (previewStore) und ``ui``
// (PreviewCanvas/PreviewTiling) sie unabhängig importieren können.
//
// Import-Regel: ``lib → lib`` — keine Imports aus ``state``, ``ui`` oder ``api``.

export type ZoomMode = '25' | '50' | '100' | 'fit' | 'custom';

export const MIN_CUSTOM_ZOOM = 0.1;
export const MAX_CUSTOM_ZOOM = 8.0;
export const WHEEL_ZOOM_STEP = 1.1;

export interface Size {
  w: number;
  h: number;
}

export interface Point {
  x: number;
  y: number;
}

/**
 * Berechnet den Fit-Scale: das größte s ≤ 1, sodass das Bild komplett in den Container passt
 * („niemals upscalen im Fit"). Defensiv: bei degenerierten Eingaben (≤ 0) fällt der Wert auf 1.0
 * zurück, damit der erste Render vor dem ResizeObserver-Tick keine NaN-Transform-Werte
 * produziert.
 */
export function computeFitScale(imageNatural: Size, container: Size): number {
  if (imageNatural.w <= 0 || imageNatural.h <= 0) return 1.0;
  if (container.w <= 0 || container.h <= 0) return 1.0;
  const sx = container.w / imageNatural.w;
  const sy = container.h / imageNatural.h;
  return Math.min(sx, sy, 1.0);
}

/**
 * Mappt den diskreten ``ZoomMode`` plus ``custom_zoom``-Faktor auf den
 * konkreten Scale-Wert für ``transform: scale(...)``. ``fit`` nutzt
 * ``computeFitScale``, ``custom`` clampt auf [MIN, MAX].
 */
export function zoomModeToFactor(
  mode: ZoomMode,
  customZoom: number,
  imageNatural: Size,
  container: Size,
): number {
  switch (mode) {
    case '25':
      return 0.25;
    case '50':
      return 0.5;
    case '100':
      return 1.0;
    case 'fit':
      return computeFitScale(imageNatural, container);
    case 'custom':
      return Math.max(MIN_CUSTOM_ZOOM, Math.min(MAX_CUSTOM_ZOOM, customZoom));
  }
}

/**
 * Berechnet das neue Pan-Offset so, dass das Bild-Pixel unter dem Maus-Cursor beim Zoom-Wechsel
 * stabil unter dem Cursor bleibt (Photoshop-/Krita-Verhalten).
 *
 * Mathematik mit ``transform: translate(pan) scale(s)`` und
 * ``transform-origin: 0 0``:
 *   container_px = pan + image_px * scale
 *   => image_px = (container_px - pan) / scale
 * Bei newZoom soll dasselbe image_px wieder auf container_px landen:
 *   newPan = container_px - image_px * newZoom
 */
export function zoomAtPoint(
  currentZoom: number,
  newZoom: number,
  currentPan: Point,
  mouseInContainer: Point,
): Point {
  if (currentZoom <= 0) return currentPan;
  const imageX = (mouseInContainer.x - currentPan.x) / currentZoom;
  const imageY = (mouseInContainer.y - currentPan.y) / currentZoom;
  return {
    x: mouseInContainer.x - imageX * newZoom,
    y: mouseInContainer.y - imageY * newZoom,
  };
}

/** Anzahl Kacheln in Spalten × Reihen. Tupel statt Skalar, weil ``MasterTilingPreview`` rechteckige
 * Layouts wie ``6×2`` braucht (vertikale Streifen für Plankenmaterial). */
export interface TilingCount {
  cols: number;
  rows: number;
}

/**
 * Liefert die Container-Größe für die Tiling-Preview.
 *
 * Signatur: ``count`` ist ein ``TilingCount``-Tupel ``{ cols, rows }``. Der früher quadratische
 * ``minSide``-Cap entfällt — rechteckige Layouts (``2×6``, ``6×2``) wären sonst nicht
 * darstellbar.
 *
 * Aufrufer im Preview-Pfad übergeben ``{ cols: n, rows: n }`` —
 * semantisch identisch zum alten Skalar-Pfad.
 */
export function tilingContainerSize(
  tile: Size,
  count: TilingCount,
  available: Size,
): { width: number; height: number; clamped: boolean } {
  const wantedW = Math.max(0, count.cols) * Math.max(0, tile.w);
  const wantedH = Math.max(0, count.rows) * Math.max(0, tile.h);
  const width = Math.max(0, Math.min(wantedW, available.w));
  const height = Math.max(0, Math.min(wantedH, available.h));
  const clamped = wantedW > available.w || wantedH > available.h;
  return { width, height, clamped };
}
