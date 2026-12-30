// Mapping von Index-Pfaden auf Library-Einträge.
//
// Backend liefert ``relative_path`` (POSIX-Forward-Slash, relativ zur
// Library-Wurzel) in :class:`SearchHitSchema` und :class:`ClusterMemberSchema`.
// Das Grid hebt aber Einträge über ``LibraryEntry.absolute_path`` hervor —
// wir müssen also zwischen den beiden Repräsentationen übersetzen.
//
// Die Entscheidung ist: **Frontend-seitiges Mapping** über die Live-``entries``-Liste aus dem
// letzten ``library/open``. Treffer ohne passenden Eintrag (z. B. Datei wurde nach dem ``open``
// gelöscht, der Index kennt sie aber noch) werden stillschweigend verworfen — mit
// Console-Warning, damit der Drift bei der UI-Entwicklung sichtbar bleibt, aber nicht zum Crash
// führt.
//
// Import-Regel: ``lib → lib``. Reine Helfer, keine Store-/API-Imports.

import type { LibraryEntry } from './libraryTypes';

/** Sucht den Library-Eintrag mit ``relative_path === relativePath`` und
 * liefert dessen ``absolute_path``. ``null`` wenn kein Eintrag passt —
 * der Aufrufer entscheidet, was zu tun ist (z. B. Hit aus Highlight-
 * Map auslassen).
 *
 * Kein Fallback-Pfad-Konstruktion über die Library-Wurzel. Wir validieren strikt gegen die
 * Live-Walk-Einträge, sonst zeigt das Highlight auf eine nicht mehr im Grid sichtbare Datei. */
export function indexedPathToAbsolute(
  relativePath: string,
  entries: readonly LibraryEntry[],
): string | null {
  const hit = entries.find((e) => e.relative_path === relativePath);
  return hit?.absolute_path ?? null;
}

/** Batch-Variante: liefert die Liste der ``absolute_path``-Werte für
 * eine Liste von Index-Pfaden. Pfade ohne Mapping werden übersprungen
 * und einmalig pro Aufruf als Console-Warning gemeldet (mit Anzahl,
 * damit der Log nicht spammt). Reihenfolge der Inputs bleibt erhalten,
 * Drops werden nicht durch ``null`` markiert — der Aufrufer kann die
 * Listen-Längen-Differenz selbst beobachten, wenn er sie braucht. */
export function indexedPathsToAbsolutes(
  relativePaths: readonly string[],
  entries: readonly LibraryEntry[],
): string[] {
  const mapped: string[] = [];
  let droppedCount = 0;
  for (const relativePath of relativePaths) {
    const abs = indexedPathToAbsolute(relativePath, entries);
    if (abs === null) {
      droppedCount += 1;
      continue;
    }
    mapped.push(abs);
  }
  if (droppedCount > 0) {
    console.warn(
      `indexedPathsToAbsolutes: ${droppedCount} Index-Pfad(e) ohne Library-Eintrag übersprungen.`,
    );
  }
  return mapped;
}
