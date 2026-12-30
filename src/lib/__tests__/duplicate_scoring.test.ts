// Tests für das Hamming-→-%-Mapping.

import { describe, expect, it } from 'vitest';

import { mapHammingToScorePct } from '../duplicate_scoring';

describe('mapHammingToScorePct', () => {
  it('Hamming 0 → 100 % (Zentroid)', () => {
    expect(mapHammingToScorePct(0)).toBe(100);
  });

  it('Hamming 64 → 0 % (maximaler Abstand)', () => {
    expect(mapHammingToScorePct(64)).toBe(0);
  });

  it('Hamming 32 → 50 % (Mitte)', () => {
    expect(mapHammingToScorePct(32)).toBe(50);
  });

  it('Hamming 5 (Strictness Normal) → 92 %', () => {
    expect(mapHammingToScorePct(5)).toBe(92);
  });

  it('Hamming 3 (Strictness Streng) → 95 %', () => {
    expect(mapHammingToScorePct(3)).toBe(95);
  });

  it('Hamming 10 (Strictness Locker) → 84 %', () => {
    expect(mapHammingToScorePct(10)).toBe(84);
  });

  it('hashBits=256 erweitert die Skala (Hashsize-Upgrade)', () => {
    expect(mapHammingToScorePct(0, 256)).toBe(100);
    expect(mapHammingToScorePct(256, 256)).toBe(0);
    expect(mapHammingToScorePct(128, 256)).toBe(50);
  });

  it('wirft bei Hamming < 0', () => {
    expect(() => mapHammingToScorePct(-1)).toThrow(/außerhalb/);
  });

  it('wirft bei Hamming > hashBits', () => {
    expect(() => mapHammingToScorePct(65)).toThrow(/außerhalb/);
    expect(() => mapHammingToScorePct(257, 256)).toThrow(/außerhalb/);
  });
});
