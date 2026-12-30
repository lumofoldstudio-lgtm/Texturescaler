// Orchestrator für Smart-Search + Duplikat-Cluster.
//
// Drei Endpoints, drei Lifecycles:
//
//   triggerIndex      — POST /api/v1/index (asynchron, Job-Pool + WS).
//                       Setzt indexStatus='building', öffnet
//                       /progress/{job_id}, resolved auf 'done' →
//                       indexStatus='fresh'. Rejected auf 'error'/'cancelled'
//                       → indexStatus='missing'.
//   triggerSearch     — POST /api/v1/search (synchron). Schreibt
//                       searchResults + searchQueryPath. Auf 409 →
//                       indexStatus='missing' (Caller chained dann erst
//                       triggerIndex).
//   triggerDuplicates — POST /api/v1/duplicates (synchron). Schreibt
//                       duplicateClusters + duplicateSingletons. Auf 409 →
//                       indexStatus='missing'.
//
// Multi-Job-Subscribe in jobStore aufzubohren würde die Generieren-Pipeline anfassen — das ist
// out-of-scope. Wir halten den Index-Fortschritt stattdessen in libraryStore (``indexProgress``)
// und der Toast liest direkt von dort. Vorteil: kein Cross-Talk zwischen Generieren- und
// Indexierungs-Lifecycle, und die State-Grenze bleibt sauber im Library-Store.
//
// Test-Hook-Pattern analog ``sendToHandlers.ts``: die WebSocket-Subscription läuft über einen
// überschreibbaren ``_hooks``-Slot, damit Vitest-Tests die WS-Mechanik nicht selbst nachbauen
// müssen.
//
// Import-Regel: ``state → api, state, lib``. Imports hier sind genau das: api/client (HTTP +
// WebSocket-URL), libraryStore (Schreiben), libraryTypes + duplicate_strictness (Helfer).

import { openProgressSocket, serverFetch } from '../api/client';
import {
  DUPLICATE_STRICTNESS_DEFAULT,
  strictnessToHamming,
  type DuplicateStrictness,
} from '../lib/duplicate_strictness';
import type {
  Cluster,
  ClusterMember,
  SearchHit,
} from '../lib/libraryTypes';
import { useLibraryStore } from './libraryStore';

// ---------------------------------------------------------------------------
// Wire-Schemas (1:1 Pydantic-Spiegel; bewusst lokal, damit Tests ohne
// gen:types-Drift gegen die Bytes prufen können).
// ---------------------------------------------------------------------------

interface IndexResponseWire {
  job_id: string;
  total_entries: number;
}

interface SearchHitWire {
  relative_path: string;
  score: number;
  distance: number;
}

interface SearchResponseWire {
  hits: SearchHitWire[];
  query_relative_path: string;
}

interface ClusterMemberWire {
  relative_path: string;
  hamming_to_centroid: number;
}

interface ClusterWire {
  cluster_id: number;
  members: ClusterMemberWire[];
}

interface DuplicatesResponseWire {
  clusters: ClusterWire[];
  singletons: string[];
  hamming_threshold: number;
  total_compared: number;
}

// ---------------------------------------------------------------------------
// Hilfen.
// ---------------------------------------------------------------------------

const INDEX_PATH = '/api/v1/index';
const SEARCH_PATH = '/api/v1/search';
const DUPLICATES_PATH = '/api/v1/duplicates';

// Race-Guard für die beiden synchronen, überlappbaren Roundtrips: bei
// schnellem Eintrag-Wechsel (oder Strictness-Re-Trigger) feuern mehrere
// ``triggerSearch``/``triggerDuplicates`` parallel. Ohne Guard gilt
// last-write-wins — die zuletzt zurückkommende (evtl. ältere) Antwort
// überschreibt den Store, sodass die Treffer der FALSCHEN Query landen.
// Jeder Aufruf zieht eine Sequenznummer; nur die jeweils jüngste darf nach
// dem ``await`` noch in den Store schreiben (Muster wie ``lamaRenderTokenRef``
// im DetailPane). ``triggerIndex`` braucht das nicht: er ist serialisiert
// über ``indexStatus='building'`` + den Job-Pool.
let searchSeq = 0;
let duplicatesSeq = 0;

