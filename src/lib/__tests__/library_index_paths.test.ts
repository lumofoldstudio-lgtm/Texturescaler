// Tests für das Index-Pfad-Mapping.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { LibraryEntry } from '../libraryTypes';
import {
  indexedPathToAbsolute,
  indexedPathsToAbsolutes,
} from '../library_index_paths';

function makeEntry(relative: string, absolute: string): LibraryEntry {
  return {
    absolute_path: absolute,
    relative_path: relative,
    filename: relative.split('/').pop() ?? relative,
    bytes: 1024,
    mtime: 1700000000,
    ctime: 1700000000,
    parsed_cm: null,
    status: 'ok',
  };
}

describe('indexedPathToAbsolute', () => {
  const entries: LibraryEntry[] = [
    makeEntry('eiche_60x60.png', '/lib/eiche_60x60.png'),
    makeEntry('subdir/marmor_90x90.png', '/lib/subdir/marmor_90x90.png'),
  ];

  it('liefert absolute_path fuer bekannten relative_path', () => {
    expect(indexedPathToAbsolute('eiche_60x60.png', entries)).toBe('/lib/eiche_60x60.png');
    expect(indexedPathToAbsolute('subdir/marmor_90x90.png', entries)).toBe(
      '/lib/subdir/marmor_90x90.png',
    );
  });

  it('liefert null fuer unbekannten Pfad', () => {
    expect(indexedPathToAbsolute('missing.png', entries)).toBeNull();
  });

  it('liefert null bei leerer Eintraege-Liste', () => {
    expect(indexedPathToAbsolute('eiche_60x60.png', [])).toBeNull();
  });
});

describe('indexedPathsToAbsolutes', () => {
  const entries: LibraryEntry[] = [
    makeEntry('a.png', '/lib/a.png'),
    makeEntry('b.png', '/lib/b.png'),
    makeEntry('c.png', '/lib/c.png'),
  ];

  let consoleWarnSpy: ReturnType<typeof vi.spyOn>;

  beforeEach(() => {
    consoleWarnSpy = vi.spyOn(console, 'warn').mockImplementation(() => {});
  });

  afterEach(() => {
    consoleWarnSpy.mockRestore();
  });

  it('liefert alle Pfade in Input-Reihenfolge wenn alle existieren', () => {
    const result = indexedPathsToAbsolutes(['b.png', 'a.png', 'c.png'], entries);
    expect(result).toEqual(['/lib/b.png', '/lib/a.png', '/lib/c.png']);
    expect(consoleWarnSpy).not.toHaveBeenCalled();
  });

  it('ueberspringt unbekannte Pfade und logged Anzahl als Warning', () => {
    const result = indexedPathsToAbsolutes(['a.png', 'missing.png', 'c.png'], entries);
    expect(result).toEqual(['/lib/a.png', '/lib/c.png']);
    expect(consoleWarnSpy).toHaveBeenCalledTimes(1);
    expect(consoleWarnSpy.mock.calls[0]?.[0]).toMatch(/1 Index-Pfad/);
  });

  it('mehrere Drops landen in genau einem Warning', () => {
    const result = indexedPathsToAbsolutes(['x.png', 'y.png', 'z.png'], entries);
    expect(result).toEqual([]);
    expect(consoleWarnSpy).toHaveBeenCalledTimes(1);
    expect(consoleWarnSpy.mock.calls[0]?.[0]).toMatch(/3 Index-Pfad/);
  });

  it('leerer Input liefert leere Liste, kein Warning', () => {
    const result = indexedPathsToAbsolutes([], entries);
    expect(result).toEqual([]);
    expect(consoleWarnSpy).not.toHaveBeenCalled();
  });
});
