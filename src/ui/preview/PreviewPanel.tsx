// Container-Komponente für die Vorschau.
//
// Ersetzt den inline-``<img>``-Block aus ``AppShell.tsx`` (Ende). Layout:
//
//   Toolbar:  [Einzel] [Vergleich]   [25%] [50%] [100%] [Fit]
//   Canvas:   PreviewCanvas (single) / Side-by-Side
//   Status:   Job-ID | Maße | Dateigröße | Download-Link
//
// Der „Tiling"-Tab ist hier entfernt — das Generieren-Ergebnis ist bereits die fertige
// Zielfläche, eine Kachel-Vorschau davon ergibt keinen Sinn (Tiling prüfte Nahtlosigkeit kleiner
// Master-Kacheln).

import { useEffect, useState } from 'react';

import { fetchByteSize, fetchPngSize } from '../../lib/original_info';
import type { ZoomMode, Size } from '../../lib/preview_transform';
import { usePreviewStore, type ViewMode } from '../../state/previewStore';

import { PreviewCanvas } from './PreviewCanvas';
import { PreviewCompare } from './PreviewCompare';
import styles from './PreviewPanel.module.css';

export interface PreviewPanelProps {
  previewSrc: string;
  downloadSrc: string;
  sourceObjectUrl: string | null;
  jobId: string;
  /** True, solange ein Reroll-Sub-Job läuft. Das Panel bleibt am alten ``previewSrc`` (mountet
   *  **nicht** neu), legt aber ein dezentes Dim-Overlay über den Canvas, damit der User sieht:
   *  ein neues Ergebnis ist unterwegs. */
  rerollActive?: boolean;
}

interface ViewTab {
  mode: ViewMode;
  label: string;
  title: string;
}

interface ZoomButton {
  mode: ZoomMode;
  label: string;
  title: string;
}

const VIEW_TABS: ViewTab[] = [
  { mode: 'single', label: 'Einzel', title: 'Nur das Ergebnis-Bild' },
  {
    mode: 'side_by_side',
    label: 'Vergleich',
    title: 'Quelle und Ergebnis nebeneinander, Zoom/Pan synchron',
  },
];

const ZOOM_BUTTONS: ZoomButton[] = [
  { mode: '25', label: '25 %', title: 'Zoom auf 25 %' },
  { mode: '50', label: '50 %', title: 'Zoom auf 50 %' },
  { mode: '100', label: '100 %', title: 'Zoom auf 100 % (Original)' },
  { mode: 'fit', label: 'Fit', title: 'In Container einpassen' },
];

function formatJobId(jobId: string): string {
  return jobId.slice(0, 8);
}

