// Pure-Helfer für die „schwarz-freie" Klemm-Region des Crop-Overlays.
//
// Hintergrund: in der Live-Vorschau erzeugt allein die Fein-Rotation
// (``rotate_deg != 0``) schwarze Eck-Dreiecke — das gedrehte Bild sitzt
// zentriert in seiner mitwachsenden Bounding-Box (= die Vorschau-Bühne).
// ``rotate_quarter``/``flip_*`` sind verlustfrei (kein Schwarz). Der
// Crop-Rahmen soll nie ins Schwarze gezogen werden können, also klemmen
// wir ihn auf das **größte achsen-parallele Rechteck, das vollständig in
// das gedrehte Bild passt** (Standard-Formel „rotatedRectWithMaxArea",
// zentriert) — ausgedrückt als Fraktions-Bounds 0..1 relativ zur Bühne.
//
// Wird ein gefüllter KI/Quilting-Render gezeigt (kein Schwarz) ODER ist
// ``rotate_deg == 0``, ist die ganze Bühne frei → ``{0,0,1,1}``. Diese
// Fallunterscheidung trifft der Aufrufer (DetailPane), hier deckt der
// ``rotate_deg == 0``-Zweig den Identity-Fall ab.
//
// Import-Regel: ``lib → lib`` — keine DOM-/Store-/API-Imports.

import type { CropRect } from './libraryTypes';

/** Die ganze Bühne (kein Clamp). */
const FULL_BOUNDS: CropRect = { x: 0, y: 0, w: 1, h: 1 };

/**
 * Maße des größten achsen-parallelen Rechtecks, das in ein um ``angleRad``
 * gedrehtes ``w × h``-Rechteck passt. Klassische Lösung („largest rotated
 * rect with max area"); arbeitet mit Beträgen von sin/cos, ist also
 * symmetrisch für ±Winkel. Liefert Maße in denselben Einheiten wie
 * ``w``/``h``.
 */
function rotatedRectWithMaxArea(
  w: number,
  h: number,
  angleRad: number,
): { w: number; h: number } {
  if (w <= 0 || h <= 0) return { w: 0, h: 0 };
  const sinA = Math.abs(Math.sin(angleRad));
  const cosA = Math.abs(Math.cos(angleRad));
  const widthIsLonger = w >= h;
  const sideLong = widthIsLonger ? w : h;
  const sideShort = widthIsLonger ? h : w;

  // Halbe Diagonale fällt mit einem Eck zusammen (sehr flache oder
  // 45°-nahe Winkel): das eingeschriebene Rechteck ist degeneriert und
  // berührt nur eine Kante. Dann liegt die Lösung auf der kürzeren Seite.
  if (sideShort <= 2 * sinA * cosA * sideLong || Math.abs(sinA - cosA) < 1e-10) {
    const x = 0.5 * sideShort;
    const wr = widthIsLonger ? x / sinA : x / cosA;
    const hr = widthIsLonger ? x / cosA : x / sinA;
    return { w: wr, h: hr };
  }

  const cos2a = cosA * cosA - sinA * sinA;
  return {
    w: (w * cosA - h * sinA) / cos2a,
    h: (h * cosA - w * sinA) / cos2a,
  };
}

/**
 * Schwarz-freie Klemm-Region als Fraktions-Bounds (0..1) relativ zur
 * post-Transform-Bounding-Box (= Vorschau-Bühne).
 *
 * @param rotateDeg Fein-Rotation in Grad (Slider-Bereich −45..45). Nur
 *   dieser Wert erzeugt Schwarz; das Vorzeichen ist egal (symmetrisch).
 * @param aspect Bild-Seitenverhältnis ``W/H`` **nach** der verlustfreien
 *   Quarter-/Flip-Ausrichtung (``previewAspect`` im DetailPane). Maße sind
 *   skalierungsinvariant — nur das Verhältnis zählt.
 * @returns ``{x,y,w,h}`` mit dem größten zentrierten, schwarz-freien
 *   Rechteck. Bei ``rotateDeg == 0`` (oder degenerierten Eingaben) die
 *   ganze Bühne ``{0,0,1,1}``.
 */
export function cropContentBounds(
  rotateDeg: number,
  aspect: number,
): CropRect {
  if (!Number.isFinite(rotateDeg) || !Number.isFinite(aspect) || aspect <= 0) {
    return FULL_BOUNDS;
  }
  const angleRad = (rotateDeg * Math.PI) / 180;
  const sinA = Math.abs(Math.sin(angleRad));
  if (sinA < 1e-9) {
    // Kein (effektiver) Winkel → kein Schwarz → ganze Bühne frei.
    return FULL_BOUNDS;
  }
  const cosA = Math.abs(Math.cos(angleRad));

  // Maße skalierungsinvariant: w = aspect, h = 1.
  const w = aspect;
  const h = 1;
  const inner = rotatedRectWithMaxArea(w, h, angleRad);

  // Bounding-Box des gedrehten Bildes (= Bühnen-Maße in denselben
  // Einheiten). Das eingeschriebene Rechteck sitzt darin zentriert.
  const boxW = w * cosA + h * sinA;
  const boxH = w * sinA + h * cosA;
  if (boxW <= 0 || boxH <= 0) return FULL_BOUNDS;

  const fracW = Math.max(0, Math.min(1, inner.w / boxW));
  const fracH = Math.max(0, Math.min(1, inner.h / boxH));
  return {
    x: (1 - fracW) / 2,
    y: (1 - fracH) / 2,
    w: fracW,
    h: fracH,
  };
}

/**
 * Schiebt/schrumpft einen Crop in die Bounds (Re-Klemm-Regel): erst die Maße auf die Bounds
 * deckeln, dann die Ecke in den erlaubten Bereich schieben. Damit bleibt der Rahmen beim Wechsel
 * der Region (Rotation / Füll-Zustand ändert sich) nie im Schwarzen stehen.
 */
export function clampCropToBounds(crop: CropRect, bounds: CropRect): CropRect {
  const w = Math.min(crop.w, bounds.w);
  const h = Math.min(crop.h, bounds.h);
  const x = Math.min(Math.max(crop.x, bounds.x), bounds.x + bounds.w - w);
  const y = Math.min(Math.max(crop.y, bounds.y), bounds.y + bounds.h - h);
  return { x, y, w, h };
}
