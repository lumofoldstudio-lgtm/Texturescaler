// TS-Re-Implementation des Backend-cm-Filename-Parsers.
//
// Aliasiert ``parseDimensionsFromStem`` aus ``filename_pattern.ts`` und gibt der Library-Schicht
// eine semantisch passendere API: ``parseFilenameDimensions(filename) → {w, h} | null``. Statt
// eines [w, h]-Tupels liefert die Library-Variante ein benanntes Objekt — die Konsumenten
// (``DetailPane``, Send-To-Generate) schreiben das direkt in ``LibraryEntry.parsed_cm`` bzw.
// ``inputStore.setSourceCm``.
//
// Drift-Schutz: die Fixture-Liste in ``library_filename_parser.test.ts`` ist 1:1 dieselbe wie in
// ``filename_pattern.test.ts`` und in ``test_batch_pattern.py``. Beide JS-Pfade nutzen denselben
// Regex, sodass eine Änderung in einer Quelle die Tests an der anderen sofort bricht.
//
// Import-Regel: ``lib → lib``.

import { parseDimensionsFromStem, stemFromFilename } from './filename_pattern';

/** Parsing-Ergebnis: Material-Maße in cm pro Achse. */
export interface ParsedFilenameDimensions {
  w: number;
  h: number;
}

/** Liest die erste ``WxH``-Paarung aus dem Filename (Stem ohne Extension).
 *
 * Liefert ``null`` bei keinem Match oder wenn eine der beiden Zahlen
 * ``<= 0`` ist. Pfad-Separatoren werden nicht behandelt — der Aufrufer
 * (``libraryStore.openFolder``-Pipeline) übergibt den reinen Basename.
 */
export function parseFilenameDimensions(
  filename: string,
): ParsedFilenameDimensions | null {
  const stem = stemFromFilename(filename);
  const dims = parseDimensionsFromStem(stem);
  if (dims === null) return null;
  return { w: dims[0], h: dims[1] };
}
