// Duplikat-Toggle + Strictness-Popover.
//
// Zwei Elemente in einem Container: der Haupt-Toggle (klick toggelt ``duplicatesActive``) und ein
// kleines Caret rechts daneben, das den Strictness-Popover oeffnet/schliesst. Drei Radio-Buttons
// im Popover (Streng / Normal / Locker) — Klick auf eine Stufe aktualisiert ``searchStrictness``
// und ruft ``triggerDuplicates`` neu, falls der Toggle aktiv ist. Sonst wartet die neue Strenge
// auf den nächsten Toggle-Aktiv-Klick.
//
// Indexierungs-Auto-Trigger analog SearchToggle.
//
// Icon: inline SVG „Duplikat". Bewusst kein ``lucide-react``-Install.

import { useCallback, useEffect, useRef, useState } from 'react';

import {
  DUPLICATE_STRICTNESS_ORDER,
  STRICTNESS_LABELS,
  type DuplicateStrictness,
} from '../../lib/duplicate_strictness';
import {
  triggerDuplicates,
  triggerIndex,
} from '../../state/librarySearchActions';
import {
  useLibraryDuplicatesActive,
  useLibraryFolderPath,
  useLibraryIndexStatus,
  useLibrarySortMode,
  useLibraryStore,
  useLibraryStrictness,
} from '../../state/libraryStore';

import styles from './LibraryPanel.module.css';

function MergeIcon() {
  return (
    <svg
      className={styles.toggleIcon}
      viewBox="0 0 24 24"
      width="18"
      height="18"
      fill="none"
      stroke="currentColor"
      strokeWidth="2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <rect x="4" y="4" width="11" height="11" rx="2" />
      <rect x="9" y="9" width="11" height="11" rx="2" />
    </svg>
  );
}

export function DuplicateToggle() {
  const folderPath = useLibraryFolderPath();
  const duplicatesActive = useLibraryDuplicatesActive();
  const indexStatus = useLibraryIndexStatus();
  const strictness = useLibraryStrictness();
  const sortMode = useLibrarySortMode();
  const setDuplicatesActive = useLibraryStore((s) => s.setDuplicatesActive);
  const setDuplicateClusters = useLibraryStore((s) => s.setDuplicateClusters);
  const setSearchStrictness = useLibraryStore((s) => s.setSearchStrictness);
  const setSortMode = useLibraryStore((s) => s.setSortMode);

  const [popoverOpen, setPopoverOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);

  // Outside-Click schließt den Popover (Standard-Disclosure-Pattern).
  useEffect(() => {
    if (!popoverOpen) return;
    const handler = (e: MouseEvent) => {
      if (
        containerRef.current !== null &&
        !containerRef.current.contains(e.target as Node)
      ) {
        setPopoverOpen(false);
      }
    };
    document.addEventListener('mousedown', handler);
    return () => document.removeEventListener('mousedown', handler);
  }, [popoverOpen]);

  const disabled = folderPath === null;

  const runDuplicates = useCallback(
    (override?: DuplicateStrictness): Promise<void> =>
      triggerDuplicates(override).then(() => {
        // Erfolg-Pfad: Sort-Modus wechselt auf Cluster-Anordnung, damit man die neuen Cluster
        // sofort visuell zugeordnet sieht.
        useLibraryStore.getState().setSortMode('duplicates');
      }),
    [],
  );

  const handleToggleClick = useCallback(() => {
    if (disabled) return;
    const next = !duplicatesActive;
    setDuplicatesActive(next);

    if (!next) {
      setDuplicateClusters(null, []);
      if (sortMode === 'duplicates') {
        setSortMode('name');
      }
      return;
    }

    if (indexStatus === 'fresh') {
      void runDuplicates().catch((err: unknown) => {
        console.warn('triggerDuplicates fehlgeschlagen', err);
      });
      return;
    }

    void triggerIndex()
      .then(() => runDuplicates())
      .catch((err: unknown) => {
        console.warn('Index/Duplicates-Kette fehlgeschlagen', err);
      });
  }, [
    disabled,
    duplicatesActive,
    indexStatus,
    sortMode,
    setDuplicatesActive,
    setDuplicateClusters,
    setSortMode,
    runDuplicates,
  ]);

  const handleStrictnessSelect = useCallback(
    (next: DuplicateStrictness) => {
      setSearchStrictness(next);
      setPopoverOpen(false);
      if (!duplicatesActive) return;
      // Re-Trigger mit neuer Strenge (Fallstrick: ohne diesen Call sieht der User keinen Effekt
      // bis zum nächsten Toggle-Klick).
      void runDuplicates(next).catch((err: unknown) => {
        console.warn('triggerDuplicates (Strictness-Re-Trigger) fehlgeschlagen', err);
      });
    },
    [duplicatesActive, runDuplicates, setSearchStrictness],
  );

  const label = duplicatesActive ? 'Duplikate aktiv' : 'Duplikatensuche';
  const title = disabled ? 'Erst einen Library-Ordner wählen' : label;

  return (
    <div className={styles.toolbarToggleGroup} ref={containerRef}>
      <button
        type="button"
        className={`${styles.toolbarToggle} ${
          duplicatesActive ? styles.toolbarToggleActive : ''
        }`}
        onClick={handleToggleClick}
        disabled={disabled}
        aria-pressed={duplicatesActive}
        aria-label={label}
        title={title}
      >
        <MergeIcon />
        <span className={styles.toolbarToggleLabel}>Duplikatensuche</span>
      </button>
      <button
        type="button"
        className={styles.toolbarToggleCaret}
        onClick={() => setPopoverOpen((v) => !v)}
        disabled={disabled}
        aria-haspopup="true"
        aria-expanded={popoverOpen}
        aria-label={`Strenge: ${STRICTNESS_LABELS[strictness]}`}
        title="Strenge auswählen"
      >
        ▾
      </button>
      {popoverOpen && (
        <div
          className={styles.strictnessPopover}
          role="menu"
          aria-label="Cluster-Strenge"
        >
          <div className={styles.strictnessHeader}>Strenge</div>
          {DUPLICATE_STRICTNESS_ORDER.map((level) => (
            <button
              key={level}
              type="button"
              role="menuitemradio"
              aria-checked={strictness === level}
              className={`${styles.strictnessOption} ${
                strictness === level ? styles.strictnessOptionActive : ''
              }`}
              onClick={() => handleStrictnessSelect(level)}
            >
              {STRICTNESS_LABELS[level]}
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
