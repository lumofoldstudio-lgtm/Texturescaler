// Anzeige-Helfer für die Roh-Metadaten-Zeile im DetailPane.
//
// Leaf-Schicht (``lib``): pure Funktionen, keine DOM-/Store-/API-Imports. Getrennt von der
// cm/DPI-Logik — diese hier formatieren nur die rohen Dateimetadaten (Größe, Format) für die
// Anzeige.
//
// Import-Regel: ``lib → lib``.

/** Formatiert eine Dateigröße menschenlesbar (B/kB/MB).
 *
 * Binäre Einheiten (1 kB = 1024 B), konsistent zur Limit-Prüfung in
 * :func:`validateImageFile`. Eine Nachkommastelle ab kB; ganze Bytes ohne
 * Komma. Defensiv: negative/NaN-Eingaben → ``'0 B'``. */
export function formatFileSize(bytes: number): string {
  if (!Number.isFinite(bytes) || bytes <= 0) return '0 B';
  if (bytes < 1024) return `${Math.round(bytes)} B`;
  const kb = bytes / 1024;
  if (kb < 1024) return `${kb.toFixed(1)} kB`;
  return `${(kb / 1024).toFixed(1)} MB`;
}

/** Leitet das Anzeige-Format aus der Datei-Endung ab (Grossbuchstaben,
 * z. B. ``PNG``/``JPG``/``TIFF``). Liefert ``null``, wenn keine Endung
 * erkennbar ist (kein Punkt oder leere Endung) — der Aufrufer zeigt dann
 * keinen Format-Teil. */
export function formatImageFormat(filename: string): string | null {
  const dot = filename.lastIndexOf('.');
  if (dot < 0 || dot === filename.length - 1) return null;
  return filename.slice(dot + 1).toUpperCase();
}

/** Leitet das Anzeige-Format aus einem MIME-Typ ab (z. B. ``image/png`` → ``PNG``, ``image/jpeg`` →
 * ``JPG``). Wird genutzt, wenn ein Arbeitsbild-Blob vorliegt (nach einem Bake): dessen
 * ``blob.type`` ist die aktuelle, echte Format-Quelle — der Original-Dateiname passt dann nicht
 * mehr. Liefert ``null`` für Nicht-Bild-/leere MIME-Typen (Aufrufer zeigt dann keinen
 * Format-Teil). */
export function formatImageFormatFromMime(mime: string): string | null {
  if (!mime.startsWith('image/')) return null;
  const subtype = mime.slice('image/'.length).toLowerCase();
  const base = subtype.split('+', 1)[0] ?? '';
  if (base === '') return null;
  return base === 'jpeg' ? 'JPG' : base.toUpperCase();
}
