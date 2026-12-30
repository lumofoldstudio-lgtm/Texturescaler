// Toolbar für Schritt 2 (Kacheln) des Kacheln-(KI)-Wizards.
//
// Bedien-Elemente:
//   1. Naht-Breite-Slider (8–64 px).
//   2. Soft-Edge-Checkbox.
//   3. „Komponieren →"-Primary-Button. Startet ``POST /tiles-compose``;
//      bei Erfolg setzt ``setComposeDone`` den Wizard automatisch auf
//      Schritt 3 (Vorschau).
//
// Der Compose-Roundtrip lebt **hier**, nicht im AppShell — analog
// :file:`ComposerToolbar.tsx`. Begründung: Compose ist synchron, kein
// WebSocket, kein Cancel-Token im Endpoint; den Detour durch
// :file:`AppShell.tsx` zu erzwingen wäre reine Indirektion.
//
// Import-Regel: ``ui → api, state, styles, ui, lib``.

import { type ChangeEvent } from 'react';

import { api, resolveServerUrl } from '../../api/client';
import type { components } from '../../api/types';
import { buildTilesComposeRequest } from '../../lib/buildTilesComposeRequest';
import {
  TILES_MAX_COMPOSITE_PX,
  TILES_MAX_SEAM_WIDTH_PX,
  TILES_MAX_TILE_PX,
  TILES_MIN_SEAM_WIDTH_PX,
  TILES_MIN_TILE_PX,
  type CompositionEntry,
} from '../../lib/tilesTypes';
import { computeTilesCropRectInPhotoPx } from '../../lib/tiles_crop_geometry';
import {
  useTilesCellBakes,
  useTilesCrop,
  useTilesComposeStatus,
  useTilesGrid,
  useTilesSample,
  useTilesSeamWidthPx,
  useTilesSoftEdge,
  useTilesStore,
} from '../../state/tilesStore';

import { HelpHint } from '../help/HelpHint';

import styles from './TilesToolbar.module.css';

type TilesComposeResponse = components['schemas']['TilesComposeResponse'];

export interface TilesGridToolbarProps {
  /** Viewport-Größe des ``TilesCropCanvas`` aus :file:`TilesPanel.tsx`.
   * Toolbar braucht das für ``buildTilesComposeRequest`` (Crop-Rect in
   * Foto-Pixeln). */
  viewport: { w: number; h: number };
}

/** Schickt einen ``POST /api/v1/tiles-compose``-Multipart-Request. */
async function postTilesCompose(formData: FormData): Promise<TilesComposeResponse> {
  const client = await api();
  const { data, error, response } = await client.POST('/api/v1/tiles-compose', {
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
      `POST /tiles-compose fehlgeschlagen (HTTP ${response.status})${suffix}`,
    );
  }
  return data;
}

/** Holt das Komposit-PNG als Blob + ObjectURL für die ``<img src>``-
 * Anzeige in :file:`CompositionPreview.tsx`. */
