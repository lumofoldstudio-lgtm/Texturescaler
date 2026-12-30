// TS-Port des Backend-Dateinamen-Regex.
//
// Spiegelt ``backend/core/batch.py::_FILENAME_PATTERN_RE`` / ``parse_filename_dimensions``. Wird
// im Source-cm-Modus ``filename`` benutzt, damit der Filename-Chip ohne Backend-Roundtrip einen
// Vorschlag liefert.
//
// Drift-Schutz: die Fixtures in
// ``src/lib/__tests__/filename_pattern.test.ts`` sind 1:1 dieselben
// wie in ``backend/tests/test_batch_pattern.py`` — wenn eine Sprache
// das Verhalten ändert, brechen die Tests auf der anderen Seite.

const FILENAME_PATTERN_RE = /(\d+(?:\.\d+)?)\s*[x×]\s*(\d+(?:\.\d+)?)/i;

/**
 * Liest das erste ``WxH``-Pärchen aus dem Dateinamen-Stem
 * (ohne Extension).
 *
 * Akzeptiert ASCII-``x`` und Unicode-``×`` als Trenner,
 * Whitespace drumherum, Ganzzahlen und Dezimalzahlen, ``X`` wird
 * case-insensitiv erkannt. Erster Match gewinnt — bei
 * ``60x60_4096x4096`` ist das die Quellgröße ``(60, 60)``.
 *
 * Returns ``null`` bei keinem Match **und** wenn eine der beiden
 * Zahlen ≤ 0 ist (parität zum Backend: ``0x0_strange`` rutscht zum
 * Fallback statt zu crashen).
 */
export function parseDimensionsFromStem(
  stem: string,
): [number, number] | null {
  const match = FILENAME_PATTERN_RE.exec(stem);
  if (match === null) {
    return null;
  }
  const w = Number(match[1]);
  const h = Number(match[2]);
  if (!(w > 0) || !(h > 0)) {
    return null;
  }
  return [w, h];
}

/**
 * Entfernt die Datei-Extension (alles ab dem letzten ``.``), falls
 * vorhanden. Pfad-Separatoren werden nicht behandelt — Aufrufer
 * sollten nur den Basename übergeben.
 */
export function stemFromFilename(filename: string): string {
  const dot = filename.lastIndexOf('.');
  if (dot <= 0) {
    return filename;
  }
  return filename.slice(0, dot);
}
