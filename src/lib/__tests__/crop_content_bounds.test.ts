// Unit-Tests für die schwarz-freie Klemm-Region. Erwartungswerte hand-gerechnet
// (rotatedRectWithMaxArea, zentriert).

import { describe, expect, it } from 'vitest';

import {
  clampCropToBounds,
  cropContentBounds,
} from '../crop_content_bounds';

describe('cropContentBounds', () => {
  it('rotate_deg == 0 → ganze Buehne frei {0,0,1,1}', () => {
    expect(cropContentBounds(0, 1)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
    expect(cropContentBounds(0, 1.7777)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
  });

  it('45° eines Quadrats → zentriertes Rechteck w=h=0.5 (Flaeche 0.25)', () => {
    const b = cropContentBounds(45, 1);
    expect(b.w).toBeCloseTo(0.5, 5);
    expect(b.h).toBeCloseTo(0.5, 5);
    expect(b.x).toBeCloseTo(0.25, 5);
    expect(b.y).toBeCloseTo(0.25, 5);
    // Zentriert: x == (1-w)/2.
    expect(b.x).toBeCloseTo((1 - b.w) / 2, 6);
    expect(b.y).toBeCloseTo((1 - b.h) / 2, 6);
  });

  it('Flaeche < 1 und zentriert fuer einen typischen kleinen Winkel', () => {
    const b = cropContentBounds(12, 1.5);
    const area = b.w * b.h;
    expect(area).toBeGreaterThan(0);
    expect(area).toBeLessThan(1);
    expect(b.x).toBeCloseTo((1 - b.w) / 2, 6);
    expect(b.y).toBeCloseTo((1 - b.h) / 2, 6);
  });

  it('symmetrisch fuer ±Winkel (Vorzeichen egal)', () => {
    expect(cropContentBounds(30, 1.3)).toEqual(cropContentBounds(-30, 1.3));
    expect(cropContentBounds(7, 0.8)).toEqual(cropContentBounds(-7, 0.8));
  });

  it('degenerierte Eingaben → ganze Buehne (defensiv)', () => {
    expect(cropContentBounds(20, 0)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
    expect(cropContentBounds(NaN, 1)).toEqual({ x: 0, y: 0, w: 1, h: 1 });
  });
});

describe('clampCropToBounds', () => {
  it('Crop innerhalb der Bounds bleibt unveraendert', () => {
    const crop = { x: 0.3, y: 0.3, w: 0.2, h: 0.2 };
    const bounds = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 };
    expect(clampCropToBounds(crop, bounds)).toEqual(crop);
  });

  it('zu grosser Crop wird auf die Bounds-Maße geschrumpft + zentriert in die Region geschoben', () => {
    // 80%-Default, Bounds = 45°-Quadrat-Region {0.25,0.25,0.5,0.5}.
    const crop = { x: 0.1, y: 0.1, w: 0.8, h: 0.8 };
    const bounds = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 };
    const c = clampCropToBounds(crop, bounds);
    expect(c.w).toBeCloseTo(0.5, 6);
    expect(c.h).toBeCloseTo(0.5, 6);
    // geschrumpft auf Bounds-Größe, also genau in die Region geschoben.
    expect(c.x).toBeCloseTo(0.25, 6);
    expect(c.y).toBeCloseTo(0.25, 6);
  });

  it('verschobener Crop wird in die Region hineingeschoben (kein Schwarz)', () => {
    const crop = { x: 0.6, y: 0.6, w: 0.3, h: 0.3 };
    const bounds = { x: 0.25, y: 0.25, w: 0.5, h: 0.5 };
    const c = clampCropToBounds(crop, bounds);
    // Maße passen (0.3 < 0.5), nur die Ecke wird an den Bounds-Rand geklemmt.
    expect(c.w).toBeCloseTo(0.3, 6);
    expect(c.h).toBeCloseTo(0.3, 6);
    expect(c.x).toBeCloseTo(0.25 + 0.5 - 0.3, 6); // 0.45
    expect(c.y).toBeCloseTo(0.45, 6);
    // Vollständig innerhalb der Bounds.
    expect(c.x).toBeGreaterThanOrEqual(bounds.x - 1e-9);
    expect(c.x + c.w).toBeLessThanOrEqual(bounds.x + bounds.w + 1e-9);
  });
});