async function downloadCompositionPreview(masterUrl: string): Promise<string> {
  const absUrl = await resolveServerUrl(masterUrl);
  const resp = await fetch(absUrl);
  if (!resp.ok) {
    throw new Error(`GET ${masterUrl} fehlgeschlagen (HTTP ${resp.status})`);
  }
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export function TilesGridToolbar({ viewport }: TilesGridToolbarProps) {
  const sample = useTilesSample();
  const crop = useTilesCrop();
  const grid = useTilesGrid();
  const seamWidthPx = useTilesSeamWidthPx();
  const softEdge = useTilesSoftEdge();
  const cellBakes = useTilesCellBakes();
  const composeStatus = useTilesComposeStatus();
  const setSeamWidthPx = useTilesStore((s) => s.setSeamWidthPx);
  const setSoftEdge = useTilesStore((s) => s.setSoftEdge);
  const setComposeRunning = useTilesStore((s) => s.setComposeRunning);
  const setComposeDone = useTilesStore((s) => s.setComposeDone);
  const setComposeError = useTilesStore((s) => s.setComposeError);

  // Ableitungen für den Komponieren-Button-Disabled-State.
  const cropRectPhoto =
    sample !== null && viewport.w > 0 && viewport.h > 0
      ? computeTilesCropRectInPhotoPx(crop, viewport, sample)
      : { x: 0, y: 0, w: 0, h: 0 };

  let rows = 0;
  let cols = 0;
  for (const cell of grid) {
    if (cell.row + 1 > rows) rows = cell.row + 1;
    if (cell.col + 1 > cols) cols = cell.col + 1;
  }
  const compositeW = cols * crop.tileWPx;
  const compositeH = rows * crop.tileHPx;
  const limitExceeded =
    compositeW > TILES_MAX_COMPOSITE_PX || compositeH > TILES_MAX_COMPOSITE_PX;

  const composeBlocked =
    sample === null ||
    cropRectPhoto.w < TILES_MIN_TILE_PX ||
    cropRectPhoto.h < TILES_MIN_TILE_PX ||
    composeStatus.kind === 'running' ||
    grid.length === 0 ||
    limitExceeded ||
    crop.tileWPx < TILES_MIN_TILE_PX ||
    crop.tileWPx > TILES_MAX_TILE_PX ||
    crop.tileHPx < TILES_MIN_TILE_PX ||
    crop.tileHPx > TILES_MAX_TILE_PX;

  const handleSeamSlider = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setSeamWidthPx(
      Math.max(
        TILES_MIN_SEAM_WIDTH_PX,
        Math.min(TILES_MAX_SEAM_WIDTH_PX, Math.round(raw)),
      ),
    );
  };

  const handleSoftEdgeToggle = (event: ChangeEvent<HTMLInputElement>) => {
    setSoftEdge(event.target.checked);
  };

  const handleCompose = async () => {
    if (sample === null) return;
    // Jeder Lauf hat sein eigenes Status-Objekt; ``setSample``/``reset``
    // ersetzen es. So erkennt der Lauf, dass er überholt ist.
    let run: unknown = null;
    const isCurrent = () => useTilesStore.getState().composeStatus === run;
    try {
      const request = buildTilesComposeRequest({
        sample,
        crop,
        grid,
        viewport,
        seamWidthPx,
        softEdge,
        cellBakes,
      });
      const formData = new FormData();
      formData.append('source', request.sourceBlob, request.sourceFilename);
      formData.append('params', JSON.stringify(request.params));

      setComposeRunning();
      run = useTilesStore.getState().composeStatus;
      const response = await postTilesCompose(formData);
      const previewObjectUrl = await downloadCompositionPreview(response.master_url);
      const composition: CompositionEntry = {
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
        })),
        seamWidthPx: response.seam_width_px,
        softEdge: response.soft_edge,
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
        err instanceof Error ? err.message : 'Tiles-Compose-Roundtrip fehlgeschlagen',
      );
    }
  };

  return (
    <div className={styles.toolbar} role="toolbar" aria-label="Kacheln-Toolbar (Grid)">
      <div className={styles.group}>
        <label className={styles.field}>
          <span className={styles.fieldLabel}>
            Naht-Breite ({seamWidthPx} px)
            <HelpHint title="Naht-Breite (px)" compact>
              Wie breit ist der Streifen, in dem die KI die Übergänge
              zwischen benachbarten Kacheln neu malt. Schmal (8–16&nbsp;px):
              die Naht ist kaum sichtbar, aber Muster-Sprünge bleiben
              eher erhalten. Breit (32–64&nbsp;px): weicher Übergang,
              aber Strukturen können verwaschen werden.
            </HelpHint>
          </span>
          <input
            type="range"
            min={TILES_MIN_SEAM_WIDTH_PX}
            max={TILES_MAX_SEAM_WIDTH_PX}
            step={1}
            value={seamWidthPx}
            onChange={handleSeamSlider}
            className={styles.seamSlider}
            aria-label="Naht-Breite in Pixeln"
          />
        </label>
      </div>
      <div className={styles.group}>
        <span className={styles.actionRow}>
          <label className={styles.checkboxLabel}>
            <input
              type="checkbox"
              checked={softEdge}
              onChange={handleSoftEdgeToggle}
              aria-label="Soft-Edge-Blend an Nähten"
            />
            Soft-Edge
          </label>
          <HelpHint title="Soft-Edge" compact>
            Lässt die Pipeline die Nähte zusätzlich weich überblenden,
            statt sie hart aneinanderzusetzen. Hilft bei stark
            unregelmäßigen Mustern wie Beton oder Putz, kann bei
            scharfen Strukturen wie Holzmaserung leichte Unschärfe
            erzeugen.
          </HelpHint>
        </span>
      </div>
      <div className={styles.group}>
        <span className={styles.actionRow}>
          <button
            type="button"
            className={styles.composeButton}
            disabled={composeBlocked}
            onClick={() => {
              void handleCompose();
            }}
          >
            {composeStatus.kind === 'running' ? 'KACHEL VERBINDEN …' : 'KACHEL VERBINDEN →'}
          </button>
          <HelpHint title="Kachel verbinden" placement="top">
            Schickt das gesamte Kachel-Raster ans Backend und lässt
            das KI-Modell LaMa die Nähte zwischen den Kacheln füllen.
            Das fertige Komposit erscheint in Schritt 3 als Vorschau
            und kann von dort heruntergeladen werden.
          </HelpHint>
        </span>
        {composeStatus.kind === 'error' && (
          <span className={styles.errorText} role="alert">
            {composeStatus.message}
          </span>
        )}
        {limitExceeded && (
          <span className={styles.warnText} role="alert">
            Komposit {compositeW}×{compositeH} px überschreitet {TILES_MAX_COMPOSITE_PX}-px-Limit.
          </span>
        )}
      </div>
    </div>
  );
}
