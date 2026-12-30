// Tests für die Roh-Metadaten-Formatierer.

import { describe, expect, it } from 'vitest';

import {
  formatFileSize,
  formatImageFormat,
  formatImageFormatFromMime,
} from '../format_file_meta';

describe('formatFileSize', () => {
  it('zeigt ganze Bytes unter 1 kB', () => {
    expect(formatFileSize(0)).toBe('0 B');
    expect(formatFileSize(512)).toBe('512 B');
    expect(formatFileSize(1023)).toBe('1023 B');
  });

  it('zeigt kB mit einer Nachkommastelle', () => {
    expect(formatFileSize(1024)).toBe('1.0 kB');
    expect(formatFileSize(1536)).toBe('1.5 kB');
  });

  it('zeigt MB ab 1024 kB', () => {
    expect(formatFileSize(1024 * 1024)).toBe('1.0 MB');
    expect(formatFileSize(3 * 1024 * 1024 + 512 * 1024)).toBe('3.5 MB');
  });

  it('faellt bei ungueltigen Eingaben auf 0 B zurueck', () => {
    expect(formatFileSize(-5)).toBe('0 B');
    expect(formatFileSize(Number.NaN)).toBe('0 B');
  });
});

describe('formatImageFormat', () => {
  it('liefert die Endung in Grossbuchstaben', () => {
    expect(formatImageFormat('marmor_60x60.png')).toBe('PNG');
    expect(formatImageFormat('holz.JPG')).toBe('JPG');
    expect(formatImageFormat('stoff.tiff')).toBe('TIFF');
  });

  it('nutzt die letzte Endung bei mehreren Punkten', () => {
    expect(formatImageFormat('a.b.webp')).toBe('WEBP');
  });

  it('liefert null ohne erkennbare Endung', () => {
    expect(formatImageFormat('ohnepunkt')).toBeNull();
    expect(formatImageFormat('endetmitpunkt.')).toBeNull();
  });
});

describe('formatImageFormatFromMime', () => {
  it('mappt gaengige Bild-MIME-Typen auf Labels', () => {
    expect(formatImageFormatFromMime('image/png')).toBe('PNG');
    expect(formatImageFormatFromMime('image/jpeg')).toBe('JPG');
    expect(formatImageFormatFromMime('image/tiff')).toBe('TIFF');
    expect(formatImageFormatFromMime('image/webp')).toBe('WEBP');
  });

  it('strippt MIME-Suffixe wie +xml', () => {
    expect(formatImageFormatFromMime('image/svg+xml')).toBe('SVG');
  });

  it('liefert null fuer Nicht-Bild- oder leere MIME-Typen', () => {
    expect(formatImageFormatFromMime('application/json')).toBeNull();
    expect(formatImageFormatFromMime('image/')).toBeNull();
    expect(formatImageFormatFromMime('')).toBeNull();
  });
});
