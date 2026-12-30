// Pure-Helfer für die Single-Tile-Composer-Crop-Geometrie.
//
// Liegt in ``src/lib/`` (Leaf-Schicht), damit Store-Selektoren,
// CropCanvas-UI und buildComposeRequest dieselbe Mathematik nutzen
// können, ohne sich gegenseitig zu kennen. Pure: keine DOM-Refs,
// kein Store-Zugriff.
//
// Mathematik im CSS-Transform-Modell ``transform: translate(crop.x,
// crop.y) scale(crop.zoom)`` mit ``transform-origin: 0 0``:
//
//   screen_x = crop.x + photo_x * crop.zoom
//   screen_y = crop.y + photo_y * crop.zoom
//
// Der Crop-Rahmen sitzt **bildschirmfest** mittig im Viewport und ist quadratisch — Kantenlänge
// ``CROP_FRAME_SHARE`` der kürzeren Viewport-Seite. ``computeCropFrameOnScreen`` liefert ``{x, y,
// size}`` in CSS-Pixeln; ``computeCropRectInPhotoPx`` projiziert das Quadrat rückwärts in
// Foto-Pixel-Koordinaten (das ist, was an ``POST /api/v1/compose`` als ``CropRect`` geht).
//
// Import-Regel: ``lib → lib``.

import type { CropSlice, SampleSlice } from './composerTypes';

/** Anteil der kürzeren Viewport-Seite, den der Crop-Rahmen einnimmt („70 % der kürzeren
 * Canvas-Seite"). */
export const CROP_FRAME_SHARE = 0.7;

/** Harter Anteil der Viewport-Achsen, den der Rahmen auch mit aktivem
 * ``frameSizePx``-Override nicht überschreiten darf. Lässt beidseitig
 * 1 % Margin für Letterbox-Optik (spiegelt :data:`TILES_CROP_FRAME_MAX_SHARE`). */
export const CROP_FRAME_MAX_SHARE = 0.98;

/** Pixel-Untergrenze für den visuellen Rahmen — verhindert degenerierte
 * Geometrie, wenn der User die Kante extrem klein zieht. */
export const CROP_FRAME_MIN_PX = 32;

/** UI-Warnungs-Schwelle: unter dieser Crop-Foto-Pixel-Größe pro Achse blendet die Toolbar eine
 * LaMa-Qualitätswarnung ein. */
export const CROP_SIZE_WARN_PX = 200;

/** Backend-Hard-Cap. Ein Crop unter diesem Wert wird vom ``/compose``-Endpoint mit ``400``
 * abgelehnt; der Wheel-Handler clampt darauf, bevor der Klick auf „Komponieren" den Roundtrip
 * startet. */
export const CROP_SIZE_MIN_PX = 16;

/** Praktischer Max-Zoom-Cap (nicht aus dem Backend ableitbar). Bei sehr kleinen Crops liefert LaMa
 * Matsch — wir lassen den User bis hierher zoomen, danach wird der Slider nicht mehr klein. */
export const MAX_ZOOM_FACTOR = 50;

export interface CropFrameOnScreen {
  x: number;
  y: number;
  size: number;
}

export interface ViewportSize {
  w: number;
  h: number;
}

/** Optionaler Frame-Override (gesetzt vom asymmetrischen Edge-Drag in
 * :file:`src/ui/composer/CropCanvas.tsx`):
 *
 * * ``sizePx`` überschreibt die Default-Share-Kantenlänge; clamped auf
 *   ``[CROP_FRAME_MIN_PX, CROP_FRAME_MAX_SHARE * min(vw, vh)]``.
 * * ``offsetX``/``offsetY`` verschieben den Frame-Mittelpunkt vom
 *   Viewport-Mittelpunkt; clamped, damit der Rahmen vollständig im
 *   Viewport bleibt.
 *
 * Aufrufer ohne Override-Bedarf lassen das Argument weg — alle Default-
 * Aufrufer (Tests, Wheel-Init-Pfad) bleiben dadurch rückwärtskompatibel. */
export interface CropFrameOverride {
  sizePx?: number | null;
  offsetX?: number;
  offsetY?: number;
}

