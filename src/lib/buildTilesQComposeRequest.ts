// Builder für den ``POST /api/v1/tiles-q-compose``-Multipart-Body.
//
// Pure-Function-Pattern analog ``buildTilesComposeRequest.ts``: nimmt einen Snapshot des
// Tiles-Q-State + Viewport, liefert deklarative ``{ sourceBlob, sourceFilename, params
// }``-Struktur. Der Aufrufer (UI) baut daraus ein ``FormData``-Objekt.
//
// Unterschied zum Builder:
// * ``softEdge`` raus, dafür ``patchPx`` + ``tolerance`` + ``seed`` rein.
//
// Import-Regel: ``lib → lib``. Die Geometrie-Bibliothek ``tiles_crop_geometry.ts`` ist **geteilt**, darum darf sie hier importiert werden.

import {
  TILES_Q_DEFAULT_PATCH_PX,
  TILES_Q_DEFAULT_SEAM_WIDTH_PX,
  TILES_Q_DEFAULT_TOLERANCE,
  TILES_Q_MAX_COMPOSITE_PX,
  TILES_Q_MAX_PATCH_PX,
  TILES_Q_MAX_SEAM_WIDTH_PX,
  TILES_Q_MAX_TILE_PX,
  TILES_Q_MAX_TOLERANCE,
  TILES_Q_MIN_PATCH_PX,
  TILES_Q_MIN_SEAM_WIDTH_PX,
  TILES_Q_MIN_TILE_PX,
  TILES_Q_MIN_TOLERANCE,
  maxPatchPxForTile,
  type CellBakeQ,
  type CellTransformQ,
  type GridLayoutQ,
  type TilesQCropSlice,
  type TilesQSampleSlice,
} from './tilesQTypes';
import {
  computeTilesCropRectInPhotoPx,
  type ViewportSize,
} from './tiles_crop_geometry';

/** JSON-Shape des ``params``-Form-Felds — spiegelt
 * :class:`backend.api.schemas.tiles_q.TilesQComposeRequest`. */
export interface TilesQComposeParamsBody {
  tile_w_px: number;
  tile_h_px: number;
  crop: { x: number; y: number; w: number; h: number };
  /** Per-Zell-Transformen; gebackene Zellen tragen zusätzlich ``filled_cell_id`` (vom Builder aus
   * dem ``cellBakes``-Cache injiziert) — der Compose-Lauf platziert dann das gebackene Raster. */
  grid: (CellTransformQ & { filled_cell_id?: string })[];
  seam_width_px: number;
  patch_px: number;
  tolerance: number;
  seed: number;
}

/** Deklarativer Multipart-Body. Aufrufer baut daraus ein ``FormData``:
 *
 *   formData.append('source', request.sourceBlob, request.sourceFilename);
 *   formData.append('params', JSON.stringify(request.params));
 */
export interface TilesQComposeMultipartRequest {
  params: TilesQComposeParamsBody;
  sourceBlob: Blob;
  sourceFilename: string;
}

export interface BuildTilesQComposeRequestInput {
  sample: TilesQSampleSlice;
  crop: TilesQCropSlice;
  grid: GridLayoutQ;
  viewport: ViewportSize;
  seamWidthPx?: number;
  patchPx?: number;
  tolerance?: number;
  seed?: number;
  /** Gebackene Per-Zellen-Raster (key ``"row/col"``). Cells, deren Key hier liegt, bekommen
   * ``filled_cell_id`` injiziert. */
  cellBakes?: Record<string, CellBakeQ>;
}

function gridDimensions(grid: GridLayoutQ): { rows: number; cols: number } {
  if (grid.length === 0) return { rows: 0, cols: 0 };
  let maxRow = 0;
  let maxCol = 0;
  for (const cell of grid) {
    if (cell.row > maxRow) maxRow = cell.row;
    if (cell.col > maxCol) maxCol = cell.col;
  }
  return { rows: maxRow + 1, cols: maxCol + 1 };
}

/** Baut den ``POST /tiles-q-compose``-Body aus dem Tiles-Q-Snapshot.
 *
 * Pre-Validation (alles im Frontend, damit die UI vorm Roundtrip
 * blockieren kann statt mit RFC-7807-400 zurückzukommen):
 *
 * * Tile-Pixelmaße in ``[TILES_Q_MIN_TILE_PX, TILES_Q_MAX_TILE_PX]``.
 * * Grid darf nicht leer sein.
 * * ``cols * tile_w_px <= 4096`` und ``rows * tile_h_px <= 4096``.
 * * ``seam_width_px`` in ``[TILES_Q_MIN_SEAM_WIDTH_PX, TILES_Q_MAX_SEAM_WIDTH_PX]``.
 * * ``patch_px`` in ``[TILES_Q_MIN_PATCH_PX, TILES_Q_MAX_PATCH_PX]``.
 * * **Constraint:** ``patch_px <= min(tile_h_px, tile_w_px) // 2``. Verstoss → eigene
 *  Fehlermeldung mit konkretem Wert.
 * * ``tolerance`` in ``[0, 1]``.
 *
 * Bei Verletzung wirft :class:`Error` mit deutscher Begründung für den
 * Toolbar-Toast. */
