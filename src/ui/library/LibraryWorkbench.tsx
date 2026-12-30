// Resizable-Workbench: Grid (links) und DetailPane (rechts), dazwischen ein ziehbarer Splitter.
// Vorher war die Detail-Spalte hart auf 480 px fixiert (``grid-template-columns: 1fr 480px``); der
// Vorschaubereich war dadurch zu klein, um eine Textur sinnvoll zu beurteilen.
//
// Verhalten:
//   * Ziehen des Splitters passt die Detail-Breite an (Standard-Muster wie
//     VS Code / Lightroom). Persistiert in ``localStorage``.
//   * Mindestbreiten verhindern, dass eine Spalte „verloren" geht: das Grid
//     bleibt mindestens eine Thumbnail-Spalte breit, die Vorschau bleibt
//     mindestens nutzbar groß.
//   * Collapse-Chevron (oder Doppelklick auf den Splitter) blendet das Grid
//     ganz aus → Vorschau maximal. Erneuter Klick stellt die letzte Breite
//     wieder her.
//
// Nur gemountet, wenn ein Ordner offen ist (LibraryPanel-Bedingung); damit ist
// ``bodyRef`` beim ersten Clamp-Effekt zuverlässig gesetzt.

import { useCallback, useEffect, useRef, useState } from 'react';

import { useLibraryEntriesStatus } from '../../state/libraryStore';

import { DetailPane } from './DetailPane';
import styles from './LibraryPanel.module.css';
import { ThumbnailGrid } from './ThumbnailGrid';

/** Mindestbreite der Detail-/Vorschau-Spalte (px). */
const MIN_DETAIL = 360;
/** Mindestbreite des Grids: eine 200-px-Thumbnail-Zelle + Padding (px). */
const MIN_GRID = 216;
/** Breite des Splitter-Griffs (px). */
const DIVIDER_W = 10;
/** Default-Detailbreite, falls nichts gespeichert ist (px) — wie bisher. */
const DEFAULT_DETAIL = 480;

const STORAGE_KEY = 'library.detailWidth';

function readStoredWidth(): number {
  try {
    const raw = window.localStorage.getItem(STORAGE_KEY);
    if (raw !== null) {
      const n = Number.parseInt(raw, 10);
      if (Number.isFinite(n) && n >= MIN_DETAIL) return n;
    }
  } catch {
    /* localStorage nicht verfügbar — Default nehmen. */
  }
  return DEFAULT_DETAIL;
}

export function LibraryWorkbench() {
  const status = useLibraryEntriesStatus();

  const [detailWidth, setDetailWidth] = useState<number>(readStoredWidth);
  const [collapsed, setCollapsed] = useState(false);

  const bodyRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);

  // Detailbreite persistieren.
  useEffect(() => {
    try {
      window.localStorage.setItem(STORAGE_KEY, String(Math.round(detailWidth)));
    } catch {
      /* ignorieren */
    }
  }, [detailWidth]);

  // Gegen Fensterbreite clampen: ein zu breit gespeicherter Wert (oder ein
  // schmaleres Fenster als beim letzten Mal) darf das Grid nicht unter seine
  // Mindestbreite drücken. Läuft beim Mount und bei jedem Window-Resize.
  useEffect(() => {
    const clamp = (): void => {
      const el = bodyRef.current;
      if (el === null) return;
      const total = el.getBoundingClientRect().width;
      if (total <= 0) return; // jsdom / noch nicht gelayoutet
      const max = Math.max(MIN_DETAIL, total - MIN_GRID - DIVIDER_W);
      setDetailWidth((w) => Math.min(Math.max(w, MIN_DETAIL), max));
    };
    clamp();
    window.addEventListener('resize', clamp);
    return () => {
      window.removeEventListener('resize', clamp);
    };
  }, []);

  const handlePointerMove = useCallback((e: PointerEvent): void => {
    if (!draggingRef.current) return;
    const el = bodyRef.current;
    if (el === null) return;
    const rect = el.getBoundingClientRect();
    const raw = rect.right - e.clientX - DIVIDER_W / 2;
    const max = Math.max(MIN_DETAIL, rect.width - MIN_GRID - DIVIDER_W);
    setDetailWidth(Math.min(Math.max(raw, MIN_DETAIL), max));
  }, []);

  const stopDrag = useCallback((): void => {
    if (!draggingRef.current) return;
    draggingRef.current = false;
    document.body.style.cursor = '';
    document.body.style.userSelect = '';
    window.removeEventListener('pointermove', handlePointerMove);
    window.removeEventListener('pointerup', stopDrag);
  }, [handlePointerMove]);

  const startDrag = useCallback(
    (e: React.PointerEvent): void => {
      if (collapsed) return; // Im eingeklappten Zustand nichts zu ziehen.
      e.preventDefault();
      draggingRef.current = true;
      // Cursor/Selection global setzen, damit das Ziehen über dem <img>
      // der Vorschau nicht abreisst oder Text markiert.
      document.body.style.cursor = 'col-resize';
      document.body.style.userSelect = 'none';
      window.addEventListener('pointermove', handlePointerMove);
      window.addEventListener('pointerup', stopDrag);
    },
    [collapsed, handlePointerMove, stopDrag],
  );

  // Aufräumen, falls die Komponente mitten im Ziehen unmountet.
  useEffect(() => stopDrag, [stopDrag]);

  const gridTemplateColumns = collapsed
    ? `0px ${DIVIDER_W}px minmax(0, 1fr)`
    : `minmax(${MIN_GRID}px, 1fr) ${DIVIDER_W}px ${Math.round(detailWidth)}px`;

  return (
    <div
      className={styles.libraryBody}
      ref={bodyRef}
      style={{ gridTemplateColumns }}
    >
      <div className={styles.libraryGridColumn}>
        {status.kind === 'loading' && (
          <div className={styles.libraryStatus}>Lade Ordner…</div>
        )}
        {status.kind === 'error' && (
          <div className={styles.libraryStatusError}>{status.message}</div>
        )}
        <ThumbnailGrid />
      </div>

      <div
        className={styles.libraryDivider}
        onPointerDown={startDrag}
        onDoubleClick={() => setCollapsed((c) => !c)}
        role="separator"
        aria-orientation="vertical"
        aria-label="Trennlinie zwischen Bibliothek und Vorschau"
        title="Ziehen zum Anpassen · Doppelklick zum Ein-/Ausklappen"
      >
        <button
          type="button"
          className={styles.libraryDividerCollapse}
          // Eigener Pointer-Handler stoppt die Propagation, sonst startet der
          // Splitter beim Button-Klick einen Drag.
          onPointerDown={(e) => e.stopPropagation()}
          onClick={() => setCollapsed((c) => !c)}
          title={collapsed ? 'Bibliothek einblenden' : 'Bibliothek ausblenden (Vorschau maximieren)'}
          aria-label={collapsed ? 'Bibliothek einblenden' : 'Bibliothek ausblenden'}
          aria-expanded={!collapsed}
        >
          {collapsed ? '›' : '‹'}
        </button>
      </div>

      <div className={styles.libraryDetailColumn}>
        <DetailPane />
      </div>
    </div>
  );
}
