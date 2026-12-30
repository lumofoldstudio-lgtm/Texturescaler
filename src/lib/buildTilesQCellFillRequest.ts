// Builder für den ``POST /api/v1/tiles-q-cell-fill``-Multipart-Body.
//
// Q-Pendant zu ``buildTilesCellFillRequest.ts``. Backt **eine** Zelle der Kacheln-(Q)-Pipeline
// (das „Ecken füllen" der 3-Stufen-Pipeline). Der Per-Zellen-Void-Fill ist modus-agnostisch
// (geteilter Backend-Worker), daher ist der Body strukturell identisch zur KI-Variante — eigene
// Datei hält die Mode-Insel-Trennung im Frontend.
//
// Import-Regel: ``lib → lib``. Der Request geht als JSON-String im ``params``-Form-Feld (kein
// ``api/types``-Quell-Typ).

import {
  TILES_Q_MAX_TILE_PX,
  TILES_Q_MIN_TILE_PX,
  type CellTransformQ,
  type TilesQCropSlice,
  type TilesQSampleSlice,
} from './tilesQTypes';
import {
  computeTilesCropRectInPhotoPx,
  type ViewportSize,
} from './tiles_crop_geometry';

/** JSON-Shape des ``params``-Form-Felds — spiegelt
 * :class:`backend.api.schemas.tiles_q.TilesQCellFillRequest`. */
export interface TilesQCellFillParamsBody {
  tile_w_px: number;
  tile_h_px: number;
  crop: { x: number; y: number; w: number; h: number };
  cell: CellTransformQ;
  seed: number;
}

/** Deklarativer Multipart-Body. Aufrufer baut daraus ein ``FormData``:
 *
 *   formData.append('source', request.sourceBlob, request.sourceFilename);
 *   formData.append('params', JSON.stringify(request.params));
 */
export interface TilesQCellFillMultipartRequest {
  params: TilesQCellFillParamsBody;
  sourceBlob: Blob;
  sourceFilename: string;
}

export interface BuildTilesQCellFillRequestInput {
  sample: TilesQSampleSlice;
  crop: TilesQCropSlice;
  cell: CellTransformQ;
  viewport: ViewportSize;
  seed?: number;
}

/** Baut den ``POST /tiles-q-cell-fill``-Body für **eine** Zelle.
 *
 * Pre-Validation (Frontend-seitig, blockiert vorm Roundtrip statt 400):
 *
 * * Tile-Pixelmaße in ``[TILES_Q_MIN_TILE_PX, TILES_Q_MAX_TILE_PX]``.
 * * Crop-Rect-Geometrie muss positive Pixelmaße haben.
 *
 * Der Per-Kachel-Seed wird **nicht** hier abgeleitet — das Backend macht das
 * deterministisch über ``cell.row``/``cell.col`` + ``seed``, sodass das
 * gebackene Raster bit-identisch zum entsprechenden Compose-Slot ist. */
export function buildTilesQCellFillRequest(
  input: BuildTilesQCellFillRequestInput,
): TilesQCellFillMultipartRequest {
  const { sample, crop, cell, viewport } = input;
  const seed = input.seed ?? 0;

  if (
    crop.tileWPx < TILES_Q_MIN_TILE_PX ||
    crop.tileWPx > TILES_Q_MAX_TILE_PX ||
    crop.tileHPx < TILES_Q_MIN_TILE_PX ||
    crop.tileHPx > TILES_Q_MAX_TILE_PX
  ) {
    throw new Error(
      `buildTilesQCellFillRequest: tile_w_px/tile_h_px außerhalb [${TILES_Q_MIN_TILE_PX}, ${TILES_Q_MAX_TILE_PX}].`,
    );
  }

  const cropRect = computeTilesCropRectInPhotoPx(crop, viewport, sample);
  if (cropRect.w <= 0 || cropRect.h <= 0) {
    throw new Error(
      'buildTilesQCellFillRequest: Crop-Pixelmaße sind 0 — Viewport oder Sample noch nicht vermessen.',
    );
  }

  return {
    params: {
      tile_w_px: crop.tileWPx,
      tile_h_px: crop.tileHPx,
      crop: cropRect,
      cell: { ...cell },
      seed,
    },
    sourceBlob: sample.file,
    sourceFilename: sample.file.name || 'sample.png',
  };
}
