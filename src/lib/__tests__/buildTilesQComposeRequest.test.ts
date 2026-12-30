// Tests für den ``/tiles-q-compose``-Multipart-Body-Builder.

import { describe, expect, it } from 'vitest';

import { buildTilesQComposeRequest } from '../buildTilesQComposeRequest';
import {
  TILES_Q_DEFAULT_PATCH_PX,
  TILES_Q_DEFAULT_SEAM_WIDTH_PX,
  TILES_Q_DEFAULT_TILE_PX,
  TILES_Q_DEFAULT_TOLERANCE,
  type GridLayoutQ,
  type TilesQCropSlice,
  type TilesQSampleSlice,
} from '../tilesQTypes';

function makeSample(overrides: Partial<TilesQSampleSlice> = {}): TilesQSampleSlice {
  return {
    file: new File([new Uint8Array([0])], 'sample.png', { type: 'image/png' }),
    width: 2000,
    height: 2000,
    objectUrl: 'blob:fake',
    ...overrides,
  };
}

function makeCrop(overrides: Partial<TilesQCropSlice> = {}): TilesQCropSlice {
  return {
    x: 0,
    y: 0,
    zoom: 1,
    tileWPx: TILES_Q_DEFAULT_TILE_PX,
    tileHPx: TILES_Q_DEFAULT_TILE_PX,
    ...overrides,
  };
}

const DEFAULT_GRID: GridLayoutQ = [
  { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
];

describe('buildTilesQComposeRequest', () => {
  it('liefert params + sourceBlob + sourceFilename', () => {
    const sample = makeSample();
    const req = buildTilesQComposeRequest({
      sample,
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params).toBeDefined();
    expect(req.sourceBlob).toBe(sample.file);
    expect(req.sourceFilename).toBe('sample.png');
  });

  it('reicht Per-Zell-zoom/fine_angle_deg unveraendert ins grid durch', () => {
    const grid: GridLayoutQ = [
      {
        row: 0,
        col: 0,
        rot90: 0,
        flip_x: false,
        flip_y: false,
        zoom: 1.75,
        fine_angle_deg: -8,
      },
    ];
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid,
      viewport: { w: 1000, h: 1000 },
    });
    const cell = req.params.grid[0];
    expect(cell?.zoom).toBe(1.75);
    expect(cell?.fine_angle_deg).toBe(-8);
  });

  it('injiziert filled_cell_id aus cellBakes nur in passende Zellen', () => {
    const grid: GridLayoutQ = [
      { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
      { row: 0, col: 1, rot90: 0, flip_x: true, flip_y: false },
    ];
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid,
      viewport: { w: 1000, h: 1000 },
      cellBakes: {
        '0/1': { cellId: 'f'.repeat(32), previewObjectUrl: 'blob:x' },
      },
    });
    expect(req.params.grid[0]?.filled_cell_id).toBeUndefined();
    expect(req.params.grid[1]?.filled_cell_id).toBe('f'.repeat(32));
  });

  it('reicht tile_w_px/tile_h_px aus dem Crop-Slice durch', () => {
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ tileWPx: 800, tileHPx: 400 }),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
      patchPx: 100,
    });
    expect(req.params.tile_w_px).toBe(800);
    expect(req.params.tile_h_px).toBe(400);
  });

  it('Crop-Rect in Foto-Pixeln folgt der Pan+Zoom-Geometrie (rechteckig)', () => {
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ x: 0, y: 0, zoom: 1, tileWPx: 512, tileHPx: 512 }),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.crop).toEqual({ x: 150, y: 150, w: 700, h: 700 });
  });

  it('default seed=0, default seam/patch/tolerance', () => {
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.seed).toBe(0);
    expect(req.params.seam_width_px).toBe(TILES_Q_DEFAULT_SEAM_WIDTH_PX);
    expect(req.params.patch_px).toBe(TILES_Q_DEFAULT_PATCH_PX);
    expect(req.params.tolerance).toBeCloseTo(TILES_Q_DEFAULT_TOLERANCE);
  });

  it('uebernimmt explizite seed/seam/patch/tolerance', () => {
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
      seed: 42,
      seamWidthPx: 40,
      patchPx: 200,
      tolerance: 0.5,
    });
    expect(req.params.seed).toBe(42);
    expect(req.params.seam_width_px).toBe(40);
    expect(req.params.patch_px).toBe(200);
    expect(req.params.tolerance).toBeCloseTo(0.5);
  });

  it('wirft, wenn das Grid leer ist', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: [],
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/Grid darf nicht leer sein/);
  });

  it('wirft bei tile_w_px ausserhalb der Bounds', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 8 }),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/tile_w_px/);
  });

  it('wirft bei seam_width_px ausserhalb der Bounds', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
        seamWidthPx: 4,
      }),
    ).toThrow(/seam_width_px/);
  });

  it('wirft bei patch_px ausserhalb der Schema-Bounds', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
        patchPx: 8,
      }),
    ).toThrow(/patch_px außerhalb/);
  });

  it('wirft bei patch_px > min(tile_*) // 2', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 200, tileHPx: 200 }),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
        patchPx: 150, // > 200 // 2 = 100
      }),
    ).toThrow(/überschreitet min/);
  });

  it('wirft bei tolerance ausserhalb [0, 1]', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
        tolerance: 1.5,
      }),
    ).toThrow(/tolerance/);
  });

  it('wirft, wenn Komposit das 4096-px-Limit reisst', () => {
    const grid: GridLayoutQ = [];
    for (let r = 0; r < 3; r++) {
      for (let c = 0; c < 3; c++) {
        grid.push({ row: r, col: c, rot90: 0, flip_x: false, flip_y: false });
      }
    }
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 2000, tileHPx: 500 }),
        grid,
        viewport: { w: 1000, h: 1000 },
        patchPx: 100,
      }),
    ).toThrow(/Komposit-Pixelmaße überschreiten/);
  });

  it('wirft, wenn das Crop-Rect Pixelmaße 0 hat', () => {
    expect(() =>
      buildTilesQComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: DEFAULT_GRID,
        viewport: { w: 0, h: 0 },
      }),
    ).toThrow(/Crop-Pixelmaße/);
  });

  it('faellt auf "sample.png" zurueck, wenn die File keinen Namen hat', () => {
    const sample = makeSample({
      file: new File([new Uint8Array([0])], '', { type: 'image/png' }),
    });
    const req = buildTilesQComposeRequest({
      sample,
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.sourceFilename).toBe('sample.png');
  });

  it('kopiert das Grid (kein referenz-shared Mutation-Bug)', () => {
    const grid: GridLayoutQ = [
      { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
    ];
    const req = buildTilesQComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.grid).not.toBe(grid);
    expect(req.params.grid[0]).not.toBe(grid[0]);
  });
});
