// Tests für den TS-Regex-Port.
//
// Fixtures sind synchron zu ``backend/tests/test_batch_pattern.py``;
// wenn die hier divergieren, brechen die Backend-Tests, sobald jemand
// die Python-Variante anpasst (oder andersrum). Drift-Schutz ohne
// Cross-Sprach-Tool.

import { describe, expect, it } from 'vitest';

import {
  parseDimensionsFromStem,
  stemFromFilename,
} from '../filename_pattern';

describe('parseDimensionsFromStem — akzeptierte Stems (parität zum Backend)', () => {
  it.each<[string, [number, number]]>([
    ['marmor_60x60', [60, 60]],
    ['marble_60.5x60.5', [60.5, 60.5]],
    ['60x60_stone', [60, 60]],
    // Unicode-× als Trenner.
    ['marmor_60×60cm', [60, 60]],
    // Case-insensitiv für ASCII-X.
    ['Marble_100X200', [100, 200]],
    // Whitespaces drumherum sind erlaubt.
    ['foo 30 x 40 bar', [30, 40]],
    // Erste Zahlenpaarung gewinnt: ``60x60_4096x4096`` ist Quell-Größe.
    ['60x60_4096x4096', [60, 60]],
    // Asymmetrische Maße werden korrekt zugeordnet.
    ['plate_80x360', [80, 360]],
  ])('„%s" → %j', (stem, expected) => {
    expect(parseDimensionsFromStem(stem)).toEqual(expected);
  });
});

describe('parseDimensionsFromStem — abgelehnte Stems (parität zum Backend)', () => {
  it.each([
    // Kein Trenner.
    'marmor',
    // Underscore-Trenner ist bewusst nicht akzeptiert
    // (sonst „texture_60_4096" als false positive).
    'marmor_60_60',
    // W oder H = 0 — Fallback statt Crash.
    '0x0_strange',
    '10x0_bad',
    '0x60_bad',
    // Nur ein Wert, kein Trenner.
    'stone_60',
  ])('„%s" → null', (stem) => {
    expect(parseDimensionsFromStem(stem)).toBeNull();
  });

  it('leerer Stem → null', () => {
    expect(parseDimensionsFromStem('')).toBeNull();
  });
});

describe('parseDimensionsFromStem — Dezimalwerte', () => {
  it('Dezimal-Maße ohne Vorzeichen-Drift', () => {
    expect(parseDimensionsFromStem('marble_60.5x120.25')).toEqual([
      60.5, 120.25,
    ]);
  });
});

describe('stemFromFilename', () => {
  it.each<[string, string]>([
    ['marmor_60x60.png', 'marmor_60x60'],
    ['nested.name_60x60.jpeg', 'nested.name_60x60'],
    ['noext', 'noext'],
    // Führender Punkt darf nicht zur leeren Stem werden.
    ['.gitignore', '.gitignore'],
  ])('„%s" → „%s"', (filename, expected) => {
    expect(stemFromFilename(filename)).toBe(expected);
  });
});
