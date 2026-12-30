// Eine verspätete Antwort darf den Stand einer neueren Auswahl nicht
// überschreiben — in allen drei Werkzeugen, die ein Komposit erzeugen.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

const post = vi.hoisted(() => vi.fn());
vi.mock('../../api/client', () => ({
  api: async () => ({ POST: post }),
  resolveServerUrl: async (path: string) => `http://test.local${path}`,
}));

import { useComposerStore } from '../../state/composerStore';
import { useTilesQStore } from '../../state/tilesQStore';
import { useTilesStore } from '../../state/tilesStore';
import { ComposerToolbar } from '../composer/ComposerToolbar';
import { TilesGridToolbar } from '../tiles/TilesGridToolbar';
import { TilesQGridToolbar } from '../tilesQ/TilesQGridToolbar';

const VIEWPORT = { w: 800, h: 600 };

function sample(name: string) {
  return {
    file: new File([new Uint8Array([0])], `${name}.png`, { type: 'image/png' }),
    width: 2000,
    height: 1500,
    objectUrl: `blob:sample-${name}`,
  };
}

const RESPONSE = { master_id: 'a', master_url: '/m/a', grid: [], crop_rect: {} };

const TOOLS = [
  {
    name: 'Kacheln (Q)',
    store: useTilesQStore,
    result: () => useTilesQStore.getState().currentComposition,
    button: /^KACHEL VERBINDEN$/i,
    element: <TilesQGridToolbar viewport={VIEWPORT} />,
  },
  {
    name: 'Kacheln (KI)',
    store: useTilesStore,
    result: () => useTilesStore.getState().currentComposition,
    button: /^KACHEL VERBINDEN/i,
    element: <TilesGridToolbar viewport={VIEWPORT} />,
  },
  {
    name: 'Composer',
    store: useComposerStore,
    result: () => useComposerStore.getState().currentMaster,
    button: /^NAHTLOS MACHEN$/i,
    element: <ComposerToolbar viewport={VIEWPORT} />,
  },
];

const revoke = vi.fn();
let created = 0;

beforeEach(() => {
  created = 0;
  revoke.mockReset();
  post.mockReset();
  // jsdom kennt beide Funktionen nicht.
  Object.assign(URL, {
    createObjectURL: () => `blob:preview-${++created}`,
    revokeObjectURL: revoke,
  });
  vi.stubGlobal('fetch', vi.fn(async () => new Response('png')));
});

afterEach(() => {
  cleanup();
  for (const tool of TOOLS) tool.store.getState().reset();
  Reflect.deleteProperty(URL, 'createObjectURL');
  Reflect.deleteProperty(URL, 'revokeObjectURL');
  vi.unstubAllGlobals();
});

describe.each(TOOLS)('$name', ({ store, result, button, element }) => {
  async function startRun() {
    let resolve!: (value: unknown) => void;
    let reject!: (reason: unknown) => void;
    post.mockImplementationOnce(
      () =>
        new Promise((res, rej) => {
          resolve = res;
          reject = rej;
        }),
    );
    const before = post.mock.calls.length;
    fireEvent.click(screen.getByRole('button', { name: button }));
    await waitFor(() => expect(post.mock.calls.length).toBe(before + 1));
    return {
      answer: () => resolve({ data: RESPONSE, response: new Response() }),
      fail: () => reject(new Error('A kaputt')),
    };
  }

  it('Antwort A nach Auswahl B wird verworfen und ihre Blob-URL freigegeben', async () => {
    act(() => store.getState().setSample(sample('A')));
    render(element);
    const runA = await startRun();
    act(() => store.getState().setSample(sample('B')));

    await act(async () => runA.answer());
    await waitFor(() => expect(revoke).toHaveBeenCalledWith('blob:preview-1'));
    expect(result()).toBeNull();
    expect(store.getState().composeStatus.kind).toBe('idle');
    expect(store.getState().step).toBe('crop');
  });

  it('A stört den laufenden Auftrag B nicht, weder mit Ergebnis noch mit Fehler', async () => {
    act(() => store.getState().setSample(sample('A')));
    render(element);
    const runA = await startRun();
    act(() => store.getState().setSample(sample('B')));
    const runB = await startRun();

    await act(async () => runA.fail());
    expect(store.getState().composeStatus.kind).toBe('running');
    await act(async () => runB.answer());
    await waitFor(() => expect(result()?.previewObjectUrl).toBe('blob:preview-1'));
    expect(revoke).not.toHaveBeenCalledWith('blob:preview-1');
  });
});
