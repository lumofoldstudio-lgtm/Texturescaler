// Unit-Tests für die pure Zoom-/Pan-/Tiling-Helfer.
//
// Tabellen + Erwartungswerte hand-gerechnet. Vitest hat keinen JS-Image-Decoder; die Tests laufen
// ohne DOM.

import { describe, expect, it } from 'vitest';

import {
  MAX_CUSTOM_ZOOM,
  MIN_CUSTOM_ZOOM,
  WHEEL_ZOOM_STEP,
  computeFitScale,
  tilingContainerSize,
  zoomAtPoint,
  zoomModeToFactor,
} from '../preview_transform';

describe('computeFitScale', () => {
  it('querformat-Bild in querformat-Container: limitiert durch Breite', () => {
    const s = computeFitScale({ w: 2000, h: 1000 }, { w: 800, h: 600 });
    expect(s).toBeCloseTo(800 / 2000);
  });

  it('hochformat-Bild in querformat-Container: limitiert durch Hoehe', () => {
    const s = computeFitScale({ w: 1000, h: 2000 }, { w: 800, h: 600 });
    expect(s).toBeCloseTo(600 / 2000);
  });

  it('quadratisches Bild in quadratischem Container: identische Skala', () => {
    const s = computeFitScale({ w: 500, h: 500 }, { w: 500, h: 500 });
    expect(s).toBe(1.0);
  });

  it('kleines Bild in grossem Container wird NICHT hochskaliert', () => {
    const s = computeFitScale({ w: 100, h: 100 }, { w: 800, h: 600 });
    expect(s).toBe(1.0);
  });

  it('degenerierte Eingaben (0/negativ) fallen sicher auf 1.0', () => {
    expect(computeFitScale({ w: 0, h: 0 }, { w: 800, h: 600 })).toBe(1.0);
    expect(computeFitScale({ w: 800, h: 600 }, { w: 0, h: 0 })).toBe(1.0);
    expect(computeFitScale({ w: -1, h: -1 }, { w: 800, h: 600 })).toBe(1.0);
  });
});

describe('zoomModeToFactor', () => {
  const img = { w: 4000, h: 4000 };
  const container = { w: 800, h: 800 };

  it('25/50/100 sind feste Werte unabhaengig vom Container', () => {
    expect(zoomModeToFactor('25', 1, img, container)).toBe(0.25);
    expect(zoomModeToFactor('50', 1, img, container)).toBe(0.5);
    expect(zoomModeToFactor('100', 1, img, container)).toBe(1.0);
  });

  it('fit ruft computeFitScale auf', () => {
    const fit = zoomModeToFactor('fit', 1, img, container);
    expect(fit).toBeCloseTo(800 / 4000);
  });

  it('custom clampt auf [MIN_CUSTOM_ZOOM, MAX_CUSTOM_ZOOM]', () => {
    expect(zoomModeToFactor('custom', 0.01, img, container)).toBe(MIN_CUSTOM_ZOOM);
    expect(zoomModeToFactor('custom', 999, img, container)).toBe(MAX_CUSTOM_ZOOM);
    expect(zoomModeToFactor('custom', 1.5, img, container)).toBe(1.5);
  });
});

