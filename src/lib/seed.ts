// Seed-Generator für den Reroll-Pfad.
//
// Pure-Modul ohne State und ohne Imports. Wird vom Reroll-Handler in AppShell und (perspektivisch)
// vom Würfel-Button in SeedField gemeinsam genutzt; letzterer lebt heute noch mit einem
// inline-``Math.random()`` und wird in einer späteren Aufräumrunde auf ``nextSeed()`` umgezogen.
//
// Wertebereich: ganze Zahlen in ``[SEED_MIN, SEED_MAX]``. Die Obergrenze ist ``2^31 - 1`` — passt
// in einen Python-Int und in den signed-32-Bit-Wertebereich vieler PRNG-Implementierungen.

export const SEED_MIN = 0;
export const SEED_MAX = 2_147_483_647;

/**
 * Liefert eine neue, zufällige Seed-Ganzzahl im Bereich
 * ``[SEED_MIN, SEED_MAX]`` (inklusive beider Grenzen).
 *
 * ``Math.random()`` liefert ``[0, 1)``; nach Multiplikation mit
 * ``SEED_MAX - SEED_MIN + 1`` und ``Math.floor`` ergibt sich genau
 * der gewünschte ganzzahlige Bereich.
 */
export function nextSeed(): number {
  return Math.floor(Math.random() * (SEED_MAX - SEED_MIN + 1)) + SEED_MIN;
}
