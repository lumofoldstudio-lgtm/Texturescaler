// Virtualisiertes Thumbnail-Grid.
//
// Window-of-N-Implementation (Eigenbau ohne ``react-window``). Darüber zeichnet ein
// ``IntersectionObserver``-loser Pfad das Fenster via ``onScroll`` + ``computeVisibleWindow``.
//
// Begründung: das rAF-Throttle reicht für die 60 fps und ist deutlich kürzer.
// Mehrere Scroll-Events pro Frame ergeben genau ein State-Update.
//
// **Erweiterung:** Bei ``sortMode === 'duplicates'`` und vorliegenden ``duplicateClusters`` wird
// der Grid-Inhalt nicht aus dem flachen ``sortEntries``-Pfad gebaut, sondern aus
// :func:`flattenClustersToRows`. Jede Zeile ist entweder ein ``ClusterDivider`` oder eine
// 4er-Member-Gruppe — beide ``ROW_HEIGHT`` hoch, sodass ``computeVisibleWindow`` mit konstanter
// Reihen-Höhe weiter funktioniert.

import type { CSSProperties } from 'react';
import { useEffect, useMemo, useRef, useState } from 'react';

import type { GridRow } from '../../lib/library_cluster_geometry';
import type {
  LibraryEntry,
  SearchHit,
  SortDir,
  SortMode,
  ThumbnailSize,
} from '../../lib/libraryTypes';
import { flattenClustersToRows } from '../../lib/library_cluster_geometry';
import {
  VIRTUALIZATION_THRESHOLD,
  computeVisibleWindow,
} from '../../lib/library_grid_geometry';
import { indexedPathToAbsolute } from '../../lib/library_index_paths';
import {
  useLibraryCompareSlotPath,
  useLibraryDuplicateClusters,
  useLibraryDuplicateSingletons,
  useLibraryEntries,
  useLibrarySearchResults,
  useLibrarySelectedPath,
  useLibrarySortDir,
  useLibrarySortMode,
  useLibraryStore,
} from '../../state/libraryStore';

import { ClusterDivider } from './ClusterDivider';
import styles from './LibraryPanel.module.css';
import { ThumbnailCell } from './ThumbnailCell';

// Spaltenzahl ist jetzt nutzergesteuert (1–4). Die Kacheln füllen die verfügbare Breite, d. h.
// weniger Spalten = größere Texturen. Reihen- höhe und Thumbnail-Auflösung leiten sich aus der
// gemessenen Containerbreite ab; ``computeVisibleWindow`` bekommt die dynamische ``rowHeight``
// gefüttert.
const GRID_GAP = 8; // px zwischen Kacheln (horizontal + vertikal).
const GRID_PAD = 8; // px Innenabstand des Row-Stacks (vgl. .gridRowsStack).
const DEFAULT_ROW_HEIGHT = 208; // Fallback, solange die Breite ungemessen ist.
const OVERSCAN_ROWS = 2;
const COLUMN_CHOICES = [1, 2, 3, 4] as const;
const DEFAULT_COLUMNS = 4;
const COLUMNS_STORAGE_KEY = 'library.gridColumns';

function readStoredColumns(): number {
  try {
    const raw = window.localStorage.getItem(COLUMNS_STORAGE_KEY);
    if (raw !== null) {
      const n = Number.parseInt(raw, 10);
      if ((COLUMN_CHOICES as readonly number[]).includes(n)) return n;
    }
  } catch {
    /* localStorage nicht verfügbar — Default nehmen. */
  }
  return DEFAULT_COLUMNS;
}

/** Kleinste erlaubte Thumbnail-Größe, die die gerenderte Zellbreite (px)
 * noch scharf ausfüllt. Gebuckettet, damit ein Resize/Splitter-Drag nicht
 * bei jedem Pixel ein Neuladen auslöst. */
function thumbSizeForCell(cellWidth: number): ThumbnailSize {
  if (cellWidth <= 200) return 200;
  if (cellWidth <= 512) return 512;
  return 1024;
}

