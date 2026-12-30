// Tests für den ``/compose``-Multipart-Body-Builder.
//
// Die Funktion ist pure; ``FormData`` baut der
// Aufrufer aus den drei Feldern des Returns.

import { describe, expect, it } from 'vitest';

import {
  DEFAULT_COMPOSE_SEAM_WIDTH_PCT,
  buildComposeRequest,
} from '../buildComposeRequest';
import type { CropSlice, SampleSlice } from '../composerTypes';

function makeSample(overrides: Partial<SampleSlice> = {}): SampleSlice {
  return {
    file: new File([new Uint8Array([0])], 'sample.png', { type: 'image/png' }),
    width: 2000,
    height: 2000,
    objectUrl: 'blob:fake',
    ...overrides,
  };
}

function makeCrop(overrides: Partial<CropSlice> = {}): CropSlice {
  return {
    x: 0,
    y: 0,
    zoom: 1,
    masterCm: 40,
    ...overrides,
  };
}

describe('buildComposeRequest', () => {
  it('liefert params + sourceBlob + sourceFilename', () => {
    const sample = makeSample();
    const req = buildComposeRequest({
      sample,
      crop: makeCrop(),
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params).toBeDefined();
    expect(req.sourceBlob).toBe(sample.file);
    expect(req.sourceFilename).toBe('sample.png');
  });

  it('reicht master_cm direkt aus dem Crop-Slice durch', () => {
    const req = buildComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ masterCm: 87.5 }),
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.master_cm).toBe(87.5);
  });

  it('Crop-Rect in Foto-Pixeln folgt der Pan+Zoom-Geometrie', () => {
    // Viewport 1000x1000 → Frame size=700 at (150,150); zoom=1, pan=0
    // → cropRect = {x:150, y:150, size:700}
    const req = buildComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ x: 0, y: 0, zoom: 1 }),
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.crop).toEqual({ x: 150, y: 150, size: 700 });
  });

  it('default seed=0 und default seam_width_pct, wenn nicht uebergeben', () => {
    const req = buildComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.seed).toBe(0);
    expect(req.params.seam_width_pct).toBe(DEFAULT_COMPOSE_SEAM_WIDTH_PCT);
  });

  it('uebergebene seed/seam_width_pct werden in params durchgereicht', () => {
    const req = buildComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      viewport: { w: 1000, h: 1000 },
      seed: 42,
      seamWidthPct: 0.1,
    });
    expect(req.params.seed).toBe(42);
    expect(req.params.seam_width_pct).toBe(0.1);
  });

  it('wirft, wenn das Crop-Rect Size 0 hat (Viewport oder Sample noch nicht vermessen)', () => {
    expect(() =>
      buildComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        viewport: { w: 0, h: 0 },
      }),
    ).toThrow(/Crop-Größe/);
  });

  it('uebergebener seam-Slice schreibt seam_width_px_x/_y in den Body', () => {
    const req = buildComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      viewport: { w: 1000, h: 1000 },
      seam: { pxX: 30, pxY: 70 },
    });
    expect(req.params.seam_width_px_x).toBe(30);
    expect(req.params.seam_width_px_y).toBe(70);
  });

  it('ohne seam-Slice bleiben seam_width_px_x/_y undefined (pct-Fallback)', () => {
    const req = buildComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.seam_width_px_x).toBeUndefined();
    expect(req.params.seam_width_px_y).toBeUndefined();
  });

  it('faellt auf "sample.png" zurueck, wenn die File keinen Namen hat', () => {
    const sample = makeSample({
      file: new File([new Uint8Array([0])], '', { type: 'image/png' }),
    });
    const req = buildComposeRequest({
      sample,
      crop: makeCrop(),
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.sourceFilename).toBe('sample.png');
  });
});
