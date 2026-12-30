// Lupen-Toggle für die Smart-Search.
//
// Klick togglet ``searchActive``. Beim Aktivieren wird über ``triggerIndex`` (falls nötig) und
// ``triggerSearch`` der Live-Roundtrip angestossen; beim Deaktivieren werden die Resultate
// weggeworfen. Disabled solange keine Library oder keine Selection — die Suche braucht einen
// Query-Pfad.
//
// Icon: inline SVG (Lupe).

import { useCallback } from 'react';

import {
  triggerIndex,
  triggerSearch,
} from '../../state/librarySearchActions';
import {
  useLibraryEntries,
  useLibraryFolderPath,
  useLibraryIndexStatus,
  useLibrarySearchActive,
  useLibrarySelectedPath,
  useLibrarySortMode,
  useLibraryStore,
} from '../../state/libraryStore';

import styles from './LibraryPanel.module.css';

function SearchIcon() {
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
      <circle cx="10.5" cy="10.5" r="7" />
      <line x1="21" y1="21" x2="15.5" y2="15.5" />
      <path d="M 7.5 9.4 q 1.5 -1.6 3 0 t 3 0" strokeWidth="1.4" />
      <path d="M 7.5 12 q 1.5 -1.6 3 0 t 3 0" strokeWidth="1.4" />
    </svg>
  );
}

export function SearchToggle() {
  const folderPath = useLibraryFolderPath();
  const entries = useLibraryEntries();
  const selectedPath = useLibrarySelectedPath();
  const searchActive = useLibrarySearchActive();
  const indexStatus = useLibraryIndexStatus();
  const sortMode = useLibrarySortMode();
  const setSearchActive = useLibraryStore((s) => s.setSearchActive);
  const setSearchResults = useLibraryStore((s) => s.setSearchResults);
  const setSortMode = useLibraryStore((s) => s.setSortMode);

  const disabled = folderPath === null || selectedPath === null;

  const handleClick = useCallback(() => {
    if (disabled) return;
    const next = !searchActive;
    setSearchActive(next);

    if (!next) {
      // Deaktivieren: Trefferliste wegwerfen, Highlights verschwinden im
      // Grid sofort (ThumbnailCell rendert ``searchHit`` nur, wenn die
      // Map gefüllt ist). Wenn der User in der Similarity-Sortierung
      // war, fällt das Grid auf Name-Sort zurück — analog zu der
      // Duplikat-Toggle-Deaktivierung.
      setSearchResults(null, null);
      if (sortMode === 'similarity') {
        setSortMode('name');
      }
      return;
    }

    // Aktivieren: Selection-Pfad in ``relative_path`` auflösen.
    const selectedEntry = entries.find((e) => e.absolute_path === selectedPath);
    if (selectedEntry === undefined) return;
    const queryRel = selectedEntry.relative_path;

    const runSearch = (): Promise<void> =>
      triggerSearch(queryRel, 10).then(() => {
        // Bei Erfolg auf Ähnlichkeits-Sortierung umschalten, damit die
        // Top-Treffer oben stehen — analog zum Duplikat-Toggle, der bei
        // Erfolg auf ``'duplicates'`` schaltet.
        useLibraryStore.getState().setSortMode('similarity');
      });

    if (indexStatus === 'fresh') {
      void runSearch().catch((err: unknown) => {
        console.warn('triggerSearch fehlgeschlagen', err);
      });
      return;
    }

    // Index fehlt / unbekannt / stale → erst Index bauen, dann Suche.
    void triggerIndex()
      .then(runSearch)
      .catch((err: unknown) => {
        console.warn('Index/Search-Kette fehlgeschlagen', err);
      });
  }, [
    disabled,
    searchActive,
    entries,
    selectedPath,
    indexStatus,
    sortMode,
    setSearchActive,
    setSearchResults,
    setSortMode,
  ]);

  const label = searchActive ? 'Suche aktiv' : 'Ähnlichkeitssuche';
  const title = disabled
    ? 'Wählen Sie eine Textur als Suchquelle'
    : label;

  return (
    <button
      type="button"
      className={`${styles.toolbarToggle} ${
        searchActive ? styles.toolbarToggleActive : ''
      }`}
      onClick={handleClick}
      disabled={disabled}
      aria-pressed={searchActive}
      aria-label={label}
      title={title}
    >
      <SearchIcon />
      <span className={styles.toolbarToggleLabel}>Ähnlichkeitssuche</span>
    </button>
  );
}
