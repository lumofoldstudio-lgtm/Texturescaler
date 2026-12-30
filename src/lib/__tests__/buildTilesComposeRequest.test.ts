// Tests für den ``/tiles-compose``-Multipart-Body-Builder.
//
// Pure Funktion, FormData baut der
// Aufrufer aus dem Return.

import { describe, expect, it } from 'vitest';

import { buildTilesComposeRequest } from '../buildTilesComposeRequest';
import {
  TILES_DEFAULT_SEAM_WIDTH_PX,
  TILES_DEFAULT_TILE_PX,
  type GridLayout,
  type TilesCropSlice,
  type TilesSampleSlice,
} from '../tilesTypes';

function makeSample(overrides: Partial<TilesSampleSlice> = {}): TilesSampleSlice {
  return {
    file: new File([new Uint8Array([0])], 'sample.png', { type: 'image/png' }),
    width: 2000,
    height: 2000,
    objectUrl: 'blob:fake',
    ...overrides,
  };
}

function makeCrop(overrides: Partial<TilesCropSlice> = {}): TilesCropSlice {
  return {
    x: 0,
    y: 0,
    zoom: 1,
    tileWPx: TILES_DEFAULT_TILE_PX,
    tileHPx: TILES_DEFAULT_TILE_PX,
    ...overrides,
  };
}

const DEFAULT_GRID: GridLayout = [
  { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
];

describe('buildTilesComposeRequest', () => {
  it('liefert params + sourceBlob + sourceFilename', () => {
    const sample = makeSample();
    const req = buildTilesComposeRequest({
      sample,
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params).toBeDefined();
    expect(req.sourceBlob).toBe(sample.file);
    expect(req.sourceFilename).toBe('sample.png');
  });

  it('reicht tile_w_px/tile_h_px aus dem Crop-Slice durch', () => {
    const req = buildTilesComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ tileWPx: 800, tileHPx: 400 }),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.tile_w_px).toBe(800);
    expect(req.params.tile_h_px).toBe(400);
  });

  it('Crop-Rect in Foto-Pixeln folgt der Pan+Zoom-Geometrie (rechteckig)', () => {
    // Aspekt 1:1, Viewport 1000x1000, zoom=1, pan=0
    // → frame=700x700 at (150,150) → cropRect = {x:150, y:150, w:700, h:700}
    const req = buildTilesComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ x: 0, y: 0, zoom: 1, tileWPx: 512, tileHPx: 512 }),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.crop).toEqual({ x: 150, y: 150, w: 700, h: 700 });
  });

  it('liefert das Grid in der gegebenen Reihenfolge (ohne Sortierung)', () => {
    const grid: GridLayout = [
      { row: 1, col: 0, rot90: 0, flip_x: false, flip_y: true },
      { row: 0, col: 1, rot90: 1, flip_x: true, flip_y: false },
      { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
    ];
    const req = buildTilesComposeRequest({
      sample: makeSample(),
      crop: makeCrop({ tileWPx: 512, tileHPx: 512 }),
      grid,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.grid).toHaveLength(3);
    expect(req.params.grid[0]).toEqual(grid[0]);
    expect(req.params.grid[1]).toEqual(grid[1]);
    expect(req.params.grid[2]).toEqual(grid[2]);
  });

  it('default seed=0, default seam_width_px, default soft_edge=false', () => {
    const req = buildTilesComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.seed).toBe(0);
    expect(req.params.seam_width_px).toBe(TILES_DEFAULT_SEAM_WIDTH_PX);
    expect(req.params.soft_edge).toBe(false);
  });

  it('uebernimmt explizite seed/seam_width_px/soft_edge', () => {
    const req = buildTilesComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
      seed: 42,
      seamWidthPx: 40,
      softEdge: true,
    });
    expect(req.params.seed).toBe(42);
    expect(req.params.seam_width_px).toBe(40);
    expect(req.params.soft_edge).toBe(true);
  });

  it('wirft, wenn das Grid leer ist', () => {
    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: [],
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/Grid darf nicht leer sein/);
  });

  it('wirft, wenn tile_w_px ausserhalb der Bounds', () => {
    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 8 }),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/tile_w_px/);

    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 5000 }),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/tile_w_px/);
  });

  it('wirft, wenn seam_width_px ausserhalb der Bounds', () => {
    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
        seamWidthPx: 4,
      }),
    ).toThrow(/seam_width_px/);

    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop(),
        grid: DEFAULT_GRID,
        viewport: { w: 1000, h: 1000 },
        seamWidthPx: 100,
      }),
    ).toThrow(/seam_width_px/);
  });

  it('wirft, wenn Komposit das 4096-px-Limit reisst', () => {
    // 3x3-Grid mit 2000x500-Tiles → komposit = 6000x1500.
    const grid: GridLayout = [];
    for (let r = 0; r < 3; r++) {
      for (let c = 0; c < 3; c++) {
        grid.push({ row: r, col: c, rot90: 0, flip_x: false, flip_y: false });
      }
    }
    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 2000, tileHPx: 500 }),
        grid,
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/Komposit-Pixelmaße überschreiten/);
  });

  it('Limit-Check auch fuer die hohe Achse', () => {
    const grid: GridLayout = [];
    for (let r = 0; r < 9; r++) {
      grid.push({ row: r, col: 0, rot90: 0, flip_x: false, flip_y: false });
    }
    expect(() =>
      buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 512, tileHPx: 512 }),
        grid,
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/Komposit-Pixelmaße überschreiten/);
  });

  it('wirft, wenn das Crop-Rect Pixelmaße 0 hat', () => {
    expect(() =>
      buildTilesComposeRequest({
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
    const req = buildTilesComposeRequest({
      sample,
      crop: makeCrop(),
      grid: DEFAULT_GRID,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.sourceFilename).toBe('sample.png');
  });

  it('kopiert das Grid (kein referenz-shared Mutation-Bug)', () => {
    const grid: GridLayout = [
      { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
    ];
    const req = buildTilesComposeRequest({
      sample: makeSample(),
      crop: makeCrop(),
      grid,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.grid).not.toBe(grid);
    expect(req.params.grid[0]).not.toBe(grid[0]);
  });

  // Gebackene Zellen tragen ihre ``filled_cell_id`` ins Compose-Body, ungebackene nicht.
  describe('cellBakes → filled_cell_id', () => {
    const grid2x1: GridLayout = [
      { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
      { row: 0, col: 1, rot90: 0, flip_x: true, flip_y: false },
    ];

    it('injiziert filled_cell_id nur fuer Zellen im cellBakes-Map', () => {
      const req = buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 512, tileHPx: 512 }),
        grid: grid2x1,
        viewport: { w: 1000, h: 1000 },
        cellBakes: {
          '0/1': { cellId: 'a'.repeat(32), previewObjectUrl: 'blob:baked' },
        },
      });
      const c00 = req.params.grid.find((c) => c.row === 0 && c.col === 0);
      const c01 = req.params.grid.find((c) => c.row === 0 && c.col === 1);
      expect(c00?.filled_cell_id).toBeUndefined();
      expect(c01?.filled_cell_id).toBe('a'.repeat(32));
    });

    it('ohne cellBakes traegt keine Zelle eine filled_cell_id', () => {
      const req = buildTilesComposeRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 512, tileHPx: 512 }),
        grid: grid2x1,
        viewport: { w: 1000, h: 1000 },
      });
      for (const cell of req.params.grid) {
        expect(cell.filled_cell_id).toBeUndefined();
      }
    });
  });
});
