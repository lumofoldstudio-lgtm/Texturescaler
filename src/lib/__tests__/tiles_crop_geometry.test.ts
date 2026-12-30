// Tests für die rechteckige Kacheln-Crop-Geometrie.
//
// Branch-freie Mathematik; handgerechnete Erwartungswerte machen Bug-
// Symptome (vertauschte Achsen, falsche Aspekt-Klemmung, off-by-one)
// direkt sichtbar. Spiegel-Pattern zu :file:`crop_geometry.test.ts`.

import { describe, expect, it } from 'vitest';

import {
  TILES_CROP_FRAME_SHARE,
  centerTilesCropOnPhoto,
  clampTilesCropPan,
  computeTilesCropFrameOnScreen,
  computeTilesCropRectInPhotoPx,
  computeTilesFitZoom,
  computeTilesMinZoom,
} from '../tiles_crop_geometry';

describe('computeTilesCropFrameOnScreen', () => {
  it('quadratischer Aspekt + quadratischer Viewport: Frame quadratisch, mittig', () => {
    // Aspekt 1:1, Viewport 1000x1000. Candidate-W = 700, candidate-H = 700.
    // Beide Achsen erfüllt → Frame 700x700 mittig.
    const f = computeTilesCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(f.w).toBe(700);
    expect(f.h).toBe(700);
    expect(f.x).toBe(150);
    expect(f.y).toBe(150);
  });

  it('breiter Aspekt: Frame breiter als hoch, hoehere Achse klemmt', () => {
    // Aspekt 2:1 (tile_w=1024, tile_h=512), Viewport 1000x1000.
    // candidate-W = 700, candidate-H = 350 — h passt in 700, also Frame 700x350.
    const f = computeTilesCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { tileWPx: 1024, tileHPx: 512 },
    );
    expect(f.w).toBe(700);
    expect(f.h).toBe(350);
    expect(f.x).toBe(150);
    expect(f.y).toBe(Math.floor((1000 - 350) / 2));
  });

  it('hoher Aspekt + querformat Viewport: Hoehe klemmt', () => {
    // Aspekt 1:2 (tile_w=300, tile_h=600), Viewport 1200x600.
    // candidate-W = 0.7*1200 = 840, candidate-H = 840*2 = 1680.
    // 1680 > 0.7*600 = 420 → variante B: H = 420, W = 210.
    const f = computeTilesCropFrameOnScreen(
      { w: 1200, h: 600 },
      { tileWPx: 300, tileHPx: 600 },
    );
    expect(f.h).toBe(Math.floor(600 * TILES_CROP_FRAME_SHARE));
    expect(f.w).toBe(Math.floor(420 * (300 / 600)));
  });

  it('Null-Viewport: Frame 0x0', () => {
    const f = computeTilesCropFrameOnScreen(
      { w: 0, h: 0 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(f.w).toBe(0);
    expect(f.h).toBe(0);
  });

  it('Null-Aspekt: Frame 0x0', () => {
    const f = computeTilesCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { tileWPx: 0, tileHPx: 512 },
    );
    expect(f.w).toBe(0);
  });

  it('frameOffsetX/Y verschiebt den Frame off-center', () => {
    // Aspekt 1:1, Viewport 1000x1000 → Frame 700x700, base (150,150).
    // Offset (+50, -30) → x = 200, y = 120.
    const f = computeTilesCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512, frameOffsetX: 50, frameOffsetY: -30 },
    );
    expect(f.w).toBe(700);
    expect(f.h).toBe(700);
    expect(f.x).toBe(200);
    expect(f.y).toBe(120);
  });

  it('frameOffsetX wird auf Viewport-Grenzen geklemmt', () => {
    // Frame 700x700 in 1000x1000 → maxOffsetX = (1000-700)/2 = 150.
    // Anfrage +999 → Frame-Rechte an Viewport-Kante, x = 300.
    const f = computeTilesCropFrameOnScreen(
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512, frameOffsetX: 999 },
    );
    expect(f.x).toBe(300);
    expect(f.x + f.w).toBe(1000);
  });
});

