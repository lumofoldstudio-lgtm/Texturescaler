// Eigenes, flaches Bibliothek-Kontextmenü über der Vorschau. Ersetzt das WebView2-Default-Menü
// (dessen „Bildlink kopieren" nur die herunterskalierte Thumbnail-/``blob:``-URL liefert, keinen
// Laufwerkspfad).
//
// Optionen (B-E, flach — kein Untermenü):
//   · „Pfad kopieren"          → navigator.clipboard (echter absoluter Pfad)
//   · „Im Explorer anzeigen"   → Opener-Plugin reveal_item_in_dir
//   · „Im Systembetrachter öffnen" → bestehendes openInSystemViewer
//
// Keine neue Dependency: Clipboard über die DOM-API, Explorer/Viewer über
// den vorhandenen ``invoke``-Pfad. Schliesst bei Klick außerhalb + Escape
// (Listener-Pattern: document-Mousedown/Keydown nur während offen).
//
// Import-Regel: ``ui → state, lib, styles, ui``.

import { useEffect, useRef } from 'react';

import { openInSystemViewer, revealInExplorer } from '../../lib/system_opener';

import styles from './LibraryPanel.module.css';

interface LibraryContextMenuProps {
  /** Viewport-Koordinaten der Cursor-Position (``event.clientX/Y``). */
  x: number;
  y: number;
  /** Echter, absoluter Laufwerkspfad der selektierten Datei. */
  absolutePath: string;
  onClose: () => void;
}

export function LibraryContextMenu({
  x,
  y,
  absolutePath,
  onClose,
}: LibraryContextMenuProps) {
  const menuRef = useRef<HTMLDivElement>(null);

  // Dismiss bei Klick außerhalb + Escape (nur solange das Menü offen ist).
  useEffect(() => {
    const onMouseDown = (e: MouseEvent): void => {
      if (
        menuRef.current !== null &&
        !menuRef.current.contains(e.target as Node)
      ) {
        onClose();
      }
    };
    const onKeyDown = (e: KeyboardEvent): void => {
      if (e.key === 'Escape') onClose();
    };
    document.addEventListener('mousedown', onMouseDown);
    document.addEventListener('keydown', onKeyDown);
    return () => {
      document.removeEventListener('mousedown', onMouseDown);
      document.removeEventListener('keydown', onKeyDown);
    };
  }, [onClose]);

  // Aktion **synchron** auslösen (sonst sieht ein Klick-Handler den Effekt
  // erst im nächsten Microtask), dann schließen. Async-Aktionen (Opener,
  // Clipboard) laufen „fire and forget" weiter; ein Fehler (Pfad weg/
  // Permission) bleibt still — alle drei sind optionale Convenience-Aktionen.
  const run = (action: () => void | Promise<void>) => (): void => {
    try {
      const result = action();
      if (result instanceof Promise) result.catch(() => {});
    } catch {
      /* still: optionale Aktion */
    }
    onClose();
  };

  return (
    <div
      ref={menuRef}
      className={styles.libraryContextMenu}
      style={{ left: x, top: y }}
      role="menu"
      aria-label="Bibliothek-Aktionen"
    >
      <button
        type="button"
        role="menuitem"
        className={styles.libraryContextMenuItem}
        onClick={run(() => navigator.clipboard.writeText(absolutePath))}
      >
        Pfad kopieren
      </button>
      <button
        type="button"
        role="menuitem"
        className={styles.libraryContextMenuItem}
        onClick={run(() => revealInExplorer(absolutePath))}
      >
        Im Explorer anzeigen
      </button>
      <button
        type="button"
        role="menuitem"
        className={styles.libraryContextMenuItem}
        onClick={run(() => openInSystemViewer(absolutePath))}
      >
        Im Systembetrachter öffnen
      </button>
    </div>
  );
}