function formatNatural(natural: Size | null): string {
  if (natural === null) return '— × — px';
  return `${natural.w} × ${natural.h} px`;
}

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(1)} MB`;
}

export function PreviewPanel(props: PreviewPanelProps) {
  const { previewSrc, downloadSrc, sourceObjectUrl, jobId, rerollActive = false } = props;

  const view_mode = usePreviewStore((s) => s.view_mode);
  const zoom_mode = usePreviewStore((s) => s.zoom_mode);
  const setViewMode = usePreviewStore((s) => s.setViewMode);
  const setZoomMode = usePreviewStore((s) => s.setZoomMode);
  const reset = usePreviewStore((s) => s.reset);

  const [imageNatural, setImageNatural] = useState<Size | null>(null);
  // Statuszeile: Werte des Originals, nicht der verkleinerten Vorschau.
  const [originalSize, setOriginalSize] = useState<Size | null>(null);
  const [originalBytes, setOriginalBytes] = useState<number | null>(null);

  // Reset-Verhalten: neuer Job (neuer previewSrc) startet wieder bei Fit + Pan (0,0); auch die
  // alten Bild-Maße müssen verschwinden, sonst rechnet die Fit-Skala mit dem vorigen Bild.
  useEffect(() => {
    reset();
    setImageNatural(null);
  }, [previewSrc, reset]);

  // AbortController für den Fall, dass während der Abfrage ein neuer Job
  // kommt. Bei Fehlern bleibt die Anzeige bei „—".
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const show =
      <T,>(set: (value: T) => void) =>
      (value: T): void => {
        if (!signal.aborted) set(value);
      };
    setOriginalSize(null);
    setOriginalBytes(null);
    fetchPngSize(downloadSrc, signal).then(show(setOriginalSize), () => {});
    fetchByteSize(downloadSrc, signal).then(show(setOriginalBytes), () => {});
    return () => {
      controller.abort();
    };
  }, [downloadSrc]);

  const sourceUnavailableHint =
    view_mode === 'side_by_side' && sourceObjectUrl === null;

  return (
    <div className={styles.panel}>
      <div className={styles.toolbar}>
        <div className={styles.tabs} role="tablist" aria-label="Anzeige-Modus">
          {VIEW_TABS.map((tab) => {
            const active = view_mode === tab.mode;
            return (
              <button
                key={tab.mode}
                type="button"
                role="tab"
                aria-selected={active}
                title={tab.title}
                className={
                  active
                    ? `${styles.tabButton} ${styles.tabButtonActive}`
                    : styles.tabButton
                }
                onClick={() => setViewMode(tab.mode)}
              >
                {tab.label}
              </button>
            );
          })}
        </div>

        <div className={styles.zoomButtons} role="group" aria-label="Zoom-Stufe">
          {ZOOM_BUTTONS.map((btn) => {
            const active = zoom_mode === btn.mode;
            return (
              <button
                key={btn.mode}
                type="button"
                title={btn.title}
                className={
                  active
                    ? `${styles.zoomButton} ${styles.zoomButtonActive}`
                    : styles.zoomButton
                }
                onClick={() => setZoomMode(btn.mode)}
              >
                {btn.label}
              </button>
            );
          })}
        </div>
      </div>

      <div
        className={
          rerollActive ? `${styles.canvasArea} ${styles.canvasAreaDim}` : styles.canvasArea
        }
      >
        {view_mode === 'single' && (
          <>
            <PreviewCanvas
              src={previewSrc}
              downloadSrc={downloadSrc}
              imageNatural={imageNatural}
              onImageLoad={setImageNatural}
            />
            {/* Achsen-Marker A (oben/Breite) / B (links/Hoehe) an den Kanten der
                Ergebnis-Vorschau, 1:1 zur Ziel-Maß-Zuordnung in TargetCmField. Nur Einzel-Modus:
                in side_by_side würde eine canvasArea-Kante die Quelle-Pane falsch beschriften.
                Gross A/B hebt sie von den kleinen Quell-a/b ab. */}
            <span className={styles.edgeLabelTop} aria-hidden="true">
              A
            </span>
            <span className={styles.edgeLabelLeft} aria-hidden="true">
              B
            </span>
          </>
        )}
        {view_mode === 'side_by_side' && (
          <PreviewCompare
            sourceObjectUrl={sourceObjectUrl}
            resultSrc={previewSrc}
            resultDownloadSrc={downloadSrc}
            resultNatural={imageNatural}
            onResultLoad={setImageNatural}
          />
        )}
        {rerollActive && (
          <div className={styles.rerollOverlay} role="status" aria-live="polite">
            Würfeln läuft …
          </div>
        )}
      </div>

      <div className={styles.statusBar}>
        <span className={styles.statusItem} title="Job-Identifier (gekürzt)">
          Job <code>{formatJobId(jobId)}</code>
        </span>
        <span className={styles.statusItem} title="Pixelmaße des Originals">
          {formatNatural(originalSize)}
        </span>
        <span className={styles.statusItem} title="Dateigröße des Originals">
          {originalBytes === null ? '—' : formatBytes(originalBytes)}
        </span>
        {sourceUnavailableHint && (
          <span className={styles.statusHint}>
            Quelle nicht verfügbar — Vergleichs-Ansicht eingeschränkt
          </span>
        )}
        <a
          href={downloadSrc}
          download
          className={styles.downloadLink}
          title="Original-Auflösung als PNG speichern"
        >
          Original-PNG herunterladen
        </a>
      </div>
    </div>
  );
}
