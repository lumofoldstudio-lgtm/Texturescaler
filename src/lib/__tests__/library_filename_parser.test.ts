// Tests für den TS-Re-Implementation des cm-Filename-Parsers in der Library-Schicht.
//
// Fixtures sind 1:1 dieselben wie in
// ``src/lib/__tests__/filename_pattern.test.ts`` und
// ``backend/tests/test_batch_pattern.py``. Die Aliasie-Funktion liefert
// hier ein ``{w, h}``-Objekt statt eines Tupels — der Test prüft den
// Konvertierungs-Pfad explizit.

import { describe, expect, it } from 'vitest';

import { parseFilenameDimensions } from '../library_filename_parser';

describe('parseFilenameDimensions — akzeptierte Filenames (parität zum Backend)', () => {
  it.each<[string, { w: number; h: number }]>([
    ['marmor_60x60.png', { w: 60, h: 60 }],
    ['marble_60.5x60.5.jpg', { w: 60.5, h: 60.5 }],
    ['60x60_stone.tif', { w: 60, h: 60 }],
    ['marmor_60×60cm.png', { w: 60, h: 60 }],
    ['Marble_100X200.png', { w: 100, h: 200 }],
    ['foo 30 x 40 bar.webp', { w: 30, h: 40 }],
    ['60x60_4096x4096.png', { w: 60, h: 60 }],
    ['plate_80x360.png', { w: 80, h: 360 }],
  ])('„%s" → %j', (filename, expected) => {
    expect(parseFilenameDimensions(filename)).toEqual(expected);
  });
});

describe('parseFilenameDimensions — abgelehnte Filenames', () => {
  it.each([
    'marmor.png',
    'marmor_60_60.png',
    '0x0_strange.png',
    '10x0_bad.png',
    '0x60_bad.png',
    'stone_60.png',
  ])('„%s" → null', (filename) => {
    expect(parseFilenameDimensions(filename)).toBeNull();
  });

  it('leerer String → null', () => {
    expect(parseFilenameDimensions('')).toBeNull();
  });
});

describe('parseFilenameDimensions — Edge-Cases mit Pfad/Extension', () => {
  it('Doppel-Extensions: der Stem behaelt alles bis zum letzten Punkt', () => {
    // ``backup.60x60.png`` → Stem ``backup.60x60`` → erstes WxH-Paar.
    expect(parseFilenameDimensions('backup.60x60.png')).toEqual({ w: 60, h: 60 });
  });

  it('Datei ohne Extension wird auch erkannt', () => {
    expect(parseFilenameDimensions('marmor_30x30')).toEqual({ w: 30, h: 30 });
  });
});
