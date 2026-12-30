// Tests für den Seed-Generator.

import { describe, expect, it } from 'vitest';

import { SEED_MAX, SEED_MIN, nextSeed } from '../seed';

describe('nextSeed', () => {
  it('liefert Ganzzahlen im erlaubten Bereich', () => {
    for (let i = 0; i < 100; i += 1) {
      const v = nextSeed();
      expect(Number.isInteger(v)).toBe(true);
      expect(v).toBeGreaterThanOrEqual(SEED_MIN);
      expect(v).toBeLessThanOrEqual(SEED_MAX);
    }
  });

  it('produziert nicht durchgehend identische Werte', () => {
    // 100 Paare; Wahrscheinlichkeit dass *alle* Paare identisch sind
    // liegt bei 1 / SEED_MAX^99 — praktisch null.
    const values = Array.from({ length: 100 }, () => nextSeed());
    const unique = new Set(values);
    expect(unique.size).toBeGreaterThan(1);
  });

  it('SEED_MIN/SEED_MAX entsprechen dem erlaubten Wertebereich', () => {
    expect(SEED_MIN).toBe(0);
    expect(SEED_MAX).toBe(2_147_483_647);
  });
});
