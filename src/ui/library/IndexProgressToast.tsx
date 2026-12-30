// Toast mit Indexierungs-Fortschritt + Cancel-Button.
//
// Sichtbar exakt dann, wenn ein Index-Job läuft (``indexStatus === 'building' && indexJobId !==
// null``). Liest Fortschritt direkt aus ``libraryStore.indexProgress``.
//
// Cancel-Button schickt ``{"type":"cancel"}`` via ``cancelIndexJob``;
// das Subscribe-Promise in ``triggerIndex`` empfängt ein
// ``cancelled``-Frame, setzt ``indexStatus = 'missing'``, der Toast
// verschwindet automatisch.

import { useState } from 'react';

import { cancelIndexJob } from '../../state/librarySearchActions';
import {
  useLibraryIndexJobId,
  useLibraryIndexProgress,
  useLibraryIndexStatus,
} from '../../state/libraryStore';

import styles from './LibraryPanel.module.css';

export function IndexProgressToast() {
  const indexStatus = useLibraryIndexStatus();
  const jobId = useLibraryIndexJobId();
  const progress = useLibraryIndexProgress();
  const [cancelling, setCancelling] = useState(false);

  if (indexStatus !== 'building' || jobId === null) {
    return null;
  }

  const current = progress?.current ?? 0;
  const total = progress?.total ?? 0;
  const phase = progress?.phase ?? 'starting';
  const pct =
    total > 0 ? Math.min(100, Math.round((current / total) * 100)) : 0;

  const handleCancel = async (): Promise<void> => {
    if (cancelling) return;
    setCancelling(true);
    try {
      await cancelIndexJob(jobId);
    } catch (err) {
      console.warn('cancelIndexJob fehlgeschlagen', err);
      setCancelling(false);
    }
    // Den ``cancelling``-State setzen wir bewusst nicht auf ``false``
    // zurück — der Toast verschwindet sowieso, sobald
    // ``indexStatus`` auf ``'missing'`` fällt.
  };

  return (
    <div className={styles.indexToast} role="status" aria-live="polite">
      <div className={styles.indexToastHeader}>
        <span>Indexiere Ordner …</span>
        <span className={styles.indexToastCounter}>
          {total > 0 ? `${current} / ${total}` : current}
        </span>
      </div>
      <div className={styles.indexToastBar} aria-hidden="true">
        <div
          className={styles.indexToastBarFill}
          style={{ width: `${pct}%` }}
        />
      </div>
      <div className={styles.indexToastFooter}>
        <span className={styles.indexToastPhase}>{phase}</span>
        <button
          type="button"
          className={styles.indexToastCancel}
          onClick={() => void handleCancel()}
          disabled={cancelling}
        >
          {cancelling ? 'Bricht ab…' : 'Abbrechen'}
        </button>
      </div>
    </div>
  );
}
