// Web-Crypto-SHA-256 für absolute Pfade.
//
// Wird im ``libraryStore`` einmalig pro Eintrag beim ``openFolder``-Aufruf berechnet und
// gespeichert.
//
// Async, weil ``crypto.subtle.digest`` ein ``Promise<ArrayBuffer>``
// liefert. Im Test-/Node-Umfeld (jsdom) ist ``globalThis.crypto.subtle``
// als ``webcrypto`` über Node 20+ verfügbar — kein Polyfill nötig.
//
// Import-Regel: ``lib → lib``.

/** Berechnet den SHA-256-Hex-Digest eines absoluten Pfads (UTF-8). */
export async function pathHash(absolutePath: string): Promise<string> {
  const encoded = new TextEncoder().encode(absolutePath);
  const buffer = await crypto.subtle.digest('SHA-256', encoded);
  return Array.from(new Uint8Array(buffer))
    .map((b) => b.toString(16).padStart(2, '0'))
    .join('');
}
