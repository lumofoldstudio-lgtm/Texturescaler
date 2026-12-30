// Pure-Helfer für die rechteckige Kacheln-Crop-Geometrie.
//
// Liegt in ``src/lib/`` (Leaf-Schicht), damit Store-Selektoren,
// TilesCropCanvas-UI und ``buildTilesComposeRequest`` dieselbe Mathematik
// nutzen können, ohne sich gegenseitig zu kennen. Pure: keine DOM-Refs,
// kein Store-Zugriff.
//
// **Unterschied zum Composer-Crop** (``crop_geometry.ts``): der Composer-Crop-Rahmen ist
// quadratisch („70 % der kürzeren Canvas-Seite"); der Kacheln-Crop-Rahmen ist rechteckig mit frei
// wählbarem Aspekt ``tileWPx/tileHPx``.
//
// Bewusst kein Code-Share mit ``crop_geometry.ts``: die Composer-API
// nimmt ``size`` als Skalar an, hier brauchen wir ``w`` + ``h``. Eine
// gemeinsame parametrisierte Variante wäre größer als beide
// Spezialformen zusammen.
//
// Mathematik im CSS-Transform-Modell ``transform: translate(crop.x,
// crop.y) scale(crop.zoom)`` mit ``transform-origin: 0 0``:
//
//   screen_x = crop.x + photo_x * crop.zoom
//   screen_y = crop.y + photo_y * crop.zoom
//
// Der Crop-Rahmen sitzt **bildschirmfest** mittig im Viewport. Er erfüllt den Aspekt
// ``tileWPx:tileHPx`` und nimmt ``CROP_FRAME_SHARE`` der längeren Achse ein, **bis** die kürzere
// Viewport-Achse zur Klemme wird — dann begrenzt diese Achse das Frame und der Aspekt bleibt
// erhalten.
//
// Import-Regel: ``lib → lib``.

import type { TilesCropSlice, TilesSampleSlice } from './tilesTypes';

/** Anteil der jeweils klemmenden Viewport-Seite, den der Crop-Rahmen
 * einnimmt. Spiegelt :data:`CROP_FRAME_SHARE` aus ``crop_geometry.ts``,
 * damit Composer und Kacheln das gleiche Visual-Verhältnis haben. */
export const TILES_CROP_FRAME_SHARE = 0.7;

/** Harter Anteil der Viewport-Achsen, den der Rahmen auch mit aktivem
 * ``frameHShare``-Override nicht überschreiten darf. Lässt beidseitig
 * 1 % Margin für Letterbox-Optik. */
export const TILES_CROP_FRAME_MAX_SHARE = 0.98;

/** Pixel-Untergrenze für den visuellen Rahmen — verhindert degenerierte
 * Geometrie wenn der User die Kante extrem klein zieht. */
export const TILES_CROP_FRAME_MIN_PX = 32;

/** Untere Pixelgrenze für Crop-Kantenlängen in Foto-Pixeln. Spiegelt
 * :data:`backend.api.schemas.tiles.MIN_CROP_SIZE_PX`. */
export const TILES_CROP_SIZE_MIN_PX = 16;

/** Praktischer Max-Zoom-Cap (analog Composer). Bei sehr kleinen Crops
 * liefert LaMa Matsch — wir lassen den User bis hierher zoomen, danach
 * wird der Slider nicht mehr klein. */
export const TILES_MAX_ZOOM_FACTOR = 50;

export interface TilesCropFrameOnScreen {
  x: number;
  y: number;
  w: number;
  h: number;
}

export interface ViewportSize {
  w: number;
  h: number;
}

/** Tile-Aspekt-Eingabe: minimal-invasive Form, damit Aufrufer kein
 * komplettes :type:`TilesCropSlice` rumreichen müssen (Frame hängt
 * nur am Aspekt, nicht an Pan/Zoom).
 *
 * Optionales ``frameHShare`` überschreibt den Default-Share-basierten
 * Rahmen mit einer expliziten Höhe (Anteil der Viewport-Höhe). Wird
 * vom Edge-Drag im Crop-Canvas gesetzt; Aufrufer ohne Override-Bedarf
 * lassen das Feld weg.
 *
 * Optionale ``frameOffsetX``/``frameOffsetY`` verschieben den Rahmen-
 * Mittelpunkt vom Viewport-Mittelpunkt — gesetzt vom asymmetrischen
 * Edge-Drag (nur die gezogene Kante bewegt sich, der gegenüberliegende
 * Rand bleibt anker). ``0`` oder weggelassen = mittig. */
export interface TilesAspect {
  tileWPx: number;
  tileHPx: number;
  frameHShare?: number | null;
  frameOffsetX?: number;
  frameOffsetY?: number;
}

