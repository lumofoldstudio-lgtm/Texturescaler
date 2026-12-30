// Pure-Tests für die Crop-Geometrie-Helpers.
//
// Handgerechnete Erwartungswerte; das Modul ist branch-frei genug,
// dass die Tests Bug-Symptome (off-by-one, falsche Achse, Min-Zoom-
// vertauscht) direkt sichtbar machen.

import { describe, expect, it } from 'vitest';

import {
  CROP_FRAME_SHARE,
  centerCropOnPhoto,
  clampCropPan,
  computeCropFrameOnScreen,
  computeCropRectInPhotoPx,
  computeFitZoom,
  computeMinZoom,
} from '../crop_geometry';

describe('computeCropFrameOnScreen', () => {
  it('quadratischer Viewport: Crop ist 70% mittig', () => {
    const f = computeCropFrameOnScreen({ w: 1000, h: 1000 });
    expect(f.size).toBe(700);
    expect(f.x).toBe(150);
    expect(f.y).toBe(150);
  });

  it('querformat Viewport: Crop folgt der kuerzeren Achse', () => {
    const f = computeCropFrameOnScreen({ w: 1200, h: 800 });
    const expectedSize = Math.floor(800 * CROP_FRAME_SHARE);
    expect(f.size).toBe(expectedSize);
    expect(f.x).toBe(Math.floor((1200 - expectedSize) / 2));
    expect(f.y).toBe(Math.floor((800 - expectedSize) / 2));
  });

  it('Null-Viewport: Crop-Groesse 0', () => {
    const f = computeCropFrameOnScreen({ w: 0, h: 0 });
    expect(f.size).toBe(0);
  });

  it('sizePx-Override + Offset verschieben den Frame off-center', () => {
    // Viewport 1000x1000 → Default 700. Override 500 → size=500, base
    // (250, 250). Offset (+30, -20) → (280, 230).
    const f = computeCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { sizePx: 500, offsetX: 30, offsetY: -20 },
    );
    expect(f.size).toBe(500);
    expect(f.x).toBe(280);
    expect(f.y).toBe(230);
  });

  it('Offset wird auf Viewport-Grenzen geklemmt', () => {
    // Override 500 → maxOffset = (1000-500)/2 = 250. Anfrage +999 → 250.
    const f = computeCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { sizePx: 500, offsetX: 999 },
    );
    expect(f.x).toBe(500);
    expect(f.x + f.size).toBe(1000);
  });

  it('sizePx-Override wird auf [MIN_PX, MAX_SHARE*minSide] geklemmt', () => {
    // Viewport 1000x1000 → maxSize = floor(1000 * 0.98) = 980.
    const tooBig = computeCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { sizePx: 5000 },
    );
    expect(tooBig.size).toBe(980);
    const tooSmall = computeCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { sizePx: 4 },
    );
    expect(tooSmall.size).toBe(32);
  });
});

describe('computeMinZoom', () => {
  it('Foto schmaler als Frame → Min-Zoom > 1', () => {
    // Frame = floor(0.7*1000)=700. Sample 400 → min-zoom = 700/400 = 1.75
    const z = computeMinZoom({ width: 400, height: 600 }, { w: 1000, h: 1000 });
    expect(z).toBeCloseTo(1.75, 6);
  });

  it('Foto deutlich groesser als Frame → Min-Zoom < 1', () => {
    const z = computeMinZoom({ width: 4000, height: 3000 }, { w: 1000, h: 1000 });
    expect(z).toBeCloseTo(700 / 3000, 6);
  });
});

describe('computeFitZoom', () => {
  it('grosses Foto, Viewport groesser als nicht — Fit clampt auf 1.0', () => {
    // Sample 400x300 in 1000x1000-Viewport: 1000/400=2.5, 1000/300≈3.33 → Fit=1.
    // Min-Zoom = 700/300 ≈ 2.33 → Resultat ist max(1, 2.33) = 2.33.
    // Sprich: bei kleinem Foto liegt Fit unter Min-Zoom → Min-Zoom gewinnt.
    const z = computeFitZoom({ width: 400, height: 300 }, { w: 1000, h: 1000 });
    expect(z).toBeCloseTo(700 / 300, 6);
  });

  it('Foto deutlich groesser als Viewport → Fit-Wert ist Verhaeltnis kuerzere Achse', () => {
    const z = computeFitZoom({ width: 4000, height: 3000 }, { w: 1000, h: 1000 });
    // min(1000/4000, 1000/3000, 1) = 0.25; Min-Zoom = 700/3000 ≈ 0.233.
    expect(z).toBeCloseTo(0.25, 6);
  });

  it('degenerierte Eingaben liefern 1', () => {
    expect(computeFitZoom({ width: 0, height: 100 }, { w: 100, h: 100 })).toBe(1);
    expect(computeFitZoom({ width: 100, height: 100 }, { w: 0, h: 0 })).toBe(1);
  });
});

