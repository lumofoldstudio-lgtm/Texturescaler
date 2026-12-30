// Sitzung und Signaturen des Backend-Clients.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const invoke = vi.hoisted(() => vi.fn());
vi.mock('@tauri-apps/api/core', () => ({ invoke }));

const fetchMock = vi.fn();

async function loadClient(connection: unknown) {
  vi.resetModules();
  vi.stubGlobal('__TAURI_INTERNALS__', {});
  invoke.mockReset();
  invoke.mockResolvedValue(connection);
  return import('../client');
}

beforeEach(() => {
  fetchMock.mockReset();
  fetchMock.mockResolvedValue(new Response('{}'));
  vi.stubGlobal('fetch', fetchMock);
});

afterEach(() => vi.unstubAllGlobals());

describe('signTarget', () => {
  // Dieselben Werte prüft ``test_api_security.py`` auf der Python-Seite.
  it.each([
    [
      'GET' as const,
      '/api/v1/thumbnail?path=C%3A%5Cb+c.png&size=200',
      '751cf2a82f027b47a055fd7fed865ea934cca3350261e501a289c14651537563',
    ],
    [
      'WS' as const,
      '/api/v1/progress/abc',
      'c26e65e647a127e63618cb75b023959357d8f638cd0bedc3d6f32239b25416bf',
    ],
  ])('%s stimmt mit dem Backend überein', async (method, target, expected) => {
    const { signTarget } = await loadClient(null);
    expect(await signTarget('sitzung-ä', method, target)).toBe(expected);
  });
});

describe('mit Sitzung', () => {
  const connection = { port: 50123, session: 'geheim' };

  it('serverFetch sendet den Schlüssel im Header, nie in der URL', async () => {
    const { serverFetch } = await loadClient(connection);
    await serverFetch('/api/v1/prep', { method: 'POST', headers: { 'X-Test': '1' } });
    const [url, init] = fetchMock.mock.calls[0]!;
    expect(url).toBe('http://127.0.0.1:50123/api/v1/prep');
    expect(init.method).toBe('POST');
    expect(init.headers.get('Authorization')).toBe('Bearer geheim');
    expect(init.headers.get('X-Test')).toBe('1');
  });

  it('der typisierte Client sendet den Schlüssel im Header', async () => {
    const { api } = await loadClient(connection);
    fetchMock.mockResolvedValue(Response.json({ status: 'ok' }));
    await (await api()).GET('/api/v1/health');
    const request = fetchMock.mock.calls[0]![0] as Request;
    expect(request.headers.get('Authorization')).toBe('Bearer geheim');
  });

  it('Lese-URLs sind signiert, die Signatur steht am Ende', async () => {
    const { resolveServerUrl, signTarget } = await loadClient(connection);
    const target = '/api/v1/thumbnail?path=a&size=200';
    const sig = await signTarget('geheim', 'GET', target);
    expect(await resolveServerUrl(target)).toBe(`http://127.0.0.1:50123${target}&sig=${sig}`);
    expect(await resolveServerUrl('/api/v1/x')).toMatch(/\/x\?sig=[0-9a-f]{64}$/);
  });

  it('der WebSocket bekommt eine eigene Signatur', async () => {
    const urls: string[] = [];
    vi.stubGlobal(
      'WebSocket',
      class {
        constructor(url: string) {
          urls.push(url);
        }
      },
    );
    const { openProgressSocket, signTarget } = await loadClient(connection);
    await openProgressSocket('abc');
    const sig = await signTarget('geheim', 'WS', '/api/v1/progress/abc');
    expect(urls).toEqual([`ws://127.0.0.1:50123/api/v1/progress/abc?sig=${sig}`]);
  });
});

it('ohne Sitzung (Entwicklung) bleiben URLs und Header unverändert', async () => {
  const { resolveServerUrl, serverFetch } = await loadClient({ port: 8000, session: null });
  expect(await resolveServerUrl('/api/v1/x?a=1')).toBe('http://127.0.0.1:8000/api/v1/x?a=1');
  await serverFetch('/api/v1/x');
  expect(fetchMock.mock.calls[0]![1].headers.has('Authorization')).toBe(false);
});

it('ein gescheiterter Start wird nicht gemerkt', async () => {
  const { backendConnection } = await loadClient(null);
  invoke.mockReset();
  invoke.mockRejectedValueOnce('kaputt');
  invoke.mockResolvedValueOnce({ port: 1, session: 'a' });
  await expect(backendConnection()).rejects.toBe('kaputt');
  await expect(backendConnection()).resolves.toEqual({ port: 1, session: 'a' });
});
