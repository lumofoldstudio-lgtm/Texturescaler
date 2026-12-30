// Komposit-Vorschau + Download + Reroll für den Nahtlos-Q-Modus.
//
// Spiegel von CompositionPreview.tsx. Zeigt zusätzliche Quilting-Metadaten an (``patchPx``,
// ``tolerance``, ``seed``). Vollflächige Schritt-3-Ansicht mit eigenem **Reroll**-Button: er ruft
// denselben geteilten ``runCompose``-Worker wie die Grid-Toolbar (``useTilesQCompose``) — kein
// duplizierter Multipart-/Blob-Pfad. So rerollt der User direkt aus der Vorschau, ohne in Schritt
// 2 zu springen.
//
// Import-Regel: ``ui → api, state, ui, lib``.

import { useEffect, useState } from 'react';

import { resolveServerUrl } from '../../api/client';
import { nextSeed } from '../../lib/seed';
import {
  useTilesQComposeStatus,
  useTilesQCurrentComposition,
} from '../../state/tilesQStore';
import { useTilesQCompose } from '../../state/useTilesQCompose';

import styles from './CompositionPreviewQ.module.css';

// Zoom-Modell 1:1 zur KI-CompositionPreview: einfacher Skalar 0.1..8.0.
// „Fit" passt das **ganze** Komposit in die Bild-Box ein (CSS-``contain``:
// Breite UND Höhe, zentriert) — unabhängig von Quer-/Hochformat. +/− und
// Slider schalten in den festen Breiten-Zoom (``width: zoom*100 %``); > 1
// scrollt die Bild-Box (CSS overflow:auto).
const ZOOM_MIN = 0.1;
const ZOOM_MAX = 8.0;
const ZOOM_STEP = 1.5;

function clampZoom(z: number): number {
  if (!Number.isFinite(z)) return 1;
  return Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, z));
}

export interface CompositionPreviewQProps {
  /** Viewport des ``TilesQCropCanvas`` aus Schritt 1 — geht an den
   * geteilten ``useTilesQCompose``-Hook (Crop-Rect für den Reroll). */
  viewport: { w: number; h: number };
}

export function CompositionPreviewQ({ viewport }: CompositionPreviewQProps) {
  const composition = useTilesQCurrentComposition();
  const composeStatus = useTilesQComposeStatus();
  const { runCompose, composeBlocked } = useTilesQCompose(viewport);
  const [downloadHref, setDownloadHref] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number>(1);
  // ``fit`` = ganzes Bild einpassen (CSS-contain). Default beim Laden.
  const [fit, setFit] = useState<boolean>(true);

  const handleReroll = () => {
    void runCompose(nextSeed());
  };

  useEffect(() => {
    if (composition === null) {
      setDownloadHref(null);
      return;
    }
    let cancelled = false;
    setDownloadHref(null);
    void resolveServerUrl(composition.url).then((absUrl) => {
      if (!cancelled) setDownloadHref(absUrl);
    });
    return () => {
      cancelled = true;
    };
  }, [composition]);

  // Bei jedem neuen Komposit (auch Reroll) auf „Fit" zurücksetzen — sonst
  // sitzt der User bei zoom=4 vom vorherigen Komposit (1:1 zur KI-Seite).
  useEffect(() => {
    setZoom(1);
    setFit(true);
  }, [composition?.masterId]);

  if (composition === null) {
    if (composeStatus.kind === 'running') {
      return (
        <div className={styles.preview} aria-busy="true">
          <p className={styles.empty}>Komponiere Nahtlos-Q-Komposit…</p>
        </div>
      );
    }
    return (
      <div className={styles.preview}>
        <p className={styles.empty}>
          Noch kein Komposit erstellt. „Komponieren" oben startet den
          Backend-Roundtrip mit Image-Quilting-Naht (kein LaMa-Modell,
          vollständig offline).
        </p>
      </div>
    );
  }

  const handleZoomIn = () => {
    setFit(false);
    setZoom((z) => clampZoom(z * ZOOM_STEP));
  };
  const handleZoomOut = () => {
    setFit(false);
    setZoom((z) => clampZoom(z / ZOOM_STEP));
  };
  const handleFit = () => {
    setFit(true);
    setZoom(1);
  };
  const handleSlider = (event: React.ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setFit(false);
    setZoom(clampZoom(raw / 100));
  };

  return (
    <div className={styles.preview}>
      <div className={styles.actions}>
        <div className={styles.zoomGroup} role="group" aria-label="Zoom-Steuerung">
          <span className={styles.zoomLabel}>Zoom</span>
          <button
            type="button"
            className={styles.zoomBtn}
            onClick={handleZoomOut}
            disabled={zoom <= ZOOM_MIN}
            aria-label="Zoom verringern"
            title="Zoom verringern"
          >
            −
          </button>
          <input
            type="range"
            min={Math.round(ZOOM_MIN * 100)}
            max={Math.round(ZOOM_MAX * 100)}
            step={1}
            value={Math.round(zoom * 100)}
            onChange={handleSlider}
            className={styles.zoomSlider}
            aria-label="Zoom-Slider"
          />
          <button
            type="button"
            className={styles.zoomBtn}
            onClick={handleZoomIn}
            disabled={zoom >= ZOOM_MAX}
            aria-label="Zoom erhöhen"
            title="Zoom erhöhen"
          >
            +
          </button>
          <button
            type="button"
            className={styles.zoomBtn}
            onClick={handleFit}
            title="Ganzes Bild einpassen (Quer- oder Hochformat)"
          >
            Fit
          </button>
          <span className={styles.zoomReadout} aria-live="polite">
            {fit ? 'Fit' : `${Math.round(zoom * 100)} %`}
          </span>
        </div>
        <button
          type="button"
          className={styles.rerollBtn}
          onClick={handleReroll}
          disabled={composeBlocked}
          title="Neuen Seed würfeln und sofort neu komponieren"
        >
          {composeStatus.kind === 'running' ? '🎲 Reroll …' : '🎲 Reroll'}
        </button>
        {downloadHref !== null && (
          <a
            href={downloadHref}
            download={`tiles-q-${composition.masterId.slice(0, 8)}.png`}
            className={styles.downloadLink}
            title="Komposit-PNG speichern"
          >
            Komposit-PNG herunterladen
          </a>
        )}
      </div>
      <div className={styles.imgWrap}>
        <img
          src={composition.previewObjectUrl}
          alt={`Komposit ${composition.compositeWPx}×${composition.compositeHPx} px`}
          className={fit ? `${styles.img} ${styles.imgFit}` : styles.img}
          style={fit ? undefined : { width: `${zoom * 100}%` }}
        />
        <span className={styles.badge}>
          {composition.compositeWPx}×{composition.compositeHPx} px
        </span>
      </div>
      <div className={styles.meta}>
        <div>Quelle: {composition.sourceFilename}</div>
        <div>
          Kachel: {composition.tileWPx}×{composition.tileHPx} px · Naht:{' '}
          {composition.seamWidthPx} px
        </div>
        <div>
          Patch: {composition.patchPx} px · Tolerance:{' '}
          {composition.tolerance.toFixed(2)} · Seed: {composition.seed}
        </div>
        <div>Grid: {composition.grid.length} Zellen</div>
        <div className={styles.timestamp}>{composition.createdAt}</div>
      </div>
    </div>
  );
}
