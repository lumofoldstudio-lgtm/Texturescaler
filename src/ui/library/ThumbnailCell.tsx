// Einzelne Grid-Kachel (statische Vorschau).
//
// Zeigt das 200²-Thumbnail, Auswahl-Border und ggf. Search-/Cluster-Badges.
//
// - Props ``searchHit`` und ``clusterMatchPct`` triggern jeweils einen
//   ``ScoreBadge`` oben rechts; bei gleichzeitig gesetzten Werten
//   werden beide gestapelt (Search oben, Cluster unten).
// - Highlight-Border via ``box-shadow`` (additiv): innen
//   ``var(--accent)`` für Such-Hits, außen ``var(--cluster-accent)``
//   für Cluster-Mitglieder. Beide gleichzeitig erzeugt einen
//   doppelten Ring.
// - Doppelklick öffnet die Datei im OS-Standard-Bildbetrachter
//   über ``openInSystemViewer`` (Tauri-Opener-Plugin).

import { useEffect, useState } from 'react';

import type {
  LibraryEntry,
  SearchHit,
  ThumbnailSize,
} from '../../lib/libraryTypes';
import { openInSystemViewer } from '../../lib/system_opener';

import styles from './LibraryPanel.module.css';
import { ScoreBadge } from './ScoreBadge';
import { thumbnailUrl } from './thumbnail_url';

interface ThumbnailCellProps {
  entry: LibraryEntry;
  selected: boolean;
  compareMatch: boolean;
  onSelect: (path: string, shiftKey: boolean) => void;
  /** Wenn gesetzt, ist diese Kachel ein Such-Treffer; Highlight + ScoreBadge werden gerendert. */
  searchHit?: SearchHit;
  /** Wenn gesetzt, ist diese Kachel Mitglied eines Duplikat-Clusters; %-Wert ist
   * ``mapHammingToScorePct(hamming_to_centroid)``. */
  clusterMatchPct?: number;
  /** Angeforderte Thumbnail-Auflösung — skaliert mit der Zellgröße (Spaltenzahl × Panelbreite),
   * damit große Kacheln nicht verpixeln. Default 200. */
  thumbPx?: ThumbnailSize;
}

export function ThumbnailCell({
  entry,
  selected,
  compareMatch,
  onSelect,
  searchHit,
  clusterMatchPct,
  thumbPx = 200,
}: ThumbnailCellProps) {
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    // ``entry.mtime`` als Cache-Buster: überschreibt der User die Datei,
    // liefert das Re-Listing eine neue mtime → neue URL → frisches Bild.
    void thumbnailUrl(entry.absolute_path, thumbPx, entry.mtime).then((url) => {
      if (!cancelled) setPreviewUrl(url);
    });
    return () => {
      cancelled = true;
    };
  }, [entry.absolute_path, thumbPx, entry.mtime]);

  const handleClick = (e: React.MouseEvent): void => {
    onSelect(entry.absolute_path, e.shiftKey);
  };

  const handleDoubleClick = (): void => {
    // System-Bildbetrachter — Throw aus dem Plugin wird stillschweigend
    // verschluckt (siehe ``system_opener.ts``: Convenience-Aktion).
    void openInSystemViewer(entry.absolute_path).catch((err: unknown) => {
      console.warn('openInSystemViewer fehlgeschlagen', err);
    });
  };

  const className = [
    styles.cell,
    selected ? styles.cellSelected : '',
    compareMatch ? styles.cellCompare : '',
    entry.status === 'error' ? styles.cellError : '',
    searchHit !== undefined ? styles.cellSearchHit : '',
    clusterMatchPct !== undefined ? styles.cellClusterMember : '',
  ]
    .filter(Boolean)
    .join(' ');

  return (
    <button
      type="button"
      className={className}
      onClick={handleClick}
      onDoubleClick={handleDoubleClick}
      aria-selected={selected}
      title={entry.filename}
    >
      {previewUrl !== null && (
        <img
          className={styles.cellThumb}
          src={previewUrl}
          alt={entry.filename}
          loading="lazy"
          draggable={false}
        />
      )}
      {(searchHit !== undefined || clusterMatchPct !== undefined) && (
        <div className={styles.cellBadgeStack}>
          {searchHit !== undefined && (
            <ScoreBadge kind="search" pct={searchHit.score} />
          )}
          {clusterMatchPct !== undefined && (
            <ScoreBadge kind="cluster" pct={clusterMatchPct} />
          )}
        </div>
      )}
      <div className={styles.cellLabel}>{entry.filename}</div>
      {entry.status === 'error' && (
        <div className={styles.cellErrorBadge}>⚠ unlesbar</div>
      )}
    </button>
  );
}
