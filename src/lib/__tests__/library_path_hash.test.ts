// Tests für den SHA-256-Pfad-Hash.

import { describe, expect, it } from 'vitest';

import { pathHash } from '../library_path_hash';

describe('pathHash', () => {
  it('SHA-256 von "abc" — bekannter Test-Vektor', async () => {
    // Test-Vektor aus FIPS 180-2: SHA-256("abc") =
    //   ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad
    const hex = await pathHash('abc');
    expect(hex).toBe(
      'ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad',
    );
  });

  it('Pfad-Hashes sind 64 Hex-Zeichen lang', async () => {
    const hex = await pathHash('C:/Texturen/marmor.png');
    expect(hex).toHaveLength(64);
    expect(hex).toMatch(/^[0-9a-f]{64}$/);
  });

  it('Gleicher Pfad → gleicher Hash (Determinismus)', async () => {
    const a = await pathHash('/home/tom/library/holz_60x60.jpg');
    const b = await pathHash('/home/tom/library/holz_60x60.jpg');
    expect(a).toBe(b);
  });

  it('Verschiedene Pfade → verschiedene Hashes', async () => {
    const a = await pathHash('/home/tom/a.png');
    const b = await pathHash('/home/tom/b.png');
    expect(a).not.toBe(b);
  });
});
