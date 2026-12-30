// Mapping Hamming → Match-%-Badge.
//
// pHash hat ``PHASH_HASH_SIZE=8`` → 64 bit. Eine Distanz ``d`` in ``[0, 64]`` wird linear auf
// ``[100, 0]`` % gespiegelt:
//
//   pct = round(100 * (1 - d / hashBits))
//
// Damit trägt der Zentroid eines Clusters ``100 %`` (Hamming 0 zu sich
// selbst), und ein Mitglied an der Schwelle ``hamming_threshold=5``
// landet bei ``round(100 * (1 - 5/64)) = 92`` — der Anwender sieht
// sofort, wie eng der Cluster geschnürt ist.
//
// Reicht der Default ``64``.
//
// Import-Regel: ``lib → lib``. Pure Funktion, keine Imports.

/** Mapped eine Hamming-Distanz auf einen ganzzahligen %-Wert in ``[0, 100]``.
 *
 * Wirft ``Error``, wenn ``hamming`` außerhalb ``[0, hashBits]`` liegt —
 * Backend liefert nur Werte in dieser Range; ein Aufrufer mit
 * ``-1``/``hashBits+1`` hat einen Programmierfehler. */
export function mapHammingToScorePct(
  hamming: number,
  hashBits: number = 64,
): number {
  if (hamming < 0 || hamming > hashBits) {
    throw new Error(`Hamming ${hamming} außerhalb [0, ${hashBits}]`);
  }
  return Math.round(100 * (1 - hamming / hashBits));
}