describe('computeTilesMinZoom', () => {
  it('Foto schmaler als Frame in einer Achse → Max-Zoom-Anforderung gewinnt', () => {
    // Viewport 1000x1000, Aspekt 1:1 → Frame 700x700.
    // Sample 400x600 → minZoomW = 700/400=1.75, minZoomH = 700/600≈1.167.
    // → Max = 1.75.
    const z = computeTilesMinZoom(
      { width: 400, height: 600 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(z).toBeCloseTo(1.75, 6);
  });

  it('rechteckiger Frame: beide Achsen unabhaengig geprueft', () => {
    // Aspekt 2:1, Viewport 1000x1000 → Frame 700x350.
    // Sample 1400x1400 → minZoomW = 0.5, minZoomH = 0.25 → max = 0.5.
    const z = computeTilesMinZoom(
      { width: 1400, height: 1400 },
      { w: 1000, h: 1000 },
      { tileWPx: 1024, tileHPx: 512 },
    );
    expect(z).toBeCloseTo(0.5, 6);
  });
});

describe('computeTilesFitZoom', () => {
  it('grosses Foto im 1:1-Viewport → Fit = min(w_ratio, h_ratio, 1)', () => {
    const z = computeTilesFitZoom(
      { width: 4000, height: 3000 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(z).toBeCloseTo(0.25, 6);
  });

  it('kleines Foto: Min-Zoom gewinnt', () => {
    // Sample 400x300, Aspekt 1:1, Viewport 1000x1000 → Frame 700x700.
    // Fit = min(1000/400, 1000/300, 1) = 1.
    // minZoom = max(700/400, 700/300) ≈ 2.333.
    // → max(fit, minZoom) = 2.333.
    const z = computeTilesFitZoom(
      { width: 400, height: 300 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(z).toBeCloseTo(700 / 300, 6);
  });

  it('degenerierte Eingaben liefern 1', () => {
    expect(
      computeTilesFitZoom(
        { width: 0, height: 100 },
        { w: 100, h: 100 },
        { tileWPx: 512, tileHPx: 512 },
      ),
    ).toBe(1);
  });
});

describe('clampTilesCropPan', () => {
  // Aspekt 1:1, Viewport 1000x1000 → Frame 700x700 at (150,150).
  // Sample 2000x2000, zoom=1 → Pan-Bereich x ∈ [-1150, 150].
  it('Pan innerhalb der Grenzen bleibt unveraendert', () => {
    const r = clampTilesCropPan(
      { x: 100, y: -200 },
      1,
      { width: 2000, height: 2000 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(r).toEqual({ x: 100, y: -200 });
  });

  it('Pan rechts ueber Grenze → maxPanX', () => {
    const r = clampTilesCropPan(
      { x: 500, y: 0 },
      1,
      { width: 2000, height: 2000 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(r.x).toBe(150);
  });

  it('Rechteckiger Frame: getrennte Pan-Grenzen pro Achse', () => {
    // Aspekt 2:1, Viewport 1000x1000 → Frame 700x350 at (150, 325).
    // Sample 2000x2000, zoom=1 → x-Bereich [-1150, 150]; y-Bereich [325+350-2000, 325] = [-1325, 325].
    const r = clampTilesCropPan(
      { x: 0, y: 1000 },
      1,
      { width: 2000, height: 2000 },
      { w: 1000, h: 1000 },
      { tileWPx: 1024, tileHPx: 512 },
    );
    expect(r.x).toBe(0);
    expect(r.y).toBe(325);
  });

  it('Sample schmaler als Frame in einer Achse → Pan landet im Intervall-Mittelpunkt', () => {
    // Sample 400x400, Aspekt 1:1, Viewport 1000x1000 → Frame 700x700.
    // sample.w*zoom = 400 < 700 → Pan-Mittelpunkt = (150 + 150+700-400) / 2 = 300.
    const r = clampTilesCropPan(
      { x: 999, y: 999 },
      1,
      { width: 400, height: 400 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
    );
    expect(r.x).toBeCloseTo(300, 6);
    expect(r.y).toBeCloseTo(300, 6);
  });
});

describe('centerTilesCropOnPhoto', () => {
  it('zentriert den Foto-Mittelpunkt unter dem rechteckigen Frame', () => {
    // Sample 2000x1500, Aspekt 1:1 → Frame 700x700 at (150,150).
    // Foto-Mitte * zoom = (1000, 750). Frame-Mitte = (500, 500).
    // pan = (500-1000, 500-750) = (-500, -250).
    const r = centerTilesCropOnPhoto(
      { width: 2000, height: 1500 },
      { w: 1000, h: 1000 },
      { tileWPx: 512, tileHPx: 512 },
      1,
    );
    expect(r.x).toBe(-500);
    expect(r.y).toBe(-250);
  });
});

describe('computeTilesCropRectInPhotoPx', () => {
  it('zoom=1, pan=0, Aspekt 1:1 → Crop bei (150,150) 700x700 in 1000x1000-Viewport', () => {
    const r = computeTilesCropRectInPhotoPx(
      { x: 0, y: 0, zoom: 1, tileWPx: 512, tileHPx: 512 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r).toEqual({ x: 150, y: 150, w: 700, h: 700 });
  });

  it('zoom=2, Crop-Foto-Groesse halbiert', () => {
    const r = computeTilesCropRectInPhotoPx(
      { x: 0, y: 0, zoom: 2, tileWPx: 512, tileHPx: 512 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.w).toBe(350);
    expect(r.h).toBe(350);
  });

  it('rechteckiger Frame + Pan: w und h folgen den Frame-Achsen', () => {
    // Aspekt 2:1 → Frame 700x350 at (150, 325).
    // zoom=1, pan=(-100, 0) → x = (150 - (-100)) = 250, y = 325.
    const r = computeTilesCropRectInPhotoPx(
      { x: -100, y: 0, zoom: 1, tileWPx: 1024, tileHPx: 512 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.w).toBe(700);
    expect(r.h).toBe(350);
    expect(r.x).toBe(250);
    expect(r.y).toBe(325);
  });

  it('clampt out-of-bounds → x landet auf max', () => {
    const r = computeTilesCropRectInPhotoPx(
      { x: -3000, y: 0, zoom: 1, tileWPx: 512, tileHPx: 512 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r.x).toBe(2000 - 700);
    expect(r.w).toBe(700);
  });

  it('clampt h auf sample.height (rechteckiger Frame, hohe Foto-Achse zu klein)', () => {
    // Aspekt 1:1, Viewport 1000x1000 → Frame 700x700.
    // Sample 1080x608 → bei minZoom ist h=608, der Round-Drift muss bei <=608 landen.
    const sample = { width: 1080, height: 608 };
    const viewport = { w: 800, h: 600 };
    const minZoom = computeTilesMinZoom(sample, viewport, {
      tileWPx: 512,
      tileHPx: 512,
    });
    const r = computeTilesCropRectInPhotoPx(
      { x: 0, y: 0, zoom: minZoom, tileWPx: 512, tileHPx: 512 },
      viewport,
      sample,
    );
    expect(r.w).toBeLessThanOrEqual(sample.width);
    expect(r.h).toBeLessThanOrEqual(sample.height);
    expect(r.x + r.w).toBeLessThanOrEqual(sample.width);
    expect(r.y + r.h).toBeLessThanOrEqual(sample.height);
  });

  it('Null-Zoom liefert (0,0,0,0)', () => {
    const r = computeTilesCropRectInPhotoPx(
      { x: 0, y: 0, zoom: 0, tileWPx: 512, tileHPx: 512 },
      { w: 1000, h: 1000 },
      { width: 2000, height: 2000 },
    );
    expect(r).toEqual({ x: 0, y: 0, w: 0, h: 0 });
  });
});
