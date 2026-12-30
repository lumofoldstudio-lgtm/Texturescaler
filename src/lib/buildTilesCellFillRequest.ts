// Builder für den ``POST /api/v1/tiles-cell-fill``-Multipart-Body.
//
// Backt **eine** Zelle der Kacheln-Pipeline (das „Ecken füllen" der
// 3-Stufen-Pipeline: drehen/zoomen → Ecken füllen → Nähte komponieren).
// Pure-Function-Pattern analog ``buildTilesComposeRequest.ts``: nimmt einen
// Snapshot (Sample + Crop + eine Zelle + Viewport), liefert die deklarative
// ``{ params, sourceBlob, sourceFilename }``-Struktur. Der Aufrufer (GridEditor)
// baut daraus das ``FormData``.
//
// Import-Regel: ``lib → lib``. ``api/types`` wird hier nicht als Quell-Typ genutzt — der Request
// geht als JSON-String im ``params``-Form-Feld (gleiche Begründung wie
// ``buildTilesComposeRequest.ts``).

import {
  TILES_MAX_TILE_PX,
  TILES_MIN_TILE_PX,
  type CellTransform,
  type TilesCropSlice,
  type TilesSampleSlice,
} from './tilesTypes';
import {
  computeTilesCropRectInPhotoPx,
  type ViewportSize,
} from './tiles_crop_geometry';

/** JSON-Shape des ``params``-Form-Felds — spiegelt
 * :class:`backend.api.schemas.tiles.TilesCellFillRequest`. */
export interface TilesCellFillParamsBody {
  tile_w_px: number;
  tile_h_px: number;
  crop: { x: number; y: number; w: number; h: number };
  cell: CellTransform;
  seed: number;
}

/** Deklarativer Multipart-Body. Aufrufer baut daraus ein ``FormData``:
 *
 *   formData.append('source', request.sourceBlob, request.sourceFilename);
 *   formData.append('params', JSON.stringify(request.params));
 */
export interface TilesCellFillMultipartRequest {
  params: TilesCellFillParamsBody;
  sourceBlob: Blob;
  sourceFilename: string;
}

export interface BuildTilesCellFillRequestInput {
  sample: TilesSampleSlice;
  crop: TilesCropSlice;
  cell: CellTransform;
  viewport: ViewportSize;
  seed?: number;
}

/** Baut den ``POST /tiles-cell-fill``-Body für **eine** Zelle.
 *
 * Pre-Validation (Frontend-seitig, damit die UI vorm Roundtrip blockieren
 * kann statt mit RFC-7807-400 zurückzukommen):
 *
 * * Tile-Pixelmaße in ``[TILES_MIN_TILE_PX, TILES_MAX_TILE_PX]``.
 * * Crop-Rect-Geometrie muss positive Pixelmaße haben (Viewport + Sample
 *   vermessen).
 *
 * Der Per-Kachel-Seed wird **nicht** hier abgeleitet — das Backend macht das deterministisch über
 * ``cell.row``/``cell.col`` + ``seed`` (``seed_for_tile``), sodass das gebackene Raster
 * bit-identisch zum entsprechenden Slot in :func:`backend.core.tile_compose.compose_grid` ist. */
export function buildTilesCellFillRequest(
  input: BuildTilesCellFillRequestInput,
): TilesCellFillMultipartRequest {
  const { sample, crop, cell, viewport } = input;
  const seed = input.seed ?? 0;

  if (
    crop.tileWPx < TILES_MIN_TILE_PX ||
    crop.tileWPx > TILES_MAX_TILE_PX ||
    crop.tileHPx < TILES_MIN_TILE_PX ||
    crop.tileHPx > TILES_MAX_TILE_PX
  ) {
    throw new Error(
      `buildTilesCellFillRequest: tile_w_px/tile_h_px außerhalb [${TILES_MIN_TILE_PX}, ${TILES_MAX_TILE_PX}].`,
    );
  }

  const cropRect = computeTilesCropRectInPhotoPx(crop, viewport, sample);
  if (cropRect.w <= 0 || cropRect.h <= 0) {
    throw new Error(
      'buildTilesCellFillRequest: Crop-Pixelmaße sind 0 — Viewport oder Sample noch nicht vermessen.',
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