const STATUS_INDEX_MISSING = 409;

async function safeReadDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string; title?: string };
    return body.detail ?? body.title ?? response.statusText;
  } catch {
    return response.statusText;
  }
}

async function postJson<TResponse>(
  serverRelativePath: string,
  body: unknown,
): Promise<{ status: number; data: TResponse | null; detail: string | null }> {
  const response = await serverFetch(serverRelativePath, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await safeReadDetail(response);
    return { status: response.status, data: null, detail };
  }
  const data = (await response.json()) as TResponse;
  return { status: response.status, data, detail: null };
}

// ---------------------------------------------------------------------------
// WebSocket-Subscribe (Test-Hook).
// ---------------------------------------------------------------------------

/** Terminal-Resultat eines Index-Job-Subscribes. ``'done'`` → Index
 * fresh, sonstige → Index missing. */
export type IndexJobOutcome = 'done' | 'cancelled' | 'error';

interface SubscribeToIndexJobOpts {
  jobId: string;
  onProgress: (current: number, total: number, phase: string) => void;
  onTerminal: (outcome: IndexJobOutcome, detail?: string) => void;
}

/** Default-Implementation: öffnet den WS und installiert einen
 * Minimal-Handler. Aufrufer kümmert sich nicht um Lifecycle — wir
 * schließen den Socket im Terminal-Frame selbst.
 *
 * Wir importieren nicht ``buildWsHandler`` aus ``src/lib/wsHandlers.ts``, weil dessen Setter-Trio
 * für den Generate-Lifecycle gebaut ist (``markRunning(jobId, current, total, phase)`` etc.).
 * Hier brauchen wir nur drei Frame-Typen (progress / done / cancelled) plus error-Mapping — ein
 * eigener Mini-Handler ist lesbarer als der Adapter. */
async function defaultSubscribeToIndexJob(
  opts: SubscribeToIndexJobOpts,
): Promise<void> {
  const ws = await openProgressSocket(opts.jobId);
  ws.onmessage = (event: MessageEvent) => {
    let raw: unknown;
    try {
      raw = JSON.parse(event.data as string);
    } catch {
      return;
    }
    if (typeof raw !== 'object' || raw === null || !('type' in raw)) return;
    const ev = raw as { type: string } & Record<string, unknown>;
    if (ev.type === 'progress') {
      const current = typeof ev.current === 'number' ? ev.current : 0;
      const total = typeof ev.total === 'number' ? ev.total : 0;
      const phase = typeof ev.phase === 'string' ? ev.phase : 'indexing';
      opts.onProgress(current, total, phase);
      return;
    }
    if (ev.type === 'done') {
      opts.onTerminal('done');
      ws.close();
      return;
    }
    if (ev.type === 'cancelled') {
      opts.onTerminal('cancelled');
      ws.close();
      return;
    }
    if (ev.type === 'error') {
      const problem = ev.problem as { detail?: string; title?: string } | undefined;
      opts.onTerminal('error', problem?.detail ?? problem?.title ?? 'Unbekannter Fehler');
      ws.close();
      return;
    }
  };
  ws.onerror = () => {
    opts.onTerminal('error', 'WebSocket-Fehler');
    try {
      ws.close();
    } catch {
      /* WS schon zu */
    }
  };
}

interface LibrarySearchTestHooks {
  /** Erlaubt Tests, den WebSocket-Pfad zu mocken. */
  subscribeToIndexJob: typeof defaultSubscribeToIndexJob;
}

const _hooks: LibrarySearchTestHooks = {
  subscribeToIndexJob: defaultSubscribeToIndexJob,
};

export function _setLibrarySearchHooks(
  partial: Partial<LibrarySearchTestHooks>,
): void {
  Object.assign(_hooks, partial);
}

export function _resetLibrarySearchHooks(): void {
  _hooks.subscribeToIndexJob = defaultSubscribeToIndexJob;
}

// TriggerIndex. ---------------------------------------------------------------------------

