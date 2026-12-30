// Helfer für Thumbnail-URLs (Library-Werkbank).
//
// Liefert eine ``Promise<string>`` mit der server-absoluten URL für
// ``GET /api/v1/thumbnail?path=...&size=...``. ``URLSearchParams``
// kodiert den Pfad, sonst zerbricht der Query-Parser bei Windows-
// Backslashes. Layer-Boundary: ``ui → api`` ist erlaubt, daher
// lebt die Funktion direkt in der UI-Schicht (eigene Datei statt
// Inline in ``ThumbnailCell.tsx``, damit ``DetailPane`` / ``ComparePane``
// sie auch wiederverwenden können).
//
// **Bibliothek-Refresh-Fix** — ``cacheBust`` (typisch
// ``LibraryEntry.mtime``) wird als ``&v=…`` angehängt. Wird eine Datei
// am selben Pfad überschrieben, ändert das Re-Listing die ``mtime`` →
// neue URL → der WebView holt frisch statt seinen eigenen Cache zu
// liefern. Greift mit den Backend-Revalidierungs-Headern ineinander
// (``Cache-Control: no-cache`` + ``ETag`` aus der Original-mtime).

import { resolveServerUrl } from '../../api/client';
import type { ThumbnailSize } from '../../lib/libraryTypes';

export async function thumbnailUrl(
  absolutePath: string,
  size: ThumbnailSize,
  cacheBust?: number,
): Promise<string> {
  const query = new URLSearchParams({ path: absolutePath, size: String(size) });
  if (cacheBust !== undefined) {
    query.set('v', String(cacheBust));
  }
  return resolveServerUrl(`/api/v1/thumbnail?${query.toString()}`);
}
