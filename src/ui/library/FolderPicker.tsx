// Folder-Picker für die Library-Werkbank.
//
// Den Ordner-Dialog öffnet Rust (``src-tauri/src/files.rs``) und gibt den
// gewählten Ordner dem Backend frei.
//
// Im reinen Browser-Dev (kein ``__TAURI_INTERNALS__``) fällt der
// Picker auf ein manuelles Text-Input zurück — sonst könnte der User
// das Library-Modul gar nicht ausprobieren, wenn er ``npm run dev``
// statt ``npm run tauri:dev`` benutzt.

import { useState } from 'react';

import { useLibraryStore } from '../../state/libraryStore';

import styles from './LibraryPanel.module.css';
import { openLibraryAt } from './open_library';

function isTauri(): boolean {
  return typeof window !== 'undefined' && '__TAURI_INTERNALS__' in window;
}

async function pickFolderViaTauri(): Promise<string | null> {
  const { invoke } = await import('@tauri-apps/api/core');
  return invoke<string | null>('pick_library_folder');
}

export interface FolderPickerProps {
  /** ``toolbar`` (Default): horizontale Zeile in der Library-Toolbar.
   * ``stacked``: vertikal zentriert für die Start-Kachel im
   * Leerzustand. */
  layout?: 'toolbar' | 'stacked';
}

export function FolderPicker({ layout = 'toolbar' }: FolderPickerProps = {}) {
  const startOpenFolder = useLibraryStore((s) => s.startOpenFolder);
  const setOpenFolderResult = useLibraryStore((s) => s.setOpenFolderResult);
  const setOpenFolderError = useLibraryStore((s) => s.setOpenFolderError);
  const [manualPath, setManualPath] = useState('');

  const handlePick = async (path?: string): Promise<void> => {
    let chosen: string | null = path ?? null;
    if (chosen === null) {
      if (isTauri()) {
        try {
          chosen = await pickFolderViaTauri();
        } catch (err) {
          setOpenFolderError(err instanceof Error ? err.message : String(err));
          return;
        }
      } else {
        chosen = manualPath.trim() || null;
      }
    }
    if (chosen === null || chosen === '') return;
    startOpenFolder();
    try {
      const { folderPath: resolved, entries } = await openLibraryAt(chosen);
      setOpenFolderResult(resolved, entries);
    } catch (err) {
      setOpenFolderError(err instanceof Error ? err.message : String(err));
    }
  };

  return (
    <div
      className={`${styles.folderPicker} ${layout === 'stacked' ? styles.folderPickerStacked : ''}`}
    >
      <button
        type="button"
        className={styles.folderPickerButton}
        onClick={() => void handlePick()}
      >
        Ordner auswählen
      </button>
      {!isTauri() && (
        <input
          type="text"
          className={styles.folderPickerInput}
          placeholder="z. B. C:\Texturen\Stein"
          value={manualPath}
          onChange={(e) => setManualPath(e.target.value)}
        />
      )}
    </div>
  );
}