/** Startet einen ``/index``-Job und resolved erst, wenn der Job ein
 * ``done``-Frame schickt. Auf ``cancelled``/``error`` rejected die
 * Promise; der Aufrufer kann die Folge-Aktion (``triggerSearch`` /
 * ``triggerDuplicates``) im ``.then()`` chainen — sie läuft dann nur
 * im Erfolgsfall.
 *
 * Wir setzen ``indexStatus = 'building'`` synchron *vor* dem POST,
 * damit die Toast-Komponente sofort ein Render-Signal bekommt. Auf
 * Error-Pfaden fällt der Status auf ``'missing'`` zurück — der
 * Toggle kann dann beim nächsten Klick einen neuen Versuch starten. */
export async function triggerIndex(
  opts: { rebuild?: boolean } = {},
): Promise<void> {
  const store = useLibraryStore.getState();
  store.setIndexStatus('building');
  store.setIndexJobId(null);
  store.setIndexProgress(null);

  let started: IndexResponseWire | null = null;
  try {
    const result = await postJson<IndexResponseWire>(INDEX_PATH, {
      rebuild: opts.rebuild ?? false,
    });
    if (result.data === null) {
      throw new Error(`POST ${INDEX_PATH}: HTTP ${result.status} — ${result.detail ?? ''}`);
    }
    started = result.data;
  } catch (err) {
    useLibraryStore.getState().setIndexStatus('missing');
    throw err instanceof Error ? err : new Error(String(err));
  }

  // total === -1 ist die Backend-Konvention für "Pre-Walk fehlgeschlagen";
  // wir zeigen dem Toast in dem Fall total=0, bis das erste echte progress-
  // Event den tatsächlichen Wert nachreicht.
  const initialTotal = started.total_entries < 0 ? 0 : started.total_entries;
  const storeAfterPost = useLibraryStore.getState();
  storeAfterPost.setIndexJobId(started.job_id);
  storeAfterPost.setIndexProgress({
    current: 0,
    total: initialTotal,
    phase: 'starting',
  });

  return new Promise<void>((resolve, reject) => {
    _hooks
      .subscribeToIndexJob({
        jobId: started.job_id,
        onProgress: (current, total, phase) => {
          useLibraryStore.getState().setIndexProgress({ current, total, phase });
        },
        onTerminal: (outcome, detail) => {
          const s = useLibraryStore.getState();
          s.setIndexJobId(null);
          s.setIndexProgress(null);
          if (outcome === 'done') {
            s.setIndexStatus('fresh');
            resolve();
            return;
          }
          s.setIndexStatus('missing');
          if (outcome === 'cancelled') {
            reject(new Error('Indexierung abgebrochen'));
          } else {
            reject(new Error(detail ?? 'Indexierung fehlgeschlagen'));
          }
        },
      })
      .catch((err: unknown) => {
        const s = useLibraryStore.getState();
        s.setIndexJobId(null);
        s.setIndexProgress(null);
        s.setIndexStatus('missing');
        reject(err instanceof Error ? err : new Error(String(err)));
      });
  });
}

// CancelIndexJob (Toast).
// ---------------------------------------------------------------------------

/** Schickt eine ``{"type":"cancel"}``-Message an den Progress-WebSocket
 * des laufenden Index-Jobs. Öffnet dafür einen eigenen, kurzlebigen
 * Socket — den Subscribe-Socket aus :func:`triggerIndex` können wir
 * von hier nicht erreichen (lebt im Closure von ``subscribeToIndexJob``).
 * Der Backend-``listen_cancel``-Task akzeptiert die Cancel-Message von
 * jedem Client am gleichen Endpoint (siehe ``backend/api/websocket.py``).
 *
 * Die Subscribe-Seite empfängt anschließend ein ``cancelled``-Frame
 * und fällt ``indexStatus`` auf ``'missing'`` zurück — der Aufrufer
 * (Toast-Komponente) muss dazu nichts weiter tun. */
