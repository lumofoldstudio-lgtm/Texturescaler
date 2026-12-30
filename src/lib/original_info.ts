// Maße und Dateigröße des Original-PNG, ohne das ganze Bild zu laden.
//
// Die Vorschau ist ein verkleinertes JPEG. Breite und Höhe des Originals
// stehen in den ersten 24 Bytes der PNG-Datei (IHDR), die Dateigröße im
// ``Content-Length`` der HEAD-Antwort.

import type { Size } from './preview_transform';

const PNG_HEADER_BYTES = 24;
const PNG_SIGNATURE = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];

/** Liest Breite und Höhe aus dem PNG-Kopf, ``null`` bei anderen Daten. */
export function parsePngSize(buffer: ArrayBuffer): Size | null {
  if (buffer.byteLength < PNG_HEADER_BYTES) return null;
  const view = new DataView(buffer);
  if (PNG_SIGNATURE.some((byte, i) => view.getUint8(i) !== byte)) return null;
  const w = view.getUint32(16);
  const h = view.getUint32(20);
  return w > 0 && h > 0 ? { w, h } : null;
}

export async function fetchPngSize(url: string, signal: AbortSignal): Promise<Size | null> {
  const res = await fetch(url, {
    headers: { Range: `bytes=0-${PNG_HEADER_BYTES - 1}` },
    signal,
  });
  // Nur 206: Bei 200 käme das ganze Bild, das sind schnell hunderte MB.
  if (res.status !== 206) return null;
  return parsePngSize(await res.arrayBuffer());
}

export async function fetchByteSize(url: string, signal: AbortSignal): Promise<number | null> {
  const res = await fetch(url, { method: 'HEAD', signal });
  if (!res.ok) return null;
  const bytes = Number.parseInt(res.headers.get('Content-Length') ?? '', 10);
  return Number.isFinite(bytes) && bytes > 0 ? bytes : null;
}
