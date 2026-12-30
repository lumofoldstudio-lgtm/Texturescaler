// Bibliothek-Refresh — automatisches Neu-Einlesen des aktiven Ordners.
//
// Zwei Trigger:
//   1. **Modus-Eintritt** — beim Mount der ``LibraryPanel`` (Library-Modus
//      betreten), falls bereits ein Ordner offen ist.
//   2. **Fenster-Fokus** — ``window.focus`` + ``visibilitychange``; deckt
//      „extern bearbeitet, dann zurück zur App" ab (das Hauptszenario:
//      Datei in einem anderen Programm ueberschrieben/geloescht).
//
// Der Refetch nutzt ``setOpenFolderResult`` (NICHT ``startOpenFolder``):
// er ersetzt nur ``entries``, behält also Selection, Compare-Slot,
// ``prepOps`` und Such-/Duplikat-Resultate. Liefert das Re-Listing
// identische Daten, bleiben mtime + Pfade gleich → die Thumbnail-URLs
// ändern sich nicht → kein Bild-Reload (nur ein Grid-Re-Render).
//
// Greift mit dem mtime-Cache-Buster (``thumbnailUrl(..., mtime)``)
// zusammen: erst das frische mtime aus diesem Refetch lässt eine
// überschriebene Datei als neue URL durch.

import { useEffect, useRef } from 'react';

import { useLibraryStore } from '../../state/libraryStore';

import { openLibraryAt } from './open_library';

export function useLibraryAutoRefresh(): void {
  // Verhindert überlappende Refetches (Fokus + visibilitychange feuern
  // beim Zurückkehren oft im Doppelpack).
  const inFlight = useRef(false);

  useEffect(() => {
    let cancelled = false;

    async function refetch(): Promise<void> {
      const state = useLibraryStore.getState();
      const folderPath = state.folderPath;
      // Nichts offen → nichts zu tun (Empty-State).
      if (folderPath === null) return;
      // Ein laufendes ``startOpenFolder`` (User wählt gerade) nicht stören.
      if (state.entriesStatus.kind === 'loading') return;
      if (inFlight.current) return;
      inFlight.current = true;
      try {
        const { folderPath: resolved, entries } = await openLibraryAt(folderPath);
        if (cancelled) return;
        useLibraryStore.getState().setOpenFolderResult(resolved, entries);
      } catch (err) {
        if (cancelled) return;
        useLibraryStore
          .getState()
          .setOpenFolderError(err instanceof Error ? err.message : String(err));
      } finally {
        inFlight.current = false;
      }
    }

    // 1. Modus-Eintritt.
    void refetch();

    // 2. Fenster-Fokus.
    function onFocus(): void {
      void refetch();
    }
    function onVisibility(): void {
      if (document.visibilityState === 'visible') void refetch();
    }
    window.addEventListener('focus', onFocus);
    document.addEventListener('visibilitychange', onVisibility);

    return () => {
      cancelled = true;
      window.removeEventListener('focus', onFocus);
      document.removeEventListener('visibilitychange', onVisibility);
    };
    // Leeres Dep-Array: einmal beim Mount registrieren. ``refetch`` liest
    // den aktuellen Store über ``getState()``, daher keine stale Closure.
  }, []);
}