describe('zoomAtPoint', () => {
  it('Identitaet: gleicher Zoom liefert unveraendertes Pan', () => {
    const pan = { x: 10, y: 20 };
    const result = zoomAtPoint(2.0, 2.0, pan, { x: 100, y: 100 });
    expect(result.x).toBeCloseTo(pan.x);
    expect(result.y).toBeCloseTo(pan.y);
  });

  it('Maus auf Container-Origin und pan=(0,0): Pan bleibt (0,0)', () => {
    const result = zoomAtPoint(1.0, 2.0, { x: 0, y: 0 }, { x: 0, y: 0 });
    expect(result.x).toBe(0);
    expect(result.y).toBe(0);
  });

  it('Maus auf (100,0), Zoom 1->2, pan=(0,0): newPan = (-100, 0)', () => {
    // Bild-Pixel unter Cursor: (100,0)/1 = (100,0).
    // Nach Zoom 2: newPan = 100 - 100*2 = -100.
    const result = zoomAtPoint(1.0, 2.0, { x: 0, y: 0 }, { x: 100, y: 0 });
    expect(result.x).toBeCloseTo(-100);
    expect(result.y).toBeCloseTo(0);
  });

  it('Beachtet bestehendes Pan: Bild-Pixel unter Cursor bleibt stabil', () => {
    // pan=(20,30), Cursor=(80,30), zoom 1 -> imagePixel=(60,0).
    // newZoom 2 -> newPan = (80 - 60*2, 30 - 0*2) = (-40, 30).
    const result = zoomAtPoint(1.0, 2.0, { x: 20, y: 30 }, { x: 80, y: 30 });
    expect(result.x).toBeCloseTo(-40);
    expect(result.y).toBeCloseTo(30);
  });

  it('currentZoom = 0: defensive Identitaet (kein Division-Crash)', () => {
    const result = zoomAtPoint(0, 2.0, { x: 5, y: 5 }, { x: 50, y: 50 });
    expect(result.x).toBe(5);
    expect(result.y).toBe(5);
  });

  // Wheel-Zoom-Schritt (Ctrl + Wheel). 1.1x pro Tick, Maus bei (200, 100), Pan (0, 0), Faktor 1 ->
  // 1.1. Bild-Pixel unter Cursor: (200, 100). Neuer Pan = (200 - 200*1.1, 100 - 100*1.1) = (-20,
  // -10) — also wandert das Bild ein bisschen unter den Cursor, damit derselbe Pixel an Ort und
  // Stelle bleibt.
  it('Wheel-Zoom-Schritt (factor 1.0 -> 1.1, Maus (200,100), Pan (0,0))', () => {
    const newFactor = 1.0 * WHEEL_ZOOM_STEP;
    const result = zoomAtPoint(
      1.0,
      newFactor,
      { x: 0, y: 0 },
      { x: 200, y: 100 },
    );
    expect(result.x).toBeCloseTo(200 - 200 * newFactor);
    expect(result.y).toBeCloseTo(100 - 100 * newFactor);
  });

  // Wheel-Down: gleiche Maus-Position, Faktor 1.0 -> 1/1.1. Bild-Pixel
  // (200, 100), newPan = (200 - 200/1.1, 100 - 100/1.1) ≈ (18.18, 9.09).
  it('Wheel-Down-Schritt (factor 1.0 -> 1/1.1)', () => {
    const newFactor = 1.0 / WHEEL_ZOOM_STEP;
    const result = zoomAtPoint(
      1.0,
      newFactor,
      { x: 0, y: 0 },
      { x: 200, y: 100 },
    );
    expect(result.x).toBeCloseTo(200 - 200 * newFactor);
    expect(result.y).toBeCloseTo(100 - 100 * newFactor);
  });

  // Komposition: zwei Wheel-Schritte hintereinander ergeben dasselbe
  // Ergebnis wie ein direkter Sprung. Sicherstellt, dass der
  // Cursor-stabile-Pixel-Invariant nicht durch Akkumulation kaputt
  // geht.
  it('Komposition: zwei Wheel-Schritte == direkter Sprung 1.0 -> 1.21', () => {
    const mouse = { x: 300, y: 150 };
    const start = { x: 10, y: -5 };
    // Zwei 1.1x Schritte
    const f1 = 1.0 * WHEEL_ZOOM_STEP;
    const f2 = f1 * WHEEL_ZOOM_STEP;
    const step1 = zoomAtPoint(1.0, f1, start, mouse);
    const step2 = zoomAtPoint(f1, f2, step1, mouse);
    const direct = zoomAtPoint(1.0, f2, start, mouse);
    expect(step2.x).toBeCloseTo(direct.x);
    expect(step2.y).toBeCloseTo(direct.y);
  });

  // Fit -> Custom: Wechsel aus dem Fit-Modus mit zentrierten Offsets
  // muss den Cursor-Pixel stabil halten. Beispiel: Fit-Faktor 0.4,
  // zentrierte Offsets (160, 100), Maus bei (400, 300) -> Bild-Pixel
  // ((400-160)/0.4, (300-100)/0.4) = (600, 500). Custom-Faktor 0.44
  // -> newPan = (400 - 600*0.44, 300 - 500*0.44) = (136, 80).
  it('Fit -> Custom-Sprung: Bild-Pixel unter Cursor bleibt stabil', () => {
    const fitFactor = 0.4;
    const customFactor = fitFactor * WHEEL_ZOOM_STEP;
    const renderedPan = { x: 160, y: 100 };
    const mouse = { x: 400, y: 300 };
    const result = zoomAtPoint(fitFactor, customFactor, renderedPan, mouse);
    expect(result.x).toBeCloseTo(400 - 600 * customFactor);
    expect(result.y).toBeCloseTo(300 - 500 * customFactor);
  });
});

