// Bibliothek-Refresh — wiederverwendbarer ``POST /library/open``-Fetch.
//
// Ausgelagert aus ``FolderPicker.tsx``, damit sowohl der Picker (initiales
// Öffnen) als auch ``useLibraryAutoRefresh`` (Neu-Einlesen bei Modus-
// Eintritt + Fenster-Fokus) denselben Mapping-Pfad nutzen. Layer-Boundary:
// ``ui → api, lib`` ist erlaubt.

import { serverFetch } from '../../api/client';
import type { LibraryEntry } from '../../lib/libraryTypes';
import { parseFilenameDimensions } from '../../lib/library_filename_parser';

interface BackendLibraryEntry {
  absolute_path: string;
  relative_path: string;
  filename: string;
  bytes: number;
  mtime: number;
  ctime: number;
}

interface BackendLibraryResponse {
  folder_path: string;
  entries: BackendLibraryEntry[];
}

/** Liest den Ordner-Inhalt neu ein und mappt die Backend-Einträge auf
 * ``LibraryEntry`` (inkl. cm-Parser). ``mtime`` wird durchgereicht — der
 * Thumbnail-Cache-Buster (``thumbnailUrl(..., mtime)``) hängt daran. */
export async function openLibraryAt(folderPath: string): Promise<{
  folderPath: string;
  entries: LibraryEntry[];
}> {
  // ``src/api/types.ts`` ist generiert und enthält die Endpoints erst, sobald ``npm run
  // gen:types`` mit laufendem Backend lief. Bis dahin: ``serverFetch`` (gleicher Pattern wie
  // ``sendToHandlers.postPrep``).
  const response = await serverFetch('/api/v1/library/open', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ folder_path: folderPath }),
  });
  if (!response.ok) {
    let detail = response.statusText;
    try {
      const body = (await response.json()) as { detail?: string };
      if (body.detail) detail = body.detail;
    } catch {
      /* nichts — Status-Text reicht. */
    }
    throw new Error(`POST /library/open: HTTP ${response.status} — ${detail}`);
  }
  const body = (await response.json()) as BackendLibraryResponse;
  const entries: LibraryEntry[] = body.entries.map((e) => ({
    absolute_path: e.absolute_path,
    relative_path: e.relative_path,
    filename: e.filename,
    bytes: e.bytes,
    mtime: e.mtime,
    ctime: e.ctime,
    parsed_cm: parseFilenameDimensions(e.filename),
    status: 'ok' as const,
  }));
  return { folderPath: body.folder_path, entries };
}