function sortEntries(
  entries: readonly LibraryEntry[],
  mode: SortMode,
  dir: SortDir,
  searchHitsByAbs: ReadonlyMap<string, SearchHit>,
): LibraryEntry[] {
  const copy = entries.slice();
  // Die vier Roh-Achsen vergleichen aufsteigend (A→Z, alt→neu, klein→groß); ``sign`` dreht das
  // bei ``dir === 'desc'``. Die Spezial-Modi (duplicates/similarity) haben eine eigene feste
  // Reihenfolge und ignorieren die Richtung.
  const sign = dir === 'desc' ? -1 : 1;
  switch (mode) {
    case 'name':
      copy.sort((a, b) => sign * a.filename.localeCompare(b.filename, 'de'));
      break;
    case 'modified':
      copy.sort((a, b) => sign * (a.mtime - b.mtime));
      break;
    case 'created':
      copy.sort((a, b) => sign * (a.ctime - b.ctime));
      break;
    case 'size':
      copy.sort((a, b) => sign * (a.bytes - b.bytes));
      break;
    case 'duplicates':
      // Wird hier nicht sortiert — die Cluster-Reihenfolge kommt aus ``flattenClustersToRows``.
      // Fallback (Clusters fehlen) landet im Aufrufer.
      break;
    case 'similarity':
      // Selbst-Match (Score 100) bleibt damit oben, Nicht-Treffer wandern stabil ans Ende.
      copy.sort((a, b) => {
        const sa = searchHitsByAbs.get(a.absolute_path)?.score;
        const sb = searchHitsByAbs.get(b.absolute_path)?.score;
        if (sa !== undefined && sb !== undefined) return sb - sa;
        if (sa !== undefined) return -1;
        if (sb !== undefined) return 1;
        return a.filename.localeCompare(b.filename, 'de');
      });
      break;
  }
  return copy;
}

function chunk<T>(items: readonly T[], size: number): T[][] {
  if (size < 1) return [items.slice()];
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) {
    out.push(items.slice(i, i + size));
  }
  return out;
}

/** Baut die flache Row-Liste für den Non-Cluster-Pfad: jede Row hält
 * bis zu ``columns`` Einträge, ein Member-Block, keine Divider. */
function rowsFromFlatEntries(
  entries: readonly LibraryEntry[],
  columns: number,
): GridRow[] {
  const chunks = chunk(entries, columns);
  return chunks.map((rowEntries, i) => ({
    kind: 'members',
    rowKey: `flat-row-${i}`,
    entries: rowEntries,
    clusterMatchPcts: new Map<string, number>(),
  }));
}