describe('clampCropPan', () => {
  // Frame in 1000x1000 Viewport: size=700, x=150, y=150.
  // Sample 2000x2000, zoom=1.
  // Pan-Bereich: x ∈ [150+700-2000*1, 150] = [-1150, 150]; analog y.
  it('Pan innerhalb der Grenzen bleibt unveraendert', () => {
    const r = clampCropPan(
      { x: 100, y: -200 },
      1,
      { width: 2000, height: 2000 },
      { w: 1000, h: 1000 },
    );
    expect(r).toEqual({ x: 100, y: -200 });
  });

  it('Pan rechts der Obergrenze wird auf maxPanX geclamped', () => {
    const r = clampCropPan(
      { x: 500, y: 0 },
      1,
      { width: 2000, height: 2000 },
      { w: 1000, h: 1000 },
    );
    expect(r.x).toBe(150);
  });

  it('Pan links der Untergrenze wird auf minPanX geclamped', () => {
    const r = clampCropPan(
      { x: -2000, y: 0 },
      1,
      { width: 2000, height: 2000 },
      { w: 1000, h: 1000 },
    );
    expect(r.x).toBe(-1150);
  });

  it('Sample kleiner als Frame (Foto zu schmal bei diesem Zoom): Pan landet im Intervall-Mittelpunkt', () => {
    // sample.w*zoom = 400 < 700 (Frame-Größe) → Intervall leer → Mittelpunkt
    const r = clampCropPan(
      { x: 999, y: 999 },
      1,
      { width: 400, height: 400 },
      { w: 1000, h: 1000 },
    );
    // Erwartung: (150 + 150 + 700 - 400*1) / 2 = (150 + 450) / 2 = 300
    expect(r.x).toBeCloseTo(300, 6);
    expect(r.y).toBeCloseTo(300, 6);
  });
});

describe('centerCropOnPhoto', () => {
  it('zentriert das Foto so, dass die Foto-Mitte unter der Frame-Mitte sitzt', () => {
    const r = centerCropOnPhoto(
      { width: 2000, height: 1500 },
      { w: 1000, h: 1000 },
      1,
    );
    // Frame-Mitte = (150+350, 150+350) = (500, 500). Foto-Mitte * zoom = (1000, 750).
    // pan = frame_mitte - foto_mitte*zoom = (500-1000, 500-750) = (-500, -250)
    expect(r.x).toBe(-500);
    expect(r.y).toBe(-250);
  });
});

describe('computeCropRectInPhotoPx', () => {
  // Viewport 1000x1000, Frame size=700 at (150,150).
  it('zoom=1, pan=0 → Crop bei (150,150) Foto-Pixel, Size 700', () => {
    const r = computeCropRectInPhotoPx(
      { x: 0, y: 0, zoom: 1 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r).toEqual({ x: 150, y: 150, size: 700 });
  });

  it('zoom=2, pan=0 → Foto doppelt so groß auf Screen, Crop-Foto-Groesse halbiert', () => {
    const r = computeCropRectInPhotoPx(
      { x: 0, y: 0, zoom: 2 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.size).toBe(350);
    expect(r.x).toBe(75);
    expect(r.y).toBe(75);
  });

  it('pan verschiebt das Crop-Rect in Foto-Pixeln entsprechend', () => {
    // Bei pan.x = -100, zoom=1 ist der Crop-Rect-Start = (150 - (-100)) = 250.
    const r = computeCropRectInPhotoPx(
      { x: -100, y: 0, zoom: 1 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.x).toBe(250);
    expect(r.size).toBe(700);
  });

  it('clampt out-of-bounds-Crop auf den Foto-Rand', () => {
    // Pan so weit nach rechts, dass das Crop-Rect rechnerisch über den
    // Foto-Rand ginge → x wird auf max gepresst.
    const r = computeCropRectInPhotoPx(
      { x: -3000, y: 0, zoom: 1 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.x).toBe(2000 - 700);
    expect(r.size).toBe(700);
  });

  it('Null-Zoom liefert Size 0 (Defensive)', () => {
    const r = computeCropRectInPhotoPx(
      { x: 0, y: 0, zoom: 0 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.size).toBe(0);
  });

  it('Min-Zoom-Float-Drift: size darf min(width,height) nicht ueberlaufen', () => {
    // Reproduktion des 400-Berichts: 1080×608-Sample, Composer auf
    // Min-Zoom — ``Math.round(rawSize)`` lieferte 609 und der Backend-
    // Crop ragte um 1 px über die untere Foto-Kante. Mit dem Size-Cap
    // auf ``min(width, height) = 608`` bleibt der Crop sauber innerhalb.
    const sample = { width: 1080, height: 608 };
    const viewport = { w: 800, h: 600 };
    // Min-Zoom so, dass Crop-Frame == kürzere Foto-Achse (608 px).
    const minZoom = computeMinZoom(sample, viewport);
    const r = computeCropRectInPhotoPx(
      { x: 0, y: 0, zoom: minZoom },
      viewport,
      sample,
    );
    expect(r.size).toBeLessThanOrEqual(sample.height);
    expect(r.size).toBeLessThanOrEqual(sample.width);
    expect(r.y + r.size).toBeLessThanOrEqual(sample.height);
    expect(r.x + r.size).toBeLessThanOrEqual(sample.width);
  });
});