export async function cancelIndexJob(jobId: string): Promise<void> {
  const ws = await openProgressSocket(jobId);
  await new Promise<void>((resolve) => {
    let settled = false;
    const finish = () => {
      if (settled) return;
      settled = true;
      try {
        ws.close();
      } catch {
        /* WS schon zu */
      }
      resolve();
    };
    ws.onopen = () => {
      try {
        ws.send(JSON.stringify({ type: 'cancel' }));
      } catch {
        /* Send schlug fehl — wir geben trotzdem auf */
      }
      // Kleines Grace-Window, damit das Backend die Message annehmen
      // kann, bevor wir den Socket schließen.
      setTimeout(finish, 100);
    };
    ws.onerror = () => finish();
  });
}

// TriggerSearch. ---------------------------------------------------------------------------

function wireToSearchHit(w: SearchHitWire): SearchHit {
  return {
    relative_path: w.relative_path,
    score: w.score,
    distance: w.distance,
  };
}

/** Synchrone Top-N-Suche für ``queryRelativePath``. Schreibt die Treffer + Query-Pfad in den
 * Store. Bei ``409`` (Index fehlt) fällt ``indexStatus`` auf ``'missing'``; der Aufrufer ist
 * zuständig, vorher ``triggerIndex`` zu rufen. */
export async function triggerSearch(
  queryRelativePath: string,
  topN: number = 10,
): Promise<void> {
  const seq = ++searchSeq;
  const result = await postJson<SearchResponseWire>(SEARCH_PATH, {
    query_relative_path: queryRelativePath,
    top_n: topN,
  });
  // Ein jüngerer ``triggerSearch`` hat uns überholt — diese (veraltete)
  // Antwort verwerfen, statt die Treffer der falschen Query zu schreiben.
  if (seq !== searchSeq) return;
  if (result.data === null) {
    if (result.status === STATUS_INDEX_MISSING) {
      useLibraryStore.getState().setIndexStatus('missing');
      // Bewusst still — der Caller chained typischerweise
      // triggerIndex().then(() => triggerSearch(...)), oder der
      // SearchToggle erkennt den 'missing'-Status und reagiert.
      return;
    }
    throw new Error(`POST ${SEARCH_PATH}: HTTP ${result.status} — ${result.detail ?? ''}`);
  }
  useLibraryStore
    .getState()
    .setSearchResults(result.data.hits.map(wireToSearchHit), result.data.query_relative_path);
}

// TriggerDuplicates. ---------------------------------------------------------------------------

function wireToClusterMember(w: ClusterMemberWire): ClusterMember {
  return {
    relative_path: w.relative_path,
    hamming_to_centroid: w.hamming_to_centroid,
  };
}

function wireToCluster(w: ClusterWire): Cluster {
  return {
    cluster_id: w.cluster_id,
    members: w.members.map(wireToClusterMember),
  };
}

/** Synchrone Duplikat-Cluster-Suche mit der aktuellen Strictness aus
 * dem Store. Schreibt Cluster + Singletons in einem Aufruf. Bei ``409``
 * (Index fehlt) fällt ``indexStatus`` auf ``'missing'`` (Aufrufer
 * triggert dann erst Index). */
export async function triggerDuplicates(
  strictnessOverride?: DuplicateStrictness,
): Promise<void> {
  const strictness =
    strictnessOverride ??
    useLibraryStore.getState().searchStrictness ??
    DUPLICATE_STRICTNESS_DEFAULT;
  const seq = ++duplicatesSeq;
  const result = await postJson<DuplicatesResponseWire>(DUPLICATES_PATH, {
    hamming_threshold: strictnessToHamming(strictness),
  });
  // Überholt von einem jüngeren Aufruf (z. B. Strictness-Re-Trigger) →
  // veraltete Cluster nicht schreiben.
  if (seq !== duplicatesSeq) return;
  if (result.data === null) {
    if (result.status === STATUS_INDEX_MISSING) {
      useLibraryStore.getState().setIndexStatus('missing');
      return;
    }
    throw new Error(`POST ${DUPLICATES_PATH}: HTTP ${result.status} — ${result.detail ?? ''}`);
  }
  useLibraryStore
    .getState()
    .setDuplicateClusters(
      result.data.clusters.map(wireToCluster),
      result.data.singletons.slice(),
    );
}