export function ThumbnailGrid() {
  const entries = useLibraryEntries();
  const sortMode = useLibrarySortMode();
  const sortDir = useLibrarySortDir();
  const setSortMode = useLibraryStore((s) => s.setSortMode);
  const setSortDir = useLibraryStore((s) => s.setSortDir);
  const selectedPath = useLibrarySelectedPath();
  const compareSlotPath = useLibraryCompareSlotPath();
  const selectEntry = useLibraryStore((s) => s.selectEntry);
  const setCompareSlot = useLibraryStore((s) => s.setCompareSlot);
  const duplicateClusters = useLibraryDuplicateClusters();
  const duplicateSingletons = useLibraryDuplicateSingletons();
  const searchResults = useLibrarySearchResults();

  // Mapping: Such-Treffer (``relative_path``) auf ``absolute_path`` über die Live-Walk-Einträge.
  // Wird auch für ``sortMode === 'similarity'`` als Score-Lookup gebraucht — deswegen vor
  // ``sorted`` aufgebaut.
  const searchHitsByAbs = useMemo(() => {
    const map = new Map<string, SearchHit>();
    if (searchResults === null) return map;
    for (const hit of searchResults) {
      const abs = indexedPathToAbsolute(hit.relative_path, entries);
      if (abs === null) continue;
      map.set(abs, hit);
    }
    return map;
  }, [searchResults, entries]);

  // Cluster-Modus aktiv? — sonst silently zurück auf 'name' fallen, ohne den Store zu mutieren
  // (Konvention: kein toter UI-State).
  const inClusterMode =
    sortMode === 'duplicates' && duplicateClusters !== null;
  // Analog zur Cluster-Konvention fällt das Grid sonst stillschweigend auf Name-Sortierung
  // zurück.
  const effectiveSortMode: SortMode =
    sortMode === 'similarity' && searchResults === null ? 'name' : sortMode;

  // Nutzergewählte Spaltenzahl (persistiert).
  const [columns, setColumns] = useState<number>(readStoredColumns);
  useEffect(() => {
    try {
      window.localStorage.setItem(COLUMNS_STORAGE_KEY, String(columns));
    } catch {
      /* ignorieren */
    }
  }, [columns]);

  const sorted = useMemo(
    () => sortEntries(entries, effectiveSortMode, sortDir, searchHitsByAbs),
    [entries, effectiveSortMode, sortDir, searchHitsByAbs],
  );

  const rows: GridRow[] = useMemo(() => {
    if (inClusterMode) {
      return flattenClustersToRows({
        clusters: duplicateClusters ?? [],
        singletons: duplicateSingletons,
        entries,
        columnCount: columns,
      });
    }
    return rowsFromFlatEntries(sorted, columns);
  }, [
    inClusterMode,
    duplicateClusters,
    duplicateSingletons,
    entries,
    sorted,
    columns,
  ]);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const [scrollTop, setScrollTop] = useState(0);
  const [viewportHeight, setViewportHeight] = useState(600);
  const [viewportWidth, setViewportWidth] = useState(0);
  const rafRef = useRef<number | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (el === null) return;
    const measure = (): void => {
      setViewportHeight(el.clientHeight);
      setViewportWidth(el.clientWidth);
    };
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  // Zellbreite = (Containerbreite − Padding − Gaps) / Spalten; Reihenhöhe
  // = quadratische Zelle + vertikaler Gap. Vor der ersten Messung
  // (viewportWidth === 0, z. B. jsdom) gilt der 200²-Fallback.
  const innerWidth = viewportWidth - GRID_PAD * 2;
  const cellWidth =
    innerWidth > 0
      ? Math.max(40, (innerWidth - (columns - 1) * GRID_GAP) / columns)
      : 200;
  const rowHeight =
    viewportWidth > 0 ? Math.round(cellWidth) + GRID_GAP : DEFAULT_ROW_HEIGHT;
  const thumbPx = thumbSizeForCell(cellWidth);

  const handleScroll = (): void => {
    const el = containerRef.current;
    if (el === null) return;
    if (rafRef.current !== null) return;
    rafRef.current = requestAnimationFrame(() => {
      rafRef.current = null;
      setScrollTop(el.scrollTop);
    });
  };

  // Virtualisierung nutzt jetzt die Row-Anzahl, nicht die Eintrag-Anzahl. Fallstrick: Divider
  // zählen als Row, sonst scrollt das Fenster über sie hinweg.
  const virtualize = rows.length >= VIRTUALIZATION_THRESHOLD;
  const visible = computeVisibleWindow(
    {
      scrollTop,
      height: viewportHeight,
      columnCount: 1, // wir zählen ROWS, nicht Einträge
      rowHeight,
      totalEntries: rows.length,
    },
    OVERSCAN_ROWS,
  );

  const handleSelect = (path: string, shift: boolean): void => {
    if (shift) {
      setCompareSlot(path);
    } else {
      selectEntry(path);
    }
  };

  const visibleRows = virtualize
    ? rows.slice(visible.firstIndex, visible.lastIndex + 1)
    : rows;
  const paddingTop = virtualize ? visible.paddingTop : 0;
  const totalHeight = virtualize ? visible.totalHeight : undefined;

  return (
    <div className={styles.gridWrapper}>
      <div
        className={styles.gridSortHeader}
        role="toolbar"
        aria-label="Sortierung"
      >
        {(
          [
            ['name', 'Name'],
            ['modified', 'Geändert'],
            ['created', 'Erstellt'],
            ['size', 'Größe'],
          ] as const
        ).map(([axis, label]) => (
          <button
            key={axis}
            type="button"
            className={`${styles.sortButton} ${sortMode === axis ? styles.sortButtonActive : ''}`}
            aria-pressed={sortMode === axis}
            onClick={() => setSortMode(axis)}
          >
            {label}
          </button>
        ))}
        {/* Richtungs-Toggle: gilt für alle Roh-Achsen. duplicates/similarity haben ihre eigene
            feste Reihenfolge. */}
        <button
          type="button"
          className={styles.sortButton}
          aria-pressed={sortDir === 'desc'}
          aria-label={
            sortDir === 'asc'
              ? 'Sortierrichtung: aufsteigend'
              : 'Sortierrichtung: absteigend'
          }
          title={
            sortDir === 'asc'
              ? 'Aufsteigend (Klick: absteigend)'
              : 'Absteigend (Klick: aufsteigend)'
          }
          onClick={() => setSortDir(sortDir === 'asc' ? 'desc' : 'asc')}
        >
          {sortDir === 'asc' ? '▲' : '▼'}
        </button>
        {/* Spalten-Dichte: füllt die Kacheln in 1–4 Spalten. */}
        <div
          className={styles.gridDensity}
          role="group"
          aria-label="Spalten pro Reihe"
        >
          <span className={styles.gridDensityLabel}>Spalten</span>
          {COLUMN_CHOICES.map((n) => (
            <button
              key={n}
              type="button"
              className={`${styles.sortButton} ${columns === n ? styles.sortButtonActive : ''}`}
              aria-pressed={columns === n}
              onClick={() => setColumns(n)}
              title={`${n} ${n === 1 ? 'Spalte' : 'Spalten'} anzeigen`}
            >
              {n}
            </button>
          ))}
        </div>
        {searchResults !== null && (
          <button
            type="button"
            className={`${styles.sortButton} ${sortMode === 'similarity' ? styles.sortButtonActive : ''}`}
            aria-pressed={sortMode === 'similarity'}
            onClick={() => setSortMode('similarity')}
            title="Nach Ähnlichkeit zur Suchquelle sortieren"
          >
            Ähnlichkeit
          </button>
        )}
        {duplicateClusters !== null && (
          <button
            type="button"
            className={`${styles.sortButton} ${sortMode === 'duplicates' ? styles.sortButtonActive : ''}`}
            aria-pressed={sortMode === 'duplicates'}
            onClick={() => setSortMode('duplicates')}
            title="Cluster-Anordnung"
          >
            Cluster
          </button>
        )}
        <span className={styles.gridCount}>{entries.length} Einträge</span>
      </div>
      <div
        ref={containerRef}
        className={styles.gridContainer}
        onScroll={handleScroll}
        data-testid="library-grid-container"
      >
        <div
          className={styles.gridVirtualContainer}
          style={{ height: totalHeight }}
        >
          <div
            className={styles.gridRowsStack}
            style={
              {
                transform: `translateY(${paddingTop}px)`,
                '--grid-cols': String(columns),
                '--row-height': `${rowHeight}px`,
              } as CSSProperties
            }
          >
            {visibleRows.map((row) =>
              row.kind === 'divider' ? (
                <ClusterDivider
                  key={row.rowKey}
                  label={row.label}
                  clusterId={row.clusterId}
                />
              ) : (
                <div key={row.rowKey} className={styles.gridMembersRow}>
                  {row.entries.map((entry) => {
                    const hit = searchHitsByAbs.get(entry.absolute_path);
                    const pct = row.clusterMatchPcts.get(entry.relative_path);
                    return (
                      <ThumbnailCell
                        key={entry.absolute_path}
                        entry={entry}
                        selected={entry.absolute_path === selectedPath}
                        compareMatch={entry.absolute_path === compareSlotPath}
                        onSelect={handleSelect}
                        thumbPx={thumbPx}
                        {...(hit !== undefined && { searchHit: hit })}
                        {...(pct !== undefined && { clusterMatchPct: pct })}
                      />
                    );
                  })}
                </div>
              ),
            )}
          </div>
        </div>
        {entries.length === 0 && (
          <div className={styles.gridEmpty}>Keine Bilddateien im Ordner.</div>
        )}
      </div>
    </div>
  );
}
