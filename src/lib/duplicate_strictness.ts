// Strictness-Mapping für den Duplikat-Cluster-Modus.
//
// API-seitig ist ``hamming_threshold`` ein ``int`` in ``[0, 64]`` —
// theoretisch 65 Stufen. Im UI exponieren wir drei diskrete Stops, weil
// der Unterschied zwischen z. B. 4 und 5 für den Anwender nicht sichtbar
// ist, drei klare Granularitäten aber schon. Die Mapping-Tabelle lebt
// hier als einzige Quelle der Wahrheit; ``DuplicateToggle`` und das
// ``triggerDuplicates``-Action lesen beide darüber.
//
// Mapping: strict → 3 ("Streng": kaum Hamming-Toleranz, fast nur Pixel-
//                gleiche Texturen werden geclustert)
//   normal → 5   ("Normal", Default)
//   loose  → 10  ("Locker": auch sichtbar gedrehte/leicht abgewandelte
//                Versionen kommen zusammen)
//
// Import-Regel: ``lib → lib``. Reine Konstanten + Pure-Mapping-Funktion.

export const DUPLICATE_STRICTNESS_LEVELS = {
  strict: 3,
  normal: 5,
  loose: 10,
} as const;

export type DuplicateStrictness = keyof typeof DUPLICATE_STRICTNESS_LEVELS;

/** UI-Default: ``'normal'``. */
export const DUPLICATE_STRICTNESS_DEFAULT: DuplicateStrictness = 'normal';

/** Stabile Reihenfolge der Stufen für den UI-Slider/Popover —
 * unabhängig von ``Object.keys``-Reihenfolge. */
export const DUPLICATE_STRICTNESS_ORDER: readonly DuplicateStrictness[] = [
  'strict',
  'normal',
  'loose',
] as const;

/** Deutsche Labels für das Popover. */
export const STRICTNESS_LABELS: Record<DuplicateStrictness, string> = {
  strict: 'Streng',
  normal: 'Normal',
  loose: 'Locker',
};

/** Mapped eine UI-Stufe auf den API-``hamming_threshold``-Int. */
export function strictnessToHamming(s: DuplicateStrictness): number {
  return DUPLICATE_STRICTNESS_LEVELS[s];
}
