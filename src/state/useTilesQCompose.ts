// Geteilter Compose-Hook für den Kacheln-(Q)-Modus.
//
// Hebt den ``runCompose``-Worker (Multipart-Bau + POST /tiles-q-compose + Blob-Download +
// ``setComposeDone``) aus der früheren TilesQGridToolbar heraus, damit ihn **beide**
// Reroll-Stellen teilen können: der „Komponieren"- + „Reroll"-Button in der Grid-Toolbar (Schritt
// 2) und der zweite „Reroll"-Button in der Vorschau (Schritt 3). Kein duplizierter
// Multipart-/Blob-Pfad.
//
// Liegt in ``src/state/`` statt ``src/lib/``: Boundary ``ui → state`` ist
// erlaubt, ``lib → state`` wäre verboten. ``state → api, lib`` ist
// ebenfalls erlaubt (eslint.config.js), daher dürfen hier api-Client +
// lib-Builder importiert werden.
//
// Neben ``runCompose`` liefert der Hook die aus Store + Viewport
// abgeleiteten Gating-Werte (``composeBlocked``, Patch-Range, Komposit-
// Limit), damit Grid-Toolbar und Vorschau denselben Disabled-State
// verwenden.

import { api, resolveServerUrl } from '../api/client';
import type { components } from '../api/types';
import { buildTilesQComposeRequest } from '../lib/buildTilesQComposeRequest';
import {
  TILES_Q_MAX_COMPOSITE_PX,
  TILES_Q_MAX_PATCH_PX,
  TILES_Q_MAX_TILE_PX,
  TILES_Q_MIN_PATCH_PX,
  TILES_Q_MIN_TILE_PX,
  maxPatchPxForTile,
  type CompositionQEntry,
} from '../lib/tilesQTypes';
import { computeTilesCropRectInPhotoPx } from '../lib/tiles_crop_geometry';

import {
  useTilesQCellBakes,
  useTilesQComposeStatus,
  useTilesQCrop,
  useTilesQGrid,
  useTilesQPatchPx,
  useTilesQSample,
  useTilesQSeamWidthPx,
  useTilesQSeed,
  useTilesQStore,
  useTilesQTolerance,
} from './tilesQStore';

type TilesQComposeResponse = components['schemas']['TilesQComposeResponse'];

export interface UseTilesQComposeResult {
  /** Gemeinsamer Compose-Worker. ``overrideSeed`` ist optional: ohne wird
   * der aktuelle Store-Seed verwendet, mit wird ein frischer Seed gesetzt
   * und auch im Store persistiert. „Komponieren" ruft ``runCompose(null)``,
   * „Reroll" ruft ``runCompose(nextSeed())`` (an beiden Stellen). */
  runCompose: (overrideSeed: number | null) => Promise<void>;
  /** Disabled-State für Komponieren + Reroll (beide Stellen). */
  composeBlocked: boolean;
  /** Compose-Roundtrip läuft gerade. */
  isRunning: boolean;
  /** Dynamische Patch-Slider-Obergrenze. */
  dynamicMaxPatch: number;
  /** Komposit-Pixelmasse reißt das 4096-px-Limit. */
  limitExceeded: boolean;
  /** Komposit-Breite/-Hoehe in Pixeln (für die Limit-Warnung). */
  compositeW: number;
  compositeH: number;
}

async function postTilesQCompose(formData: FormData): Promise<TilesQComposeResponse> {
  const client = await api();
  const { data, error, response } = await client.POST('/api/v1/tiles-q-compose', {
    body: {
      source: '' as unknown as string,
      params: '' as unknown as string,
    },
    bodySerializer: () => formData,
  });
  if (error !== undefined || data === undefined) {
    let detail: string | undefined;
    try {
      const body = (error ?? {}) as { detail?: unknown };
      if (typeof body.detail === 'string') {
        detail = body.detail;
      }
    } catch {
      /* error war kein Objekt — Status bleibt die einzige Info. */
    }
    const suffix = detail !== undefined ? ` — ${detail}` : '';
    throw new Error(
      `POST /tiles-q-compose fehlgeschlagen (HTTP ${response.status})${suffix}`,
    );
  }
  return data;
}

