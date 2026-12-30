import { afterEach, describe, expect, it, vi } from 'vitest';

import { fetchPngSize, parsePngSize } from '../original_info';

function pngHeader(w: number, h: number): ArrayBuffer {
  const bytes = new Uint8Array(24);
  bytes.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
  new DataView(bytes.buffer).setUint32(16, w);
  new DataView(bytes.buffer).setUint32(20, h);
  return bytes.buffer;
}

afterEach(() => vi.unstubAllGlobals());

describe('parsePngSize', () => {
  it('liest Breite und Höhe', () => {
    expect(parsePngSize(pngHeader(42520, 9449))).toEqual({ w: 42520, h: 9449 });
  });

  it('liefert null bei zu kurzen oder fremden Daten', () => {
    expect(parsePngSize(new ArrayBuffer(10))).toBeNull();
    expect(parsePngSize(new ArrayBuffer(24))).toBeNull();
  });
});

describe('fetchPngSize', () => {
  it('liest den Körper nicht, wenn der Server das ganze Bild schickt', async () => {
    const arrayBuffer = vi.fn();
    vi.stubGlobal('fetch', vi.fn(() => Promise.resolve({ status: 200, arrayBuffer })));
    expect(await fetchPngSize('http://x/a.png', new AbortController().signal)).toBeNull();
    expect(arrayBuffer).not.toHaveBeenCalled();
  });
});