export function buildTilesQComposeRequest(
  input: BuildTilesQComposeRequestInput,
): TilesQComposeMultipartRequest {
  const { sample, crop, grid, viewport } = input;
  const cellBakes = input.cellBakes ?? {};
  const seamWidthPx = input.seamWidthPx ?? TILES_Q_DEFAULT_SEAM_WIDTH_PX;
  const patchPx = input.patchPx ?? TILES_Q_DEFAULT_PATCH_PX;
  const tolerance = input.tolerance ?? TILES_Q_DEFAULT_TOLERANCE;
  const seed = input.seed ?? 0;

  if (
    crop.tileWPx < TILES_Q_MIN_TILE_PX ||
    crop.tileWPx > TILES_Q_MAX_TILE_PX ||
    crop.tileHPx < TILES_Q_MIN_TILE_PX ||
    crop.tileHPx > TILES_Q_MAX_TILE_PX
  ) {
    throw new Error(
      `buildTilesQComposeRequest: tile_w_px/tile_h_px außerhalb [${TILES_Q_MIN_TILE_PX}, ${TILES_Q_MAX_TILE_PX}].`,
    );
  }
  if (grid.length === 0) {
    throw new Error('buildTilesQComposeRequest: Grid darf nicht leer sein.');
  }
  if (
    seamWidthPx < TILES_Q_MIN_SEAM_WIDTH_PX ||
    seamWidthPx > TILES_Q_MAX_SEAM_WIDTH_PX
  ) {
    throw new Error(
      `buildTilesQComposeRequest: seam_width_px außerhalb [${TILES_Q_MIN_SEAM_WIDTH_PX}, ${TILES_Q_MAX_SEAM_WIDTH_PX}].`,
    );
  }
  if (patchPx < TILES_Q_MIN_PATCH_PX || patchPx > TILES_Q_MAX_PATCH_PX) {
    throw new Error(
      `buildTilesQComposeRequest: patch_px außerhalb [${TILES_Q_MIN_PATCH_PX}, ${TILES_Q_MAX_PATCH_PX}].`,
    );
  }
  const maxPatch = maxPatchPxForTile(crop.tileWPx, crop.tileHPx);
  if (patchPx > maxPatch) {
    throw new Error(
      `buildTilesQComposeRequest: patch_px (${patchPx}) überschreitet ` +
        `min(tile_h_px, tile_w_px) // 2 = ${maxPatch}.`,
    );
  }
  if (tolerance < TILES_Q_MIN_TOLERANCE || tolerance > TILES_Q_MAX_TOLERANCE) {
    throw new Error(
      `buildTilesQComposeRequest: tolerance außerhalb [${TILES_Q_MIN_TOLERANCE}, ${TILES_Q_MAX_TOLERANCE}].`,
    );
  }

  const { rows, cols } = gridDimensions(grid);
  if (
    cols * crop.tileWPx > TILES_Q_MAX_COMPOSITE_PX ||
    rows * crop.tileHPx > TILES_Q_MAX_COMPOSITE_PX
  ) {
    throw new Error(
      `buildTilesQComposeRequest: Komposit-Pixelmaße überschreiten ${TILES_Q_MAX_COMPOSITE_PX} px ` +
        `(rows=${rows}, cols=${cols}, tile=${crop.tileWPx}x${crop.tileHPx}).`,
    );
  }

  const cropRect = computeTilesCropRectInPhotoPx(crop, viewport, sample);
  if (cropRect.w <= 0 || cropRect.h <= 0) {
    throw new Error(
      'buildTilesQComposeRequest: Crop-Pixelmaße sind 0 — Viewport oder Sample noch nicht vermessen.',
    );
  }

  return {
    params: {
      tile_w_px: crop.tileWPx,
      tile_h_px: crop.tileHPx,
      crop: cropRect,
      grid: grid.map((c) => {
        const bake = cellBakes[`${c.row}/${c.col}`];
        return bake !== undefined
          ? { ...c, filled_cell_id: bake.cellId }
          : { ...c };
      }),
      seam_width_px: seamWidthPx,
      patch_px: patchPx,
      tolerance,
      seed,
    },
    sourceBlob: sample.file,
    sourceFilename: sample.file.name || 'sample.png',
  };
}