/** Bildschirmfeste Position+Größe des Crop-Rahmens (CSS-Pixel).
 *
 * Bei zu kleinem Viewport (``min(w, h) < CROP_SIZE_MIN_PX``) liefert
 * die Funktion eine 0-Größe — Aufrufer sollten dann nichts rendern;
 * Composer-Mount blockiert die Compose-Aktion bis der Viewport gemessen
 * ist (ResizeObserver-Tick). */
export function computeCropFrameOnScreen(
  viewport: ViewportSize,
  override?: CropFrameOverride,
): CropFrameOnScreen {
  const vw = Math.max(0, viewport.w);
  const vh = Math.max(0, viewport.h);
  const minSide = Math.min(vw, vh);
  if (minSide <= 0) {
    return { x: 0, y: 0, size: 0 };
  }
  const overrideSize = override?.sizePx;
  let size: number;
  if (overrideSize !== null && overrideSize !== undefined) {
    const maxSize = Math.floor(minSide * CROP_FRAME_MAX_SHARE);
    size = Math.max(
      CROP_FRAME_MIN_PX,
      Math.min(maxSize, Math.floor(overrideSize)),
    );
  } else {
    size = Math.floor(minSide * CROP_FRAME_SHARE);
  }
  const baseX = (vw - size) / 2;
  const baseY = (vh - size) / 2;
  const offsetX = override?.offsetX ?? 0;
  const offsetY = override?.offsetY ?? 0;
  const maxOffsetX = Math.max(0, baseX);
  const maxOffsetY = Math.max(0, baseY);
  const clampedOffsetX = Math.max(-maxOffsetX, Math.min(maxOffsetX, offsetX));
  const clampedOffsetY = Math.max(-maxOffsetY, Math.min(maxOffsetY, offsetY));
  const x = Math.floor(baseX + clampedOffsetX);
  const y = Math.floor(baseY + clampedOffsetY);
  return { x, y, size };
}

/** Untere Zoom-Grenze: unter diesem Zoom-Wert wäre das Sample so weit weggezoomt, dass der
 * bildschirmfeste Crop-Rahmen über die Foto-Aussenkante hinausragt. Konsumenten clampen Pan und
 * Zoom auf dieses Minimum. */
export function computeMinZoom(
  sample: Pick<SampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  override?: CropFrameOverride,
): number {
  const frame = computeCropFrameOnScreen(viewport, override);
  if (frame.size <= 0) return 1;
  const minSamplePx = Math.min(sample.width, sample.height);
  if (minSamplePx <= 0) return 1;
  return frame.size / minSamplePx;
}

/** „Fit"-Zoom: das ganze Sample passt möglichst in den Viewport,
 * niemals upscalen über 1.0, niemals unter ``computeMinZoom``
 * (sonst rutscht der Crop-Rahmen über den Foto-Rand).
 *
 * Extrahiert aus ``CropCanvas``'s Initial-Layout-Effect, damit der Fit-Button in der Toolbar
 * dieselbe Mathematik nutzt. */
export function computeFitZoom(
  sample: Pick<SampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  override?: CropFrameOverride,
): number {
  if (sample.width <= 0 || sample.height <= 0) return 1;
  if (viewport.w <= 0 || viewport.h <= 0) return 1;
  const fit = Math.min(
    viewport.w / sample.width,
    viewport.h / sample.height,
    1,
  );
  const minZoom = computeMinZoom(sample, viewport, override);
  return Math.max(fit, minZoom);
}

/** Clamp den Pan-Offset so, dass der Crop-Rahmen vollständig innerhalb
 * des Samples sitzt. Wenn der gegebene Zoom unter ``computeMinZoom``
 * liegt, wird er **nicht** angehoben — das übernimmt der Zoom-Setter
 * vorher. ``zoom`` wird hier nur zur Berechnung des erlaubten Pan-
 * Bereichs verwendet. */
