// Library-Werkbank-Hauptpanel.
//
// Drei-Bereich-Layout:
//   * Toolbar (oben): FolderPicker + SearchToggle + DuplicateToggle (Sort-Header bleibt im Grid
//     selbst).
//   * Werkbank (unten): LibraryWorkbench — Grid links, DetailPane rechts, dazwischen ein ziehbarer
//     Splitter.
//
// Empty-State, solange ``folderPath === null``.

import {
  useLibraryEntriesStatus,
  useLibraryFolderPath,
} from '../../state/libraryStore';

import { StartTile } from '../start/StartTile';

import { DuplicateToggle } from './DuplicateToggle';
import { FolderPicker } from './FolderPicker';
import { IndexProgressToast } from './IndexProgressToast';
import styles from './LibraryPanel.module.css';
import { LibraryWorkbench } from './LibraryWorkbench';
import { SearchToggle } from './SearchToggle';
import { useLibraryAutoRefresh } from './useLibraryAutoRefresh';

export function LibraryPanel() {
  const folderPath = useLibraryFolderPath();
  const status = useLibraryEntriesStatus();

  // Bibliothek-Refresh: bei Modus-Eintritt + Fenster-Fokus neu einlesen,
  // damit ueberschriebene/neue/geloeschte Dateien ohne Neustart auftauchen.
  useLibraryAutoRefresh();

  return (
    <div className={styles.libraryPanel}>
      <div className={styles.libraryToolbar}>
        <FolderPicker />
        <SearchToggle />
        <DuplicateToggle />
        <div className={styles.toolbarSpacer} />
      </div>
      {folderPath === null ? (
        <div className={styles.libraryEmptyTile}>
          <StartTile
            icon="▦"
            title="Ordner mit Texturen wählen"
            subtitle="Wählen Sie einen Ordner mit Bilddateien, um die Bibliothek zu öffnen"
          >
            <FolderPicker layout="stacked" />
          </StartTile>
          {status.kind === 'loading' && (
            <div className={styles.libraryStatus}>Lade Ordner…</div>
          )}
          {status.kind === 'error' && (
            <div className={styles.libraryStatusError}>
              Fehler beim Öffnen: {status.message}
            </div>
          )}
        </div>
      ) : (
        <LibraryWorkbench />
      )}
      <IndexProgressToast />
    </div>
  );
}