async function downloadCompositionPreview(masterUrl: string): Promise<string> {
  const absUrl = await resolveServerUrl(masterUrl);
  const resp = await fetch(absUrl);
  if (!resp.ok) {
    throw new Error(`GET ${masterUrl} fehlgeschlagen (HTTP ${resp.status})`);
  }
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export function useTilesQCompose(viewport: {
  w: number;
  h: number;
}): UseTilesQComposeResult {
  const sample = useTilesQSample();
  const crop = useTilesQCrop();
  const grid = useTilesQGrid();
  const seamWidthPx = useTilesQSeamWidthPx();
  const patchPx = useTilesQPatchPx();
  const tolerance = useTilesQTolerance();
  const seed = useTilesQSeed();
  const cellBakes = useTilesQCellBakes();
  const composeStatus = useTilesQComposeStatus();
  const setSeed = useTilesQStore((s) => s.setSeed);
  const setComposeRunning = useTilesQStore((s) => s.setComposeRunning);
  const setComposeDone = useTilesQStore((s) => s.setComposeDone);
  const setComposeError = useTilesQStore((s) => s.setComposeError);

  const cropRectPhoto =
    sample !== null && viewport.w > 0 && viewport.h > 0
      ? computeTilesCropRectInPhotoPx(crop, viewport, sample)
      : { x: 0, y: 0, w: 0, h: 0 };

  const dynamicMaxPatch = Math.max(
    TILES_Q_MIN_PATCH_PX,
    Math.min(TILES_Q_MAX_PATCH_PX, maxPatchPxForTile(crop.tileWPx, crop.tileHPx)),
  );

  let rows = 0;
  let cols = 0;
  for (const cell of grid) {
    if (cell.row + 1 > rows) rows = cell.row + 1;
    if (cell.col + 1 > cols) cols = cell.col + 1;
  }
  const compositeW = cols * crop.tileWPx;
  const compositeH = rows * crop.tileHPx;
  const limitExceeded =
    compositeW > TILES_Q_MAX_COMPOSITE_PX || compositeH > TILES_Q_MAX_COMPOSITE_PX;

  const isRunning = composeStatus.kind === 'running';

  const composeBlocked =
    sample === null ||
    cropRectPhoto.w < TILES_Q_MIN_TILE_PX ||
    cropRectPhoto.h < TILES_Q_MIN_TILE_PX ||
    isRunning ||
    grid.length === 0 ||
    limitExceeded ||
    crop.tileWPx < TILES_Q_MIN_TILE_PX ||
    crop.tileWPx > TILES_Q_MAX_TILE_PX ||
    crop.tileHPx < TILES_Q_MIN_TILE_PX ||
    crop.tileHPx > TILES_Q_MAX_TILE_PX ||
    patchPx < TILES_Q_MIN_PATCH_PX ||
    patchPx > dynamicMaxPatch;

  const runCompose = async (overrideSeed: number | null) => {
    if (sample === null) return;
    const effectiveSeed = overrideSeed ?? seed;
    if (overrideSeed !== null) {
      setSeed(overrideSeed);
    }
    // Jeder Lauf hat sein eigenes Status-Objekt; ``setSample``/``reset``
    // ersetzen es. So erkennt der Lauf, dass er überholt ist.
    let run: unknown = null;
    const isCurrent = () => useTilesQStore.getState().composeStatus === run;
    try {
      const request = buildTilesQComposeRequest({
        sample,
        crop,
        grid,
        viewport,
        seamWidthPx,
        patchPx,
        tolerance,
        seed: effectiveSeed,
        cellBakes,
      });
      const formData = new FormData();
      formData.append('source', request.sourceBlob, request.sourceFilename);
      formData.append('params', JSON.stringify(request.params));

      setComposeRunning();
      run = useTilesQStore.getState().composeStatus;
      const response = await postTilesQCompose(formData);
      const previewObjectUrl = await downloadCompositionPreview(response.master_url);
      const composition: CompositionQEntry = {
        masterId: response.master_id,
        url: response.master_url,
        metaUrl: response.master_meta_url,
        tileWPx: response.tile_w_px,
        tileHPx: response.tile_h_px,
        compositeWPx: response.composite_w_px,
        compositeHPx: response.composite_h_px,
        cropRect: response.crop_rect,
        grid: response.grid.map((c) => ({
          row: c.row,
          col: c.col,
          rot90: c.rot90 as 0 | 1 | 2 | 3,
          flip_x: c.flip_x,
          flip_y: c.flip_y,
          zoom: c.zoom,
          fine_angle_deg: c.fine_angle_deg,
        })),
        seamWidthPx: response.seam_width_px,
        patchPx: response.patch_px,
        tolerance: response.tolerance,
        sourceFilename: response.source_filename,
        seed: response.seed,
        createdAt: response.created_at,
        previewObjectUrl,
      };
      if (!isCurrent()) {
        // Quelle gewechselt oder zurückgesetzt: Antwort gehört zum alten Stand.
        URL.revokeObjectURL(previewObjectUrl);
        return;
      }
      setComposeDone(composition);
    } catch (err) {
      if (run !== null && !isCurrent()) return;
      setComposeError(
        err instanceof Error ? err.message : 'Tiles-Q-Compose-Roundtrip fehlgeschlagen',
      );
    }
  };

  return {
    runCompose,
    composeBlocked,
    isRunning,
    dynamicMaxPatch,
    limitExceeded,
    compositeW,
    compositeH,
  };
}
