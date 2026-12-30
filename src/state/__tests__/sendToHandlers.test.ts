// Tests für die Prep-HTTP-Helfer (``postPrep``). Die früheren Send-To-
// („Weiterverarbeiten")-Pipeline-Tests wurden mit der Funktion entfernt.

import { describe, expect, it, vi } from 'vitest';

import { postPrep } from '../sendToHandlers';

describe('postPrep', () => {
  // Source_path reist statt des Blobs mit; fill_voids landet im params-JSON.
  it('mit sourcePath schickt source_path und KEINEN source-Blob', async () => {
    const fetchSpy = vi.fn(
      async () => new Response(new Blob([new Uint8Array([1])]), { status: 200 }),
    );
    const origFetch = globalThis.fetch;
    globalThis.fetch = fetchSpy as never;
    try {
      await postPrep(
        null,
        'dekor.png',
        { rotate_deg: 6, fill_voids: 'lama' },
        undefined,
        '/lib/dekor.png',
      );
      expect(fetchSpy).toHaveBeenCalledTimes(1);
      const callArgs = fetchSpy.mock.calls[0] as unknown as [
        string,
        { body: FormData },
      ];
      const body = callArgs[1].body;
      expect(body.get('source_path')).toBe('/lib/dekor.png');
      // Kein Thumbnail-/Blob-Upload im FormData.
      expect(body.get('source')).toBeNull();
      const parsed = JSON.parse(body.get('params') as string) as {
        rotate_deg: number;
        fill_voids: string;
      };
      expect(parsed.rotate_deg).toBe(6);
      expect(parsed.fill_voids).toBe('lama');
    } finally {
      globalThis.fetch = origFetch;
    }
  });

  it('ohne Blob und ohne sourcePath wirft', async () => {
    await expect(
      postPrep(null, 'x.png', { rotate_deg: 5, fill_voids: 'reflect' }),
    ).rejects.toThrow(/sourceBlob oder sourcePath/);
  });
});
