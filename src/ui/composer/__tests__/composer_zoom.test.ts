// Tests für die Composer-Zoom-Pure-Funktionen.
//
//   - Maus-Klick (deltaY = ±100)
//   - Trackpad (deltaY = ±4)
//   - Edge-Case (deltaY = 0)
// Plus die Slider-Mapper, die der Toolbar-Slider-Pfad konsumiert.

import { describe, expect, it } from 'vitest';

import {
  CROP_WHEEL_ZOOM_STEP,
  applyWheelDelta,
  sliderToZoom,
  zoomToSlider,
} from '../composer_zoom';

describe('applyWheelDelta', () => {
  it('Maus-Klick rauf (deltaY=-100) multipliziert mit step', () => {
    const next = applyWheelDelta(1.0, -100, CROP_WHEEL_ZOOM_STEP);
    expect(next).toBeCloseTo(CROP_WHEEL_ZOOM_STEP, 10);
  });

  it('Maus-Klick runter (deltaY=+100) dividiert durch step', () => {
    const next = applyWheelDelta(1.0, 100, CROP_WHEEL_ZOOM_STEP);
    expect(next).toBeCloseTo(1 / CROP_WHEEL_ZOOM_STEP, 10);
  });

  it('Trackpad-Tick rauf (deltaY=-4) ist deutlich feiner als Maus-Klick', () => {
    const next = applyWheelDelta(1.0, -4, CROP_WHEEL_ZOOM_STEP);
    const expected = Math.pow(CROP_WHEEL_ZOOM_STEP, 4 / 100);
    expect(next).toBeCloseTo(expected, 10);
    // Sanity: pro Tick weniger als 1 Prozent Änderung.
    expect(next - 1.0).toBeLessThan(0.01);
  });

  it('Trackpad-Tick runter (deltaY=+4) symmetrisch zum Rauf-Tick', () => {
    const up = applyWheelDelta(1.0, -4, CROP_WHEEL_ZOOM_STEP);
    const down = applyWheelDelta(1.0, 4, CROP_WHEEL_ZOOM_STEP);
    expect(up * down).toBeCloseTo(1.0, 10);
  });

  it('Edge-Case deltaY=0 laesst Zoom unveraendert', () => {
    expect(applyWheelDelta(1.5, 0, CROP_WHEEL_ZOOM_STEP)).toBeCloseTo(1.5, 10);
  });

  it('mehrere Maus-Klicks akkumulieren multiplikativ', () => {
    let zoom = 1.0;
    for (let i = 0; i < 5; i += 1) {
      zoom = applyWheelDelta(zoom, -100, CROP_WHEEL_ZOOM_STEP);
    }
    expect(zoom).toBeCloseTo(Math.pow(CROP_WHEEL_ZOOM_STEP, 5), 10);
  });
});

describe('sliderToZoom / zoomToSlider', () => {
  const MIN = 0.1;
  const MAX = 50;

  it('Slider=0 liefert minZoom', () => {
    expect(sliderToZoom(0, MIN, MAX)).toBeCloseTo(MIN, 10);
  });

  it('Slider=1 liefert maxZoom', () => {
    expect(sliderToZoom(1, MIN, MAX)).toBeCloseTo(MAX, 10);
  });

  it('Slider=0.5 liefert geometrisches Mittel von min/max', () => {
    expect(sliderToZoom(0.5, MIN, MAX)).toBeCloseTo(Math.sqrt(MIN * MAX), 10);
  });

  it('Slider-Werte ausserhalb [0,1] werden geclampt', () => {
    expect(sliderToZoom(-0.5, MIN, MAX)).toBeCloseTo(MIN, 10);
    expect(sliderToZoom(1.5, MIN, MAX)).toBeCloseTo(MAX, 10);
  });

  it('zoomToSlider ist Inverse zu sliderToZoom', () => {
    for (const s of [0, 0.1, 0.25, 0.5, 0.75, 0.9, 1.0]) {
      const zoom = sliderToZoom(s, MIN, MAX);
      const back = zoomToSlider(zoom, MIN, MAX);
      expect(back).toBeCloseTo(s, 8);
    }
  });

  it('zoomToSlider clampt fuer Werte ausserhalb [min, max]', () => {
    expect(zoomToSlider(0.01, MIN, MAX)).toBe(0);
    expect(zoomToSlider(100, MIN, MAX)).toBe(1);
  });

  it('degenerierte Eingaben liefern definiertes Verhalten', () => {
    expect(sliderToZoom(0.5, 0, 10)).toBe(0);
    expect(sliderToZoom(0.5, 5, 5)).toBe(5);
    expect(zoomToSlider(1, 0, 10)).toBe(0);
    expect(zoomToSlider(1, 5, 5)).toBe(0);
  });
});