export function clampCropPan(
  pan: { x: number; y: number },
  zoom: number,
  sample: Pick<SampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  override?: CropFrameOverride,
): { x: number; y: number } {
  const frame = computeCropFrameOnScreen(viewport, override);
  if (frame.size <= 0 || zoom <= 0) return pan;

  // Aus den Constraints in der Doku oben:
  //   crop.x ∈ [frame.x + frame.size - sample.w*zoom, frame.x]
  // wenn sample.w*zoom < frame.size, ist das Intervall leer (Sample
  // schmaler als der Rahmen) — wir klemmen auf den Mittelpunkt, der
  // Min-Zoom-Setter wird kurz darauf den Zoom anheben.
  const maxPanX = frame.x;
  const minPanX = frame.x + frame.size - sample.width * zoom;
  const maxPanY = frame.y;
  const minPanY = frame.y + frame.size - sample.height * zoom;

  const x =
    minPanX > maxPanX
      ? (minPanX + maxPanX) / 2
      : Math.min(maxPanX, Math.max(minPanX, pan.x));
  const y =
    minPanY > maxPanY
      ? (minPanY + maxPanY) / 2
      : Math.min(maxPanY, Math.max(minPanY, pan.y));

  return { x, y };
}

/** Zentriert das Sample so, dass das Crop-Quadrat den Foto-Mittelpunkt
 * abdeckt. Wird beim Sample-Drop genutzt, damit der User mit einer
 * sinnvollen Initial-Ansicht startet — kein Random-Pan. */
export function centerCropOnPhoto(
  sample: Pick<SampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  zoom: number,
  override?: CropFrameOverride,
): { x: number; y: number } {
  const frame = computeCropFrameOnScreen(viewport, override);
  const sampleCenterX = sample.width / 2;
  const sampleCenterY = sample.height / 2;
  // screen_x_of_center = crop.x + sampleCenterX * zoom → soll = frame.center
  const frameCenterX = frame.x + frame.size / 2;
  const frameCenterY = frame.y + frame.size / 2;
  return {
    x: frameCenterX - sampleCenterX * zoom,
    y: frameCenterY - sampleCenterY * zoom,
  };
}

/** Crop-Rechteck in Foto-Pixel-Koordinaten — das, was der Backend-
 * Endpoint als ``CropRect`` erwartet.
 *
 * ``size`` wird auf einen Integer gerundet und auf ``min(width, height)`` gedeckelt (der Crop ist
 * quadratisch, kann also nie größer sein als die kürzere Foto-Achse). ``x``/``y`` werden so
 * geclampt, dass ``x + size <= sample.width`` und ``y + size <= sample.height`` — sonst lehnt der
 * Backend-Endpoint mit 400 ab. Ohne den ``size``-Cap könnte ``Math.round(rawSize)`` bei
 * Min-Zoom-Float-Drift um 1 Pixel über die kürzere Foto-Achse hinauslaufen. */
export function computeCropRectInPhotoPx(
  crop: Pick<
    CropSlice,
    'x' | 'y' | 'zoom' | 'frameSizePx' | 'frameOffsetX' | 'frameOffsetY'
  >,
  viewport: ViewportSize,
  sample: Pick<SampleSlice, 'width' | 'height'>,
): { x: number; y: number; size: number } {
  const frame = computeCropFrameOnScreen(viewport, {
    sizePx: crop.frameSizePx ?? null,
    offsetX: crop.frameOffsetX ?? 0,
    offsetY: crop.frameOffsetY ?? 0,
  });
  if (crop.zoom <= 0 || frame.size <= 0) {
    return { x: 0, y: 0, size: 0 };
  }
  const rawSize = frame.size / crop.zoom;
  const rawX = (frame.x - crop.x) / crop.zoom;
  const rawY = (frame.y - crop.y) / crop.zoom;
  const maxSize = Math.max(0, Math.min(sample.width, sample.height));
  const size = Math.max(0, Math.min(maxSize, Math.round(rawSize)));
  const maxX = Math.max(0, sample.width - size);
  const maxY = Math.max(0, sample.height - size);
  const x = Math.max(0, Math.min(maxX, Math.round(rawX)));
  const y = Math.max(0, Math.min(maxY, Math.round(rawY)));
  return { x, y, size };
}