/** Bildschirmfeste Position+Größe des rechteckigen Crop-Rahmens
 * (CSS-Pixel).
 *
 * Bei degenerierter Eingabe (Viewport 0 oder Aspekt 0) liefert die Funktion eine 0-Größe —
 * Aufrufer sollten dann nichts rendern; der Mount blockiert die Compose-Aktion bis der Viewport
 * vermessen ist. */
export function computeTilesCropFrameOnScreen(
  viewport: ViewportSize,
  aspect: TilesAspect,
): TilesCropFrameOnScreen {
  const vw = Math.max(0, viewport.w);
  const vh = Math.max(0, viewport.h);
  if (vw <= 0 || vh <= 0 || aspect.tileWPx <= 0 || aspect.tileHPx <= 0) {
    return { x: 0, y: 0, w: 0, h: 0 };
  }
  const aspectWH = aspect.tileWPx / aspect.tileHPx;
  let frameW: number;
  let frameH: number;
  if (aspect.frameHShare !== null && aspect.frameHShare !== undefined) {
    // Override-Pfad (Edge-Drag): Höhe = ``frameHShare * vh``, Breite
    // aus Aspekt. Beide Achsen auf ``MAX_SHARE`` des Viewports
    // geklemmt, damit der Rahmen nie über den Viewport hinausläuft;
    // wenn die Breiten-Klemme zuschlägt, schrumpft die Höhe mit
    // (Aspekt bleibt erhalten).
    frameH = vh * aspect.frameHShare;
    frameW = frameH * aspectWH;
    const maxW = vw * TILES_CROP_FRAME_MAX_SHARE;
    const maxH = vh * TILES_CROP_FRAME_MAX_SHARE;
    if (frameW > maxW) {
      frameW = maxW;
      frameH = frameW / aspectWH;
    }
    if (frameH > maxH) {
      frameH = maxH;
      frameW = frameH * aspectWH;
    }
    if (frameH < TILES_CROP_FRAME_MIN_PX) {
      frameH = TILES_CROP_FRAME_MIN_PX;
      frameW = frameH * aspectWH;
    }
    if (frameW < TILES_CROP_FRAME_MIN_PX) {
      frameW = TILES_CROP_FRAME_MIN_PX;
      frameH = frameW / aspectWH;
    }
  } else {
    // Default-Pfad: Frame ist ``share * vw`` breit; Höhe ergibt sich
    // aus Aspekt. Wenn die Höhe > ``share * vh`` → Höhe ist die
    // klemmende Achse.
    const candidateW = vw * TILES_CROP_FRAME_SHARE;
    const candidateH = candidateW / aspectWH;
    if (candidateH <= vh * TILES_CROP_FRAME_SHARE) {
      frameW = candidateW;
      frameH = candidateH;
    } else {
      frameH = vh * TILES_CROP_FRAME_SHARE;
      frameW = frameH * aspectWH;
    }
  }
  const w = Math.floor(frameW);
  const h = Math.floor(frameH);
  // Mittelpunkt-Standard + optionaler Off-Center-Shift. Offset wird so
  // geklemmt, dass der Rahmen vollständig im Viewport bleibt (kein
  // Letterbox-Min-Margin; der User darf bis an die Viewport-Kante
  // ziehen, sonst fühlt sich der Edge-Drag „gummi" an).
  const offsetX = aspect.frameOffsetX ?? 0;
  const offsetY = aspect.frameOffsetY ?? 0;
  const baseX = (vw - w) / 2;
  const baseY = (vh - h) / 2;
  const maxOffsetX = Math.max(0, baseX);
  const maxOffsetY = Math.max(0, baseY);
  const clampedOffsetX = Math.max(-maxOffsetX, Math.min(maxOffsetX, offsetX));
  const clampedOffsetY = Math.max(-maxOffsetY, Math.min(maxOffsetY, offsetY));
  const x = Math.floor(baseX + clampedOffsetX);
  const y = Math.floor(baseY + clampedOffsetY);
  return { x, y, w, h };
}

/** Untere Zoom-Grenze: unter diesem Zoom rutscht der bildschirmfeste
 * Crop-Rahmen über eine Foto-Aussenkante hinaus. Konsumenten clampen
 * Pan und Zoom auf dieses Minimum.
 *
 * Bei rechteckigem Frame klemmen beide Achsen unabhängig — das Max
 * gewinnt. */
export function computeTilesMinZoom(
  sample: Pick<TilesSampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  aspect: TilesAspect,
): number {
  const frame = computeTilesCropFrameOnScreen(viewport, aspect);
  if (frame.w <= 0 || frame.h <= 0) return 1;
  if (sample.width <= 0 || sample.height <= 0) return 1;
  return Math.max(frame.w / sample.width, frame.h / sample.height);
}

