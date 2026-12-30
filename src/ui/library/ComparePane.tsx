// Side-by-side-Vergleich zweier Library-Einträge.
//
// ``PreviewCompare`` passt hier nicht: Dessen Prop-Form passt zur Pipeline-Semantik (Source +
// Result + Result-DownloadSrc), die wir hier nicht haben — wir adaptieren: ``selectedPath`` →
// links, ``compareSlotPath`` → rechts. Beide werden als 1024er-Thumbnails gerendert (Downsample,
// Library-Compare ist sichten, nicht drucken).

import { useEffect, useState } from 'react';

import type { Size } from '../../lib/preview_transform';
import { useLibraryEntries, useLibraryStore } from '../../state/libraryStore';
import { PreviewCompare } from '../preview/PreviewCompare';

import styles from './LibraryPanel.module.css';
import { thumbnailUrl } from './thumbnail_url';

interface ComparePaneProps {
  leftPath: string;
  rightPath: string;
}

export function ComparePane({ leftPath, rightPath }: ComparePaneProps) {
  const clearCompareSlot = useLibraryStore((s) => s.clearCompareSlot);
  const entries = useLibraryEntries();
  const [leftUrl, setLeftUrl] = useState<string | null>(null);
  const [rightUrl, setRightUrl] = useState<string | null>(null);
  const [rightNatural, setRightNatural] = useState<Size | null>(null);

  // Cache-Buster aus den Store-Einträgen (ComparePane bekommt nur Pfade).
  const leftMtime = entries.find((e) => e.absolute_path === leftPath)?.mtime;
  const rightMtime = entries.find((e) => e.absolute_path === rightPath)?.mtime;

  useEffect(() => {
    let cancelled = false;
    void Promise.all([
      thumbnailUrl(leftPath, 1024, leftMtime),
      thumbnailUrl(rightPath, 1024, rightMtime),
    ]).then(([l, r]) => {
      if (cancelled) return;
      setLeftUrl(l);
      setRightUrl(r);
    });
    return () => {
      cancelled = true;
    };
  }, [leftPath, rightPath, leftMtime, rightMtime]);

  if (leftUrl === null || rightUrl === null) {
    return <div className={styles.compareLoading}>Lade Vergleich…</div>;
  }

  return (
    <div className={styles.compareWrap}>
      <div className={styles.compareHeader}>
        <span>Vergleicht mit {rightPath.split(/[\\/]/).pop()}</span>
        <button
          type="button"
          className={styles.compareCloseButton}
          onClick={clearCompareSlot}
          aria-label="Vergleich beenden"
        >
          ✕ Vergleich beenden
        </button>
      </div>
      <PreviewCompare
        sourceObjectUrl={leftUrl}
        resultSrc={rightUrl}
        resultDownloadSrc={rightUrl}
        resultNatural={rightNatural}
        onResultLoad={(size) => setRightNatural(size)}
      />
    </div>
  );
}
