// Builder für den ``POST /api/v1/tiles-compose``-Multipart-Body.
//
// Pure-Function-Pattern analog ``buildComposeRequest.ts``: nimmt einen Snapshot des Kacheln-State
// + Viewport, liefert deklarative ``{ sourceBlob, sourceFilename, params }``-Struktur. Der
// Aufrufer (UI) baut daraus ein ``FormData``-Objekt.
//
// Import-Regel: ``lib → lib``. ``api/types`` wird hier nicht als Quell-Typ genutzt — der Request
// geht als JSON-String im ``params``-Form-Feld und wird nicht vom openapi-fetch-Client
// geserialisiert (gleiche Begründung wie in ``buildComposeRequest.ts``).

import {
  TILES_DEFAULT_SEAM_WIDTH_PX,
  TILES_MAX_COMPOSITE_PX,
  TILES_MAX_SEAM_WIDTH_PX,
  TILES_MAX_TILE_PX,
  TILES_MIN_SEAM_WIDTH_PX,
  TILES_MIN_TILE_PX,
  type CellBake,
  type CellTransform,
  type GridLayout,
  type TilesCropSlice,
  type TilesSampleSlice,
} from './tilesTypes';
import {
  computeTilesCropRectInPhotoPx,
  type ViewportSize,
} from './tiles_crop_geometry';

/** Eine Grid-Zelle im ``params``-Body. Erweitert :type:`CellTransform` um das optionale
 * ``filled_cell_id`` — die ID eines vorab gebackenen Per-Zellen-Rasters aus ``POST
 * /tiles-cell-fill``. Ist sie gesetzt, platziert ``compose_grid`` das Raster statt die Voids neu
 * zu füllen. Wird erst hier im Builder aus dem ``cellBakes``-Cache injiziert, damit
 * :type:`CellTransform` im Store rein geometrisch bleibt. */
export type TilesComposeParamsCell = CellTransform & {
  filled_cell_id?: string;
};

/** JSON-Shape des ``params``-Form-Felds — spiegelt
 * :class:`backend.api.schemas.tiles.TilesComposeRequest`. */
export interface TilesComposeParamsBody {
  tile_w_px: number;
  tile_h_px: number;
  crop: { x: number; y: number; w: number; h: number };
  grid: TilesComposeParamsCell[];
  seam_width_px: number;
  soft_edge: boolean;
  seed: number;
}

/** Deklarativer Multipart-Body. Aufrufer baut daraus ein ``FormData``:
 *
 *   formData.append('source', request.sourceBlob, request.sourceFilename);
 *   formData.append('params', JSON.stringify(request.params));
 */
export interface TilesComposeMultipartRequest {
  params: TilesComposeParamsBody;
  sourceBlob: Blob;
  sourceFilename: string;
}

export interface BuildTilesComposeRequestInput {
  sample: TilesSampleSlice;
  crop: TilesCropSlice;
  grid: GridLayout;
  viewport: ViewportSize;
  seamWidthPx?: number;
  softEdge?: boolean;
  seed?: number;
  /** Per-Zellen-Backe-Cache (key ``"row/col"``). Für jede Zelle, deren Key hier liegt, trägt der
   * Builder ``filled_cell_id`` ein, sodass ``compose_grid`` das gebackene Raster platziert statt
   * neu zu füllen. Ungebackene Nicht-Identitäts-Zellen behalten ihre schwarzen Voids (Backen ist
   * optional). */
  cellBakes?: Record<string, CellBake>;
}

/** Leitet ``M`` (Anzahl Reihen) und ``N`` (Anzahl Spalten) aus dem Grid ab — beides ist
 * ``max(index) + 1``. Für den Limit-Check rechnen wir mit ``M*N``, damit die Verfehlung der
 * 4096-px-Achse aufgefangen wird. */
function gridDimensions(grid: GridLayout): { rows: number; cols: number } {
  if (grid.length === 0) return { rows: 0, cols: 0 };
  let maxRow = 0;
  let maxCol = 0;
  for (const cell of grid) {
    if (cell.row > maxRow) maxRow = cell.row;
    if (cell.col > maxCol) maxCol = cell.col;
  }
  return { rows: maxRow + 1, cols: maxCol + 1 };
}

/** Baut den ``POST /tiles-compose``-Body aus dem Tiles-Snapshot.
 *
 * Pre-Validation (alles im Frontend, damit die UI vorm Roundtrip
 * blockieren kann statt mit RFC-7807-400 zurückzukommen):
 *
 * * Crop-Rect-Geometrie muss positive Pixelmaße haben.
 * * Tile-Pixelmaße in ``[TILES_MIN_TILE_PX, TILES_MAX_TILE_PX]``.
 * * Grid darf nicht leer sein.
 * * ``cols * tile_w_px <= 4096`` und ``rows * tile_h_px <= 4096``.
 * * ``seam_width_px`` in ``[TILES_MIN_SEAM_WIDTH_PX, TILES_MAX_SEAM_WIDTH_PX]``.
 *
 * Bei Verletzung wirft :class:`Error` mit klarer Begründung. */
export function buildTilesComposeRequest(
  input: BuildTilesComposeRequestInput,
): TilesComposeMultipartRequest {
  const { sample, crop, grid, viewport } = input;
  const seamWidthPx = input.seamWidthPx ?? TILES_DEFAULT_SEAM_WIDTH_PX;
  const softEdge = input.softEdge ?? false;
  const seed = input.seed ?? 0;
  const cellBakes = input.cellBakes ?? {};

  if (
    crop.tileWPx < TILES_MIN_TILE_PX ||
    crop.tileWPx > TILES_MAX_TILE_PX ||
    crop.tileHPx < TILES_MIN_TILE_PX ||
    crop.tileHPx > TILES_MAX_TILE_PX
  ) {
    throw new Error(
      `buildTilesComposeRequest: tile_w_px/tile_h_px außerhalb [${TILES_MIN_TILE_PX}, ${TILES_MAX_TILE_PX}].`,
    );
  }
  if (grid.length === 0) {
    throw new Error('buildTilesComposeRequest: Grid darf nicht leer sein.');
  }
  if (
    seamWidthPx < TILES_MIN_SEAM_WIDTH_PX ||
    seamWidthPx > TILES_MAX_SEAM_WIDTH_PX
  ) {
    throw new Error(
      `buildTilesComposeRequest: seam_width_px außerhalb [${TILES_MIN_SEAM_WIDTH_PX}, ${TILES_MAX_SEAM_WIDTH_PX}].`,
    );
  }

  const { rows, cols } = gridDimensions(grid);
  if (
    cols * crop.tileWPx > TILES_MAX_COMPOSITE_PX ||
    rows * crop.tileHPx > TILES_MAX_COMPOSITE_PX
  ) {
    throw new Error(
      `buildTilesComposeRequest: Komposit-Pixelmaße überschreiten ${TILES_MAX_COMPOSITE_PX} px ` +
        `(rows=${rows}, cols=${cols}, tile=${crop.tileWPx}x${crop.tileHPx}).`,
    );
  }

  const cropRect = computeTilesCropRectInPhotoPx(crop, viewport, sample);
  if (cropRect.w <= 0 || cropRect.h <= 0) {
    throw new Error(
      'buildTilesComposeRequest: Crop-Pixelmaße sind 0 — Viewport oder Sample noch nicht vermessen.',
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
      soft_edge: softEdge,
      seed,
    },
    sourceBlob: sample.file,
    sourceFilename: sample.file.name || 'sample.png',
  };
}