/** „Fit"-Zoom: das ganze Sample passt möglichst in den Viewport,
 * niemals upscalen über 1.0, niemals unter ``computeTilesMinZoom``. */
export function computeTilesFitZoom(
  sample: Pick<TilesSampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  aspect: TilesAspect,
): number {
  if (sample.width <= 0 || sample.height <= 0) return 1;
  if (viewport.w <= 0 || viewport.h <= 0) return 1;
  const fit = Math.min(
    viewport.w / sample.width,
    viewport.h / sample.height,
    1,
  );
  const minZoom = computeTilesMinZoom(sample, viewport, aspect);
  return Math.max(fit, minZoom);
}

/** Clamp den Pan-Offset so, dass der rechteckige Crop-Rahmen vollständig
 * innerhalb des Samples sitzt. */
export function clampTilesCropPan(
  pan: { x: number; y: number },
  zoom: number,
  sample: Pick<TilesSampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  aspect: TilesAspect,
): { x: number; y: number } {
  const frame = computeTilesCropFrameOnScreen(viewport, aspect);
  if (frame.w <= 0 || frame.h <= 0 || zoom <= 0) return pan;

  const maxPanX = frame.x;
  const minPanX = frame.x + frame.w - sample.width * zoom;
  const maxPanY = frame.y;
  const minPanY = frame.y + frame.h - sample.height * zoom;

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

/** Zentriert das Sample so, dass das Crop-Rechteck den Foto-Mittelpunkt
 * abdeckt — Initial-Pan beim Sample-Drop, damit der User mit einer
 * sinnvollen Ansicht startet. */
export function centerTilesCropOnPhoto(
  sample: Pick<TilesSampleSlice, 'width' | 'height'>,
  viewport: ViewportSize,
  aspect: TilesAspect,
  zoom: number,
): { x: number; y: number } {
  const frame = computeTilesCropFrameOnScreen(viewport, aspect);
  const sampleCenterX = sample.width / 2;
  const sampleCenterY = sample.height / 2;
  const frameCenterX = frame.x + frame.w / 2;
  const frameCenterY = frame.y + frame.h / 2;
  return {
    x: frameCenterX - sampleCenterX * zoom,
    y: frameCenterY - sampleCenterY * zoom,
  };
}

/** Crop-Rechteck in Foto-Pixel-Koordinaten — das, was der Backend-Endpoint ``POST /tiles-compose``
 * als ``crop`` in :class:`CropRectAB` erwartet.
 *
 * ``w``/``h`` werden auf Integer gerundet und auf ``sample.width`` bzw. ``sample.height``
 * gedeckelt — der Crop kann nie größer sein als das Foto. ``x``/``y`` werden so geclampt, dass
 * ``x + w <= sample.width`` und ``y + h <= sample.height``; sonst lehnt der Endpoint mit 400 ab
 * (Min-Zoom-Float-Drift-Schutz analog Composer). */
export function computeTilesCropRectInPhotoPx(
  crop: Pick<
    TilesCropSlice,
    | 'x'
    | 'y'
    | 'zoom'
    | 'tileWPx'
    | 'tileHPx'
    | 'frameHShare'
    | 'frameOffsetX'
    | 'frameOffsetY'
  >,
  viewport: ViewportSize,
  sample: Pick<TilesSampleSlice, 'width' | 'height'>,
): { x: number; y: number; w: number; h: number } {
  const frame = computeTilesCropFrameOnScreen(viewport, {
    tileWPx: crop.tileWPx,
    tileHPx: crop.tileHPx,
    frameHShare: crop.frameHShare ?? null,
    frameOffsetX: crop.frameOffsetX ?? 0,
    frameOffsetY: crop.frameOffsetY ?? 0,
  });
  if (crop.zoom <= 0 || frame.w <= 0 || frame.h <= 0) {
    return { x: 0, y: 0, w: 0, h: 0 };
  }
  const rawW = frame.w / crop.zoom;
  const rawH = frame.h / crop.zoom;
  const rawX = (frame.x - crop.x) / crop.zoom;
  const rawY = (frame.y - crop.y) / crop.zoom;
  const w = Math.max(0, Math.min(sample.width, Math.round(rawW)));
  const h = Math.max(0, Math.min(sample.height, Math.round(rawH)));
  const maxX = Math.max(0, sample.width - w);
  const maxY = Math.max(0, sample.height - h);
  const x = Math.max(0, Math.min(maxX, Math.round(rawX)));
  const y = Math.max(0, Math.min(maxY, Math.round(rawY)));
  return { x, y, w, h };
}
