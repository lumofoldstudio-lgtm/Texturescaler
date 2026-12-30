// Tests für den ``/tiles-cell-fill``-Multipart-Body-Builder.
//
// Pure Funktion analog ``buildTilesComposeRequest``: nimmt Sample + Crop +
// eine Zelle + Viewport, liefert ``{ params, sourceBlob, sourceFilename }``.

import { describe, expect, it } from 'vitest';

import { buildTilesCellFillRequest } from '../buildTilesCellFillRequest';
import {
  TILES_DEFAULT_TILE_PX,
  type CellTransform,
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

const CELL: CellTransform = {
  row: 1,
  col: 2,
  rot90: 1,
  flip_x: true,
  flip_y: false,
  zoom: 1.5,
  fine_angle_deg: 4,
};

describe('buildTilesCellFillRequest', () => {
  it('liefert params + sourceBlob + sourceFilename', () => {
    const sample = makeSample();
    const req = buildTilesCellFillRequest({
      sample,
      crop: makeCrop(),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params).toBeDefined();
    expect(req.sourceBlob).toBe(sample.file);
    expect(req.sourceFilename).toBe('sample.png');
  });

  it('reicht tile_w_px/tile_h_px aus dem Crop-Slice durch', () => {
    const req = buildTilesCellFillRequest({
      sample: makeSample(),
      crop: makeCrop({ tileWPx: 800, tileHPx: 400 }),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.tile_w_px).toBe(800);
    expect(req.params.tile_h_px).toBe(400);
  });

  it('Crop-Rect in Foto-Pixeln folgt der Pan+Zoom-Geometrie (rechteckig)', () => {
    const req = buildTilesCellFillRequest({
      sample: makeSample(),
      crop: makeCrop({ x: 0, y: 0, zoom: 1, tileWPx: 512, tileHPx: 512 }),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.crop).toEqual({ x: 150, y: 150, w: 700, h: 700 });
  });

  it('reicht den vollstaendigen Zell-Transform inkl. row/col durch (kopiert)', () => {
    const req = buildTilesCellFillRequest({
      sample: makeSample(),
      crop: makeCrop(),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.params.cell).toEqual(CELL);
    expect(req.params.cell).not.toBe(CELL);
  });

  it('default seed=0, uebernimmt expliziten seed', () => {
    const a = buildTilesCellFillRequest({
      sample: makeSample(),
      crop: makeCrop(),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
    });
    expect(a.params.seed).toBe(0);
    const b = buildTilesCellFillRequest({
      sample: makeSample(),
      crop: makeCrop(),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
      seed: 7,
    });
    expect(b.params.seed).toBe(7);
  });

  it('wirft, wenn tile_w_px ausserhalb der Bounds', () => {
    expect(() =>
      buildTilesCellFillRequest({
        sample: makeSample(),
        crop: makeCrop({ tileWPx: 8 }),
        cell: CELL,
        viewport: { w: 1000, h: 1000 },
      }),
    ).toThrow(/tile_w_px/);
  });

  it('wirft, wenn das Crop-Rect Pixelmaße 0 hat', () => {
    expect(() =>
      buildTilesCellFillRequest({
        sample: makeSample(),
        crop: makeCrop(),
        cell: CELL,
        viewport: { w: 0, h: 0 },
      }),
    ).toThrow(/Crop-Pixelmaße/);
  });

  it('faellt auf "sample.png" zurueck, wenn die File keinen Namen hat', () => {
    const sample = makeSample({
      file: new File([new Uint8Array([0])], '', { type: 'image/png' }),
    });
    const req = buildTilesCellFillRequest({
      sample,
      crop: makeCrop(),
      cell: CELL,
      viewport: { w: 1000, h: 1000 },
    });
    expect(req.sourceFilename).toBe('sample.png');
  });
});
