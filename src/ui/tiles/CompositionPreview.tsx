// Komposit-Vorschau + Download-Link + Zoom-Controls für den
// Kacheln-(KI)-Modus.
//
// Zoom-Modell: einfacher Skalar (``zoom``-State im Modul, 0.1 .. 8.0).
//   - „Fit"  passt das GANZE Komposit in die Bild-Box ein (CSS-``contain``:
//     Breite UND Höhe, zentriert) — unabhängig von Quer-/Hochformat.
//   - „+/−" multiplizieren mit 1.5 (kein logarithmisches Mapping nötig) und
//     schalten in den festen Breiten-Zoom (``width: zoom*100 %``).
//   - Bei Werten > 1 scrollt die Bild-Box (CSS ``overflow: auto``).
//
// Import-Regel: ``ui → api, state, ui, lib``.

import { useEffect, useState } from 'react';

import { resolveServerUrl } from '../../api/client';
import {
  useTilesComposeStatus,
  useTilesCurrentComposition,
} from '../../state/tilesStore';

import styles from './CompositionPreview.module.css';

const ZOOM_MIN = 0.1;
const ZOOM_MAX = 8.0;
const ZOOM_STEP = 1.5;

function clampZoom(z: number): number {
  if (!Number.isFinite(z)) return 1;
  return Math.max(ZOOM_MIN, Math.min(ZOOM_MAX, z));
}

export function CompositionPreview() {
  const composition = useTilesCurrentComposition();
  const composeStatus = useTilesComposeStatus();
  const [downloadHref, setDownloadHref] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number>(1);
  // ``fit`` = ganzes Bild einpassen (CSS-contain). Default beim Laden.
  const [fit, setFit] = useState<boolean>(true);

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

  // Bei jedem neuen Komposit auf „Fit" zurücksetzen — sonst sitzt der
  // User bei zoom=4 vom vorherigen Komposit und wundert sich, warum das
  // neue Bild abgeschnitten wirkt.
  useEffect(() => {
    setZoom(1);
    setFit(true);
  }, [composition?.masterId]);

  if (composition === null) {
    if (composeStatus.kind === 'running') {
      return (
        <div className={styles.preview} aria-busy="true">
          <p className={styles.empty}>Komponiere Kacheln-Komposit…</p>
        </div>
      );
    }
    return (
      <div className={styles.preview}>
        <p className={styles.empty}>
          Noch kein Komposit erstellt. „Komponieren" oben startet den
          Backend-Roundtrip mit LaMa-Naht-Inpainting.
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
      <div className={styles.headerRow}>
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
        {downloadHref !== null && (
          <a
            href={downloadHref}
            download={`tiles-${composition.masterId.slice(0, 8)}.png`}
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
          {composition.softEdge ? ' · Soft-Edge' : ''}
        </div>
        <div>
          Grid: {composition.grid.length} Zellen
        </div>
        <div className={styles.timestamp}>{composition.createdAt}</div>
      </div>
    </div>
  );
}
