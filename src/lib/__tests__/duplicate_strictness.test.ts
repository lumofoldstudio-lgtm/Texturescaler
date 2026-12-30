// Tests für das Strictness-Mapping.

import { describe, expect, it } from 'vitest';

import {
  DUPLICATE_STRICTNESS_DEFAULT,
  DUPLICATE_STRICTNESS_LEVELS,
  DUPLICATE_STRICTNESS_ORDER,
  STRICTNESS_LABELS,
  strictnessToHamming,
} from '../duplicate_strictness';

describe('DUPLICATE_STRICTNESS_LEVELS', () => {
  it('mappt die drei Stufen auf die Hamming-Werte', () => {
    expect(DUPLICATE_STRICTNESS_LEVELS.strict).toBe(3);
    expect(DUPLICATE_STRICTNESS_LEVELS.normal).toBe(5);
    expect(DUPLICATE_STRICTNESS_LEVELS.loose).toBe(10);
  });
});

describe('DUPLICATE_STRICTNESS_DEFAULT', () => {
  it('ist ``normal``', () => {
    expect(DUPLICATE_STRICTNESS_DEFAULT).toBe('normal');
  });
});

describe('DUPLICATE_STRICTNESS_ORDER', () => {
  it('haelt die drei Stufen in aufsteigender Strenge-Reihenfolge', () => {
    expect(DUPLICATE_STRICTNESS_ORDER).toEqual(['strict', 'normal', 'loose']);
  });

  it('Hamming-Werte wachsen ueber die Order', () => {
    const values = DUPLICATE_STRICTNESS_ORDER.map(strictnessToHamming);
    expect(values).toEqual([3, 5, 10]);
    for (let i = 1; i < values.length; i += 1) {
      expect(values[i]!).toBeGreaterThan(values[i - 1]!);
    }
  });
});

describe('STRICTNESS_LABELS', () => {
  it('hat deutsche Labels fuer alle drei Stufen', () => {
    expect(STRICTNESS_LABELS.strict).toBe('Streng');
    expect(STRICTNESS_LABELS.normal).toBe('Normal');
    expect(STRICTNESS_LABELS.loose).toBe('Locker');
  });
});

describe('strictnessToHamming', () => {
  it('mappt jede Stufe konsistent auf den Tabellen-Wert', () => {
    expect(strictnessToHamming('strict')).toBe(DUPLICATE_STRICTNESS_LEVELS.strict);
    expect(strictnessToHamming('normal')).toBe(DUPLICATE_STRICTNESS_LEVELS.normal);
    expect(strictnessToHamming('loose')).toBe(DUPLICATE_STRICTNESS_LEVELS.loose);
  });
});
