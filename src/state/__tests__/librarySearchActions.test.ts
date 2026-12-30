// Tests für den Orchestrator librarySearchActions.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  _resetLibrarySearchHooks,
  _setLibrarySearchHooks,
  triggerDuplicates,
  triggerIndex,
  triggerSearch,
} from '../librarySearchActions';
import { useLibraryStore } from '../libraryStore';

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { 'Content-Type': 'application/json' },
  });
}

function problemResponse(status: number, detail: string): Response {
  return new Response(JSON.stringify({ detail, title: 'fail' }), {
    status,
    headers: { 'Content-Type': 'application/problem+json' },
  });
}

describe('librarySearchActions', () => {
  let fetchSpy: ReturnType<typeof vi.fn>;
  let originalFetch: typeof fetch | undefined;

  beforeEach(() => {
    useLibraryStore.getState().reset();
    fetchSpy = vi.fn();
    originalFetch = globalThis.fetch as typeof fetch | undefined;
    globalThis.fetch = fetchSpy as unknown as typeof fetch;
    // Default-Subscribe-Hook in jedem Test überschreiben, sodass kein
    // echter WebSocket geöffnet wird (würde im jsdom hängen).
    _setLibrarySearchHooks({
      subscribeToIndexJob: vi.fn(async () => {
        /* fire-and-forget; einzelne Tests aktivieren progress/onTerminal manuell */
      }),
    });
  });

  afterEach(() => {
    _resetLibrarySearchHooks();
    if (originalFetch === undefined) {
      // happy path: jsdom liefert ein fetch — wir lassen es stehen
      delete (globalThis as { fetch?: typeof fetch }).fetch;
    } else {
      globalThis.fetch = originalFetch;
    }
  });

  // -------------------------------------------------------------------------
  // triggerIndex
  // -------------------------------------------------------------------------

  /** Installiert ein subscribeToIndexJob-Mock, das die Promise erst
   * auflöst, wenn der Test ``release()`` ruft. Erlaubt Asserts auf den
   * Zwischen-State (indexStatus='building', JobId gesetzt) bevor die
   * triggerIndex-Promise terminal wird. */
  function installControlledSubscribe(): {
    release: (outcome?: 'done' | 'cancelled' | 'error', detail?: string) => void;
    capturedJobId: () => string | undefined;
  } {
    let resolveGate!: () => void;
    let capturedOpts: Parameters<
      Parameters<typeof _setLibrarySearchHooks>[0]['subscribeToIndexJob'] & object
    >[0];
    const gate = new Promise<void>((r) => {
      resolveGate = r;
    });
    let resolvedOutcome: 'done' | 'cancelled' | 'error' = 'done';
    let resolvedDetail: string | undefined;
    _setLibrarySearchHooks({
      subscribeToIndexJob: async (opts) => {
        capturedOpts = opts;
        await gate;
        opts.onTerminal(resolvedOutcome, resolvedDetail);
      },
    });
    return {
      release: (outcome = 'done', detail) => {
        resolvedOutcome = outcome;
        resolvedDetail = detail;
        resolveGate();
      },
      capturedJobId: () => capturedOpts?.jobId,
    };
  }

  describe('triggerIndex', () => {
    it('setzt indexStatus=building VOR dem POST und JobId NACH der Antwort', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-1', total_entries: 42 }));
      const gate = installControlledSubscribe();

      const indexPromise = triggerIndex({ rebuild: false });

      // Building wird synchron vor dem POST gesetzt.
      expect(useLibraryStore.getState().indexStatus).toBe('building');

      // Warte, bis JobId aus der POST-Antwort übernommen wurde.
      await vi.waitFor(() => {
        expect(gate.capturedJobId()).toBe('job-1');
      });

      const s = useLibraryStore.getState();
      expect(s.indexStatus).toBe('building');
      expect(s.indexJobId).toBe('job-1');
      expect(s.indexProgress?.total).toBe(42);
      expect(s.indexProgress?.phase).toBe('starting');

      gate.release('done');
      await indexPromise;
    });

    it('POST-Body enthaelt rebuild-Flag', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-1', total_entries: 0 }));
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => opts.onTerminal('done'),
      });
      await triggerIndex({ rebuild: true });
      expect(fetchSpy).toHaveBeenCalledTimes(1);
      const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
      expect(url).toContain('/api/v1/index');
      expect(JSON.parse(init.body as string)).toEqual({ rebuild: true });
    });

    it('rebuild Default ist false', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-1', total_entries: 0 }));
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => opts.onTerminal('done'),
      });
      await triggerIndex();
      const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
      expect(JSON.parse(init.body as string)).toEqual({ rebuild: false });
    });

    it('total_entries=-1 wird zu progress.total=0 (Pre-Walk fehlgeschlagen)', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-2', total_entries: -1 }));
      let observedTotal: number | undefined;
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => {
          observedTotal = useLibraryStore.getState().indexProgress?.total;
          opts.onTerminal('done');
        },
      });
      await triggerIndex();
      // progress.total wird VOR dem subscribe gesetzt — wir snapshotten
      // den Wert dort, weil 'done' den Fortschritt anschließend auf
      // null zurückdreht.
      expect(observedTotal).toBe(0);
    });

    it('done-Frame → indexStatus=fresh, JobId+Progress=null, Promise resolved', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-3', total_entries: 5 }));
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => {
          // synchron simulieren: ein Progress, dann Done.
          opts.onProgress(3, 5, 'indexing');
          opts.onTerminal('done');
        },
      });
      await triggerIndex();
      const s = useLibraryStore.getState();
      expect(s.indexStatus).toBe('fresh');
      expect(s.indexJobId).toBeNull();
      expect(s.indexProgress).toBeNull();
    });

    it('cancelled-Frame → indexStatus=missing, Promise rejected', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-4', total_entries: 5 }));
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => {
          opts.onTerminal('cancelled');
        },
      });
      await expect(triggerIndex()).rejects.toThrow(/abgebrochen/);
      const s = useLibraryStore.getState();
      expect(s.indexStatus).toBe('missing');
      expect(s.indexJobId).toBeNull();
      expect(s.indexProgress).toBeNull();
    });

    it('error-Frame → indexStatus=missing, Promise rejected mit detail', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-5', total_entries: 5 }));
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => {
          opts.onTerminal('error', 'Disk voll');
        },
      });
      await expect(triggerIndex()).rejects.toThrow(/Disk voll/);
      expect(useLibraryStore.getState().indexStatus).toBe('missing');
    });

    it('POST 500 → indexStatus=missing, Promise rejected', async () => {
      fetchSpy.mockResolvedValueOnce(problemResponse(500, 'kaputt'));
      await expect(triggerIndex()).rejects.toThrow(/500/);
      expect(useLibraryStore.getState().indexStatus).toBe('missing');
    });

    it('progress-Frames updaten indexProgress live', async () => {
      fetchSpy.mockResolvedValueOnce(jsonResponse(202, { job_id: 'job-6', total_entries: 10 }));
      const progressEvents: Array<{ current: number; total: number; phase: string }> = [];
      _setLibrarySearchHooks({
        subscribeToIndexJob: async (opts) => {
          opts.onProgress(1, 10, 'indexing');
          progressEvents.push(useLibraryStore.getState().indexProgress!);
          opts.onProgress(5, 10, 'indexing');
          progressEvents.push(useLibraryStore.getState().indexProgress!);
          opts.onTerminal('done');
        },
      });
      await triggerIndex();
      expect(progressEvents).toEqual([
        { current: 1, total: 10, phase: 'indexing' },
        { current: 5, total: 10, phase: 'indexing' },
      ]);
    });
  });

  // -------------------------------------------------------------------------
  // triggerSearch
  // -------------------------------------------------------------------------

  describe('triggerSearch', () => {
    it('200 → schreibt Hits + Query-Pfad in den Store', async () => {
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, {
          hits: [
            { relative_path: 'a.png', score: 100, distance: 0 },
            { relative_path: 'b.png', score: 92, distance: 0.08 },
          ],
          query_relative_path: 'a.png',
        }),
      );
      await triggerSearch('a.png', 10);
      const s = useLibraryStore.getState();
      expect(s.searchResults).toEqual([
        { relative_path: 'a.png', score: 100, distance: 0 },
        { relative_path: 'b.png', score: 92, distance: 0.08 },
      ]);
      expect(s.searchQueryPath).toBe('a.png');
    });

    it('POST-Body enthaelt query_relative_path + top_n', async () => {
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, { hits: [], query_relative_path: 'x.png' }),
      );
      await triggerSearch('x.png', 7);
      const [url, init] = fetchSpy.mock.calls[0] as [string, RequestInit];
      expect(url).toContain('/api/v1/search');
      expect(JSON.parse(init.body as string)).toEqual({
        query_relative_path: 'x.png',
        top_n: 7,
      });
    });

    it('topN Default ist 10', async () => {
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, { hits: [], query_relative_path: 'x.png' }),
      );
      await triggerSearch('x.png');
      const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
      expect(JSON.parse(init.body as string).top_n).toBe(10);
    });

    it('409 → indexStatus=missing, kein Throw, keine searchResults-Aenderung', async () => {
      useLibraryStore.getState().setIndexStatus('fresh');
      fetchSpy.mockResolvedValueOnce(problemResponse(409, 'Index fehlt'));
      await triggerSearch('a.png');
      const s = useLibraryStore.getState();
      expect(s.indexStatus).toBe('missing');
      expect(s.searchResults).toBeNull();
    });

    it('500 → Throw mit Status-Code in Message', async () => {
      fetchSpy.mockResolvedValueOnce(problemResponse(500, 'kaputt'));
      await expect(triggerSearch('a.png')).rejects.toThrow(/500/);
    });

    it('ueberholte Antwort schreibt NICHT in den Store (Race-Guard)', async () => {
      // Erste (langsame) Suche bleibt offen, bis der Test sie auflöst; die
      // zweite (jüngere) Suche kommt zuerst zurück und landet im Store.
      let resolveFirst!: (r: Response) => void;
      const firstPending = new Promise<Response>((r) => {
        resolveFirst = r;
      });
      fetchSpy.mockReturnValueOnce(firstPending).mockResolvedValueOnce(
        jsonResponse(200, {
          hits: [{ relative_path: 'second.png', score: 100, distance: 0 }],
          query_relative_path: 'second.png',
        }),
      );

      const p1 = triggerSearch('first.png');
      const p2 = triggerSearch('second.png');
      await p2;
      expect(useLibraryStore.getState().searchQueryPath).toBe('second.png');

      // Erste (veraltete) Antwort nachreichen — darf den Store NICHT
      // überschreiben (sonst landeten die Treffer der falschen Query).
      resolveFirst(
        jsonResponse(200, {
          hits: [{ relative_path: 'first.png', score: 100, distance: 0 }],
          query_relative_path: 'first.png',
        }),
      );
      await p1;
      expect(useLibraryStore.getState().searchQueryPath).toBe('second.png');
      expect(useLibraryStore.getState().searchResults).toEqual([
        { relative_path: 'second.png', score: 100, distance: 0 },
      ]);
    });
  });

  // -------------------------------------------------------------------------
  // triggerDuplicates
  // -------------------------------------------------------------------------

  describe('triggerDuplicates', () => {
    it('nutzt die Strictness aus dem Store (Default normal → hamming=5)', async () => {
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, {
          clusters: [],
          singletons: [],
          hamming_threshold: 5,
          total_compared: 0,
        }),
      );
      await triggerDuplicates();
      const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
      expect(JSON.parse(init.body as string)).toEqual({ hamming_threshold: 5 });
    });

    it('Strictness strict im Store → hamming=3', async () => {
      useLibraryStore.getState().setSearchStrictness('strict');
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, {
          clusters: [],
          singletons: [],
          hamming_threshold: 3,
          total_compared: 0,
        }),
      );
      await triggerDuplicates();
      const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
      expect(JSON.parse(init.body as string)).toEqual({ hamming_threshold: 3 });
    });

    it('Strictness loose im Store → hamming=10', async () => {
      useLibraryStore.getState().setSearchStrictness('loose');
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, {
          clusters: [],
          singletons: [],
          hamming_threshold: 10,
          total_compared: 0,
        }),
      );
      await triggerDuplicates();
      const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
      expect(JSON.parse(init.body as string)).toEqual({ hamming_threshold: 10 });
    });

    it('Override-Argument schlaegt die Store-Strictness', async () => {
      useLibraryStore.getState().setSearchStrictness('strict');
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, {
          clusters: [],
          singletons: [],
          hamming_threshold: 10,
          total_compared: 0,
        }),
      );
      await triggerDuplicates('loose');
      const init = fetchSpy.mock.calls[0]?.[1] as RequestInit;
      expect(JSON.parse(init.body as string)).toEqual({ hamming_threshold: 10 });
    });

    it('200 → schreibt Cluster + Singletons in den Store', async () => {
      fetchSpy.mockResolvedValueOnce(
        jsonResponse(200, {
          clusters: [
            {
              cluster_id: 0,
              members: [
                { relative_path: 'a.png', hamming_to_centroid: 0 },
                { relative_path: 'b.png', hamming_to_centroid: 3 },
              ],
            },
          ],
          singletons: ['c.png'],
          hamming_threshold: 5,
          total_compared: 3,
        }),
      );
      await triggerDuplicates();
      const s = useLibraryStore.getState();
      expect(s.duplicateClusters).toEqual([
        {
          cluster_id: 0,
          members: [
            { relative_path: 'a.png', hamming_to_centroid: 0 },
            { relative_path: 'b.png', hamming_to_centroid: 3 },
          ],
        },
      ]);
      expect(s.duplicateSingletons).toEqual(['c.png']);
    });

    it('409 → indexStatus=missing, kein Throw', async () => {
      useLibraryStore.getState().setIndexStatus('fresh');
      fetchSpy.mockResolvedValueOnce(problemResponse(409, 'Index fehlt'));
      await triggerDuplicates();
      const s = useLibraryStore.getState();
      expect(s.indexStatus).toBe('missing');
      expect(s.duplicateClusters).toBeNull();
    });

    it('500 → Throw', async () => {
      fetchSpy.mockResolvedValueOnce(problemResponse(500, 'kaputt'));
      await expect(triggerDuplicates()).rejects.toThrow(/500/);
    });

    it('ueberholte Antwort schreibt NICHT in den Store (Race-Guard)', async () => {
      let resolveFirst!: (r: Response) => void;
      const firstPending = new Promise<Response>((r) => {
        resolveFirst = r;
      });
      fetchSpy.mockReturnValueOnce(firstPending).mockResolvedValueOnce(
        jsonResponse(200, {
          clusters: [],
          singletons: ['second.png'],
          hamming_threshold: 10,
          total_compared: 1,
        }),
      );

      const p1 = triggerDuplicates('strict');
      const p2 = triggerDuplicates('loose');
      await p2;
      expect(useLibraryStore.getState().duplicateSingletons).toEqual(['second.png']);

      resolveFirst(
        jsonResponse(200, {
          clusters: [],
          singletons: ['first.png'],
          hamming_threshold: 3,
          total_compared: 1,
        }),
      );
      await p1;
      expect(useLibraryStore.getState().duplicateSingletons).toEqual(['second.png']);
    });
  });

  // -------------------------------------------------------------------------
  // URL-Auflösung
  // -------------------------------------------------------------------------

  describe('URL-Aufloesung', () => {
    it('alle drei Endpoints werden via resolveServerUrl absolutiert', async () => {
      fetchSpy
        .mockResolvedValueOnce(jsonResponse(202, { job_id: 'j', total_entries: 0 }))
        .mockResolvedValueOnce(jsonResponse(200, { hits: [], query_relative_path: 'q' }))
        .mockResolvedValueOnce(
          jsonResponse(200, {
            clusters: [],
            singletons: [],
            hamming_threshold: 5,
            total_compared: 0,
          }),
        );
      void triggerIndex();
      await Promise.resolve();
      await Promise.resolve();
      await triggerSearch('q.png');
      await triggerDuplicates();
      const urls = fetchSpy.mock.calls.map((c) => c[0] as string);
      expect(urls[0]).toMatch(/^https?:\/\/.+\/api\/v1\/index$/);
      expect(urls[1]).toMatch(/^https?:\/\/.+\/api\/v1\/search$/);
      expect(urls[2]).toMatch(/^https?:\/\/.+\/api\/v1\/duplicates$/);
    });
  });
});
