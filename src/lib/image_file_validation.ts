// Geteilte Datei-Validierung für Bild-Eingaben (Regeln).
//
// Bis hierher lebte die Logik privat in :file:`src/ui/drop_zone/DropZone.tsx`.
// Die einheitliche Start-Kachel (``StartTile``) braucht exakt dieselben
// Regeln, deshalb liegt die Validierung jetzt als reiner Lib-Helfer hier
// und wird von DropZone und StartTile gemeinsam genutzt.
//
// Akzeptiert: PNG / JPG / TIFF / WebP, max. 100 MB. Das Backend
// validiert ohnehin nochmal über Magic-Bytes — diese Prüfung ist nur
// die schnelle Frontend-Vorabweisung.
//
// Import-Regel: reines ``lib`` (keine Imports aus ``ui``/``state``/``api``).

const ACCEPTED_MIME = new Set([
  'image/png',
  'image/jpeg',
  'image/tiff',
  'image/webp',
]);
const ACCEPTED_EXT_RE = /\.(png|jpe?g|tiff?|webp)$/i;
const MAX_BYTES = 100 * 1024 * 1024;

/** ``accept``-Attribut-Wert für ``<input type="file">``. */
export const ACCEPTED_IMAGE_INPUT = 'image/png,image/jpeg,image/tiff,image/webp';

export interface ImageFileValidation {
  ok: boolean;
  error?: string;
}

/** Prüft MIME-Typ (oder Extension als Fallback) und Größe.
 *
 * Tauri-WebView2 liefert manchmal leeren ``type``-String (insbesondere
 * bei TIFF) — wir akzeptieren MIME-Match ODER Extension-Match. */
export function validateImageFile(file: File): ImageFileValidation {
  const mimeOk = ACCEPTED_MIME.has(file.type);
  const extOk = ACCEPTED_EXT_RE.test(file.name);
  if (!mimeOk && !extOk) {
    return {
      ok: false,
      error: `Dateityp nicht unterstützt (akzeptiert: PNG, JPG, TIFF, WebP).`,
    };
  }
  if (file.size > MAX_BYTES) {
    return {
      ok: false,
      error: `Datei zu groß (${(file.size / (1024 * 1024)).toFixed(1)} MB; Limit 100 MB).`,
    };
  }
  return { ok: true };
}
