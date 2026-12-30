// Variation-Slider-Mapping.
//
// UI-Konzept „Variation 0..100" wird auf zwei Backend-Felder
// ``tolerance`` und ``num_candidates`` aufgelöst. Backend-Schema
// (``backend/api/schemas/generate.py``) sieht beide Felder weiterhin
// einzeln — das Mapping ist reine Frontend-Ergonomie.
//
// Ankerpunkte (Tabelle): v=0 → tolerance=0.0, num_candidates=10 v=50 → tolerance=0.1,
//   num_candidates~=105 (Default-naher Bereich) v=100 → tolerance=0.4, num_candidates=200
//
// Linear in beiden Achsen; num_candidates wird auf Integer gerundet.

export interface VariationParams {
  tolerance: number;
  num_candidates: number;
}

const TOLERANCE_MAX = 0.4;
const NUM_CANDIDATES_MIN = 10;
const NUM_CANDIDATES_MAX = 200;

export function variationToParams(variation: number): VariationParams {
  const v = Math.max(0, Math.min(100, variation));
  const ratio = v / 100;
  const tolerance = ratio * TOLERANCE_MAX;
  const num_candidates = Math.round(
    NUM_CANDIDATES_MIN + ratio * (NUM_CANDIDATES_MAX - NUM_CANDIDATES_MIN),
  );
  return { tolerance, num_candidates };
}
