// Unit-Tests für den Job+WebSocket-Füll-Render.
//
// Mockt ``../../api/client`` (serverFetch, resolveServerUrl, openProgressSocket) und einen
// Fake-WebSocket, sodass der komplette Flow ohne echtes Backend läuft:
// POST /prep-fill → Progress-Frames → done-Frame → Result-Download.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import type { PrepOperations } from '../../lib/libraryTypes';

const wsHolder = vi.hoisted(() => ({ ws: null as FakeWebSocket | null }));

vi.mock('../../api/client', () => ({
  resolveServerUrl: vi.fn(async (path: string) => `http://test.local${path}`),
  serverFetch: vi.fn(async (path: string, init?: RequestInit) =>
    fetch(`http://test.local${path}`, init),
  ),
  openProgressSocket: vi.fn(async () => wsHolder.ws),
}));

import { runPrepFillJob } from '../prepFillJob';

/** Fake-WebSocket: queued Frames, die beim Setzen von ``onmessage`` ausgespielt
 *  werden (der Aufrufer setzt ``onmessage`` erst nach mehreren ``await``s). */
class FakeWebSocket {
  private _onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  sent: string[] = [];
  closed = false;
  private queued: string[] = [];

  set onmessage(fn: ((e: { data: string }) => void) | null) {
    this._onmessage = fn;
    if (fn !== null) {
      const pending = this.queued;
      this.queued = [];
      for (const data of pending) fn({ data });
    }
  }

  get onmessage(): ((e: { data: string }) => void) | null {
    return this._onmessage;
  }

  send(data: string): void {
    this.sent.push(data);
  }

  close(): void {
    this.closed = true;
  }

  /** Test-Helfer: ein Server-Frame zustellen (oder queuen, bis onmessage da ist). */
  emit(frame: object): void {
    const data = JSON.stringify(frame);
    if (this._onmessage !== null) this._onmessage({ data });
    else this.queued.push(data);
  }
}

const OPS: PrepOperations = {
  rotate_deg: 6,
  fill_voids: 'quilting',
  rotate_quarter: 0,
  flip_h: false,
  flip_v: false,
  crop: null,
};

const START_BODY = {
  job_id: 'job1',
  websocket_url: '/api/v1/progress/job1',
  download_url: '/api/v1/download/job1',
  preview_url: '/api/v1/preview/job1',
};

let origFetch: typeof globalThis.fetch;

beforeEach(() => {
  origFetch = globalThis.fetch;
  wsHolder.ws = new FakeWebSocket();
});

afterEach(() => {
  globalThis.fetch = origFetch;
  vi.clearAllMocks();
});

describe('runPrepFillJob', () => {
  it('POST /prep-fill → Progress weiterreichen → done → Result-Blob', async () => {
    const resultBlob = new Blob([new Uint8Array([9, 9, 9])], { type: 'image/png' });
    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce({ ok: true, json: async () => START_BODY })
      .mockResolvedValueOnce({ ok: true, blob: async () => resultBlob });
    globalThis.fetch = fetchSpy as never;

    const progress: Array<[number, number]> = [];
    const promise = runPrepFillJob({
      sourceBlob: null,
      sourceFilename: 'marmor.png',
      ops: OPS,
      sourcePath: '/lib/marmor.png',
      onProgress: (current, total) => progress.push([current, total]),
    });

    // Frames vorab queuen — sie spielen ab, sobald runPrepFillJob ``onmessage``
    // setzt (nach POST + openProgressSocket).
    const ws = wsHolder.ws!;
    ws.emit({ type: 'progress', current: 2, total: 5, phase: 'quilting-fill' });
    ws.emit({ type: 'progress', current: 5, total: 5, phase: 'quilting-fill' });
    ws.emit({
      type: 'done',
      preview_url: '/api/v1/preview/job1',
      result_url: '/api/v1/download/job1',
    });

    const blob = await promise;
    expect(blob).toBe(resultBlob);
    expect(progress).toEqual([
      [2, 5],
      [5, 5],
    ]);
    // Erster fetch: POST /prep-fill mit source_path im FormData.
    const [postUrl, postInit] = fetchSpy.mock.calls[0] as [string, RequestInit];
    expect(postUrl).toBe('http://test.local/api/v1/prep-fill');
    expect(postInit.method).toBe('POST');
    expect((postInit.body as FormData).get('source_path')).toBe('/lib/marmor.png');
    // Zweiter fetch: GET des Result-Downloads.
    expect(fetchSpy.mock.calls[1]![0]).toBe('http://test.local/api/v1/download/job1');
    // WS wurde nach dem Terminal-Frame geschlossen.
    expect(ws.closed).toBe(true);
  });

  it('error-Frame → Promise rejected mit Detail-Text', async () => {
    const fetchSpy = vi.fn().mockResolvedValueOnce({ ok: true, json: async () => START_BODY });
    globalThis.fetch = fetchSpy as never;

    const promise = runPrepFillJob({
      sourceBlob: null,
      sourceFilename: 'x.png',
      ops: OPS,
      sourcePath: '/lib/x.png',
    });
    wsHolder.ws!.emit({
      type: 'error',
      problem: { title: 'Job kaputt', detail: 'boom im Worker' },
    });

    await expect(promise).rejects.toThrow(/boom im Worker/);
    expect(wsHolder.ws!.closed).toBe(true);
  });

  it('HTTP-Fehler beim Start → Promise rejected, kein WebSocket', async () => {
    const fetchSpy = vi
      .fn()
      .mockResolvedValueOnce({ ok: false, status: 400, statusText: 'Bad Request', json: async () => ({ detail: 'kaputte params' }) });
    globalThis.fetch = fetchSpy as never;

    await expect(
      runPrepFillJob({
        sourceBlob: null,
        sourceFilename: 'x.png',
        ops: OPS,
        sourcePath: '/lib/x.png',
      }),
    ).rejects.toThrow(/HTTP 400.*kaputte params/);
  });

  it('abort vor done → Promise rejected (AbortError) + cancel-Frame gesendet', async () => {
    const fetchSpy = vi.fn().mockResolvedValueOnce({ ok: true, json: async () => START_BODY });
    globalThis.fetch = fetchSpy as never;

    const controller = new AbortController();
    const promise = runPrepFillJob({
      sourceBlob: null,
      sourceFilename: 'x.png',
      ops: OPS,
      sourcePath: '/lib/x.png',
      signal: controller.signal,
    });
    // Erst onmessage setzen lassen (Microtasks), dann abbrechen.
    await Promise.resolve();
    await Promise.resolve();
    controller.abort();

    await expect(promise).rejects.toMatchObject({ name: 'AbortError' });
    const ws = wsHolder.ws!;
    expect(ws.sent.some((m) => m.includes('cancel'))).toBe(true);
    expect(ws.closed).toBe(true);
  });
});