describe('tilingContainerSize (TilingCount)', () => {
  it('2x2 quadratisch: cols * tile.w und rows * tile.h', () => {
    const r = tilingContainerSize(
      { w: 200, h: 200 },
      { cols: 2, rows: 2 },
      { w: 1000, h: 1000 },
    );
    expect(r.width).toBe(400);
    expect(r.height).toBe(400);
    expect(r.clamped).toBe(false);
  });

  it('3x3 quadratisch', () => {
    const r = tilingContainerSize(
      { w: 100, h: 100 },
      { cols: 3, rows: 3 },
      { w: 800, h: 800 },
    );
    expect(r.width).toBe(300);
    expect(r.height).toBe(300);
    expect(r.clamped).toBe(false);
  });

  it('4x4 quadratisch passt knapp in den Container', () => {
    const r = tilingContainerSize(
      { w: 150, h: 150 },
      { cols: 4, rows: 4 },
      { w: 800, h: 800 },
    );
    expect(r.width).toBe(600);
    expect(r.height).toBe(600);
    expect(r.clamped).toBe(false);
  });

  it('Rechteckig 6x2 (Plankenstreifen): Achsen unabhaengig', () => {
    // cols=6, rows=2 → wantedW = 6*100 = 600, wantedH = 2*100 = 200.
    const r = tilingContainerSize(
      { w: 100, h: 100 },
      { cols: 6, rows: 2 },
      { w: 1000, h: 1000 },
    );
    expect(r.width).toBe(600);
    expect(r.height).toBe(200);
    expect(r.clamped).toBe(false);
  });

  it('Rechteckig 2x6 (vertikal): Achsen unabhaengig', () => {
    const r = tilingContainerSize(
      { w: 100, h: 100 },
      { cols: 2, rows: 6 },
      { w: 1000, h: 1000 },
    );
    expect(r.width).toBe(200);
    expect(r.height).toBe(600);
    expect(r.clamped).toBe(false);
  });

  it('Achse sprengt available: clamp pro Achse, clamped=true', () => {
    // wantedW = 4*500 = 2000 > 800 → klampt auf 800.
    // wantedH = 4*500 = 2000 > 600 → klampt auf 600.
    const r = tilingContainerSize(
      { w: 500, h: 500 },
      { cols: 4, rows: 4 },
      { w: 800, h: 600 },
    );
    expect(r.width).toBe(800);
    expect(r.height).toBe(600);
    expect(r.clamped).toBe(true);
  });

  it('Nur Breite sprengt available: width klampt, height passt', () => {
    // wantedW = 8*200 = 1600 > 800 → klampt; wantedH = 2*200 = 400 < 1000.
    const r = tilingContainerSize(
      { w: 200, h: 200 },
      { cols: 8, rows: 2 },
      { w: 800, h: 1000 },
    );
    expect(r.width).toBe(800);
    expect(r.height).toBe(400);
    expect(r.clamped).toBe(true);
  });

  it('Nicht-quadratische Kachel: Achsen unabhaengig multipliziert', () => {
    // tile 400×200, count 2×2 → wantedW = 800, wantedH = 400.
    const r = tilingContainerSize(
      { w: 400, h: 200 },
      { cols: 2, rows: 2 },
      { w: 1000, h: 1000 },
    );
    expect(r.width).toBe(800);
    expect(r.height).toBe(400);
    expect(r.clamped).toBe(false);
  });

  it('Bild groesser als Container, count 2x2: clamp greift', () => {
    const r = tilingContainerSize(
      { w: 1600, h: 1600 },
      { cols: 2, rows: 2 },
      { w: 500, h: 500 },
    );
    expect(r.width).toBe(500);
    expect(r.height).toBe(500);
    expect(r.clamped).toBe(true);
  });

  it('Bild exakt halb so gross wie Container, 2x2: passt genau', () => {
    // wantedW = 2 * 250 = 500 = available.w → nicht geklampt
    // (Strict > ist die Grenze, nicht >=).
    const r = tilingContainerSize(
      { w: 250, h: 250 },
      { cols: 2, rows: 2 },
      { w: 500, h: 500 },
    );
    expect(r.width).toBe(500);
    expect(r.height).toBe(500);
    expect(r.clamped).toBe(false);
  });

  it('count=0 auf einer Achse: width/height = 0, clamped=false', () => {
    const r = tilingContainerSize(
      { w: 100, h: 100 },
      { cols: 0, rows: 3 },
      { w: 500, h: 500 },
    );
    expect(r.width).toBe(0);
    expect(r.height).toBe(300);
    expect(r.clamped).toBe(false);
  });
});
