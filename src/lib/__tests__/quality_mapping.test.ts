// Tests für Variation-Mapping.
//
// Was wir hier festzurren:
// 1. Endpunkte (0 / 50 / 100) liegen genau auf der Tabelle.
// 2. Clamp auf [0, 100] (User-Eingabe außerhalb passiert nicht im
//    Slider, aber die Funktion ist pur und darf trotzdem nicht
//    klamotten lassen).
// 3. Monotonie: größere Variation -> größere tolerance UND
//    groessere/gleiche num_candidates auf einer Stichprobe.

import { describe, expect, it } from 'vitest';

import { variationToParams } from '../quality_mapping';

describe('variationToParams', () => {
  it('liefert 0/10 am unteren Anker', () => {
    expect(variationToParams(0)).toEqual({ tolerance: 0, num_candidates: 10 });
  });

  it('liefert 0.4/200 am oberen Anker', () => {
    expect(variationToParams(100)).toEqual({ tolerance: 0.4, num_candidates: 200 });
  });

  it('liefert 0.2/105 bei v=50 (Mitte)', () => {
    const result = variationToParams(50);
    expect(result.tolerance).toBeCloseTo(0.2, 10);
    expect(result.num_candidates).toBe(105);
  });

  it('rundet num_candidates auf Integer', () => {
    const result = variationToParams(37);
    expect(Number.isInteger(result.num_candidates)).toBe(true);
  });

  it('clampt v<0 auf 0', () => {
    expect(variationToParams(-25)).toEqual({ tolerance: 0, num_candidates: 10 });
  });

  it('clampt v>100 auf 100', () => {
    expect(variationToParams(150)).toEqual({ tolerance: 0.4, num_candidates: 200 });
  });

  it('ist monoton steigend in tolerance UND num_candidates', () => {
    const samples = [0, 10, 25, 50, 75, 90, 100];
    const results = samples.map(variationToParams);
    for (let i = 1; i < results.length; i++) {
      const prev = results[i - 1]!;
      const curr = results[i]!;
      expect(curr.tolerance).toBeGreaterThanOrEqual(prev.tolerance);
      expect(curr.num_candidates).toBeGreaterThanOrEqual(prev.num_candidates);
    }
  });
});
