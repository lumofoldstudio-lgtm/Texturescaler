// Job-basierter Füll-Render mit echtem Fortschritt.
//
// Kapselt den kompletten ``POST /prep-fill`` → WebSocket-Progress → Result-
// Download-Flow in EINER Promise-Funktion, die sich von außen wie das alte
// synchrone ``postPrep`` verhält: rein ``Promise<Blob>`` (das voll-
// auflösende Resultat-PNG) plus ein optionaler ``onProgress(current, total)``
// für den Fortschrittsbalken. Damit bleibt der Aufrufer
// (``DetailPane.handleLamaPreviewRender``) strukturell unverändert — nur der
// eine ``await``-Aufruf wechselt von ``postPrep`` auf ``runPrepFillJob``.
//
// Warum ein Job statt synchronem ``/prep``? Der Quilting-Eckenfüller läuft
// bei großen Texturen 1–2 min; der synchrone ``/prep`` konnte keinen
// Fortschritt melden (nur ein indeterminater Balken). ``/prep-fill`` meldet
// pro Patch-Box ``(current, total)`` über den WebSocket — exakt wie
// „Generieren (Q)".
//
// Schicht-Einordnung: ``src/state/`` — Boundary ``state → api, state, lib``
// (eslint.config.js). Nutzt ``serverFetch``/``openProgressSocket`` (api)
// und ``buildWsHandler`` (lib).

import { openProgressSocket, resolveServerUrl, serverFetch } from '../api/client';
import type { PrepOperations } from '../lib/libraryTypes';
import { buildWsHandler } from '../lib/wsHandlers';

export interface RunPrepFillJobArgs {
  /** Upload-Blob (Arbeitsbild). ``null``, wenn ``sourcePath`` gesetzt ist. */
  sourceBlob: Blob | null;
  /** Datei-Basename (nur für den Multipart-Upload-Pfad). */
  sourceFilename: string;
  ops: PrepOperations;
  /** Library-Pfad — der Server liest das Original voll-aufloesend von Platte
   *  (kein Multi-MB-Upload). Vorrang vor ``sourceBlob``. */
  sourcePath?: string;
  /** Abbruch: schickt einen ``cancel``-Frame an den Job + schließt den WS,
   *  und lehnt die Promise mit einem ``AbortError`` ab (analog ``fetch``). */
  signal?: AbortSignal;
  /** Fortschritt pro Patch-Box: ``current`` 1..``total``. */
  onProgress?: (current: number, total: number) => void;
}

/** Antwort von ``POST /prep-fill`` (== ``GenerateResponse``, wiederverwendet). */
interface PrepFillStartResponse {
  job_id: string;
  websocket_url: string;
  download_url: string;
  preview_url: string;
}

async function safeReadDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: unknown };
    if (typeof body.detail === 'string') return body.detail;
  } catch {
    /* kein JSON-Body */
  }
  return response.statusText;
}

/** Startet den Füll-Render-Job, meldet Fortschritt und liefert das voll-
 *  auflösende Resultat-PNG als Blob. */
export async function runPrepFillJob(args: RunPrepFillJobArgs): Promise<Blob> {
  const { sourceBlob, sourceFilename, ops, sourcePath, signal, onProgress } = args;

  // 1) POST /prep-fill (Multipart, identisch zu ``postPrep``) → job_id + URLs.
  const formData = new FormData();
  if (sourcePath !== undefined) {
    formData.append('source_path', sourcePath);
  } else {
    if (sourceBlob === null) {
      throw new Error('runPrepFillJob: sourceBlob oder sourcePath muss gesetzt sein.');
    }
    formData.append('source', sourceBlob, sourceFilename);
  }
  formData.append(
    'params',
    JSON.stringify({
      rotate_deg: ops.rotate_deg,
      fill_voids: ops.fill_voids ?? 'reflect',
      rotate_quarter: ops.rotate_quarter ?? 0,
      flip_h: ops.flip_h ?? false,
      flip_v: ops.flip_v ?? false,
      crop: ops.crop ?? null,
    }),
  );
  const init: RequestInit = { method: 'POST', body: formData };
  if (signal !== undefined) init.signal = signal;
  const response = await serverFetch('/api/v1/prep-fill', init);
  if (!response.ok) {
    const detail = await safeReadDetail(response);
    throw new Error(`POST /prep-fill: HTTP ${response.status} — ${detail}`);
  }
  const start = (await response.json()) as PrepFillStartResponse;

  // 2) WebSocket-Subscribe: Fortschritt durchreichen, beim ``done``-Frame das
  //    voll-aufloesende Result-PNG holen und die Promise damit auflösen.
  const ws = await openProgressSocket(start.job_id);
  return await new Promise<Blob>((resolve, reject) => {
    let settled = false;
    // Sobald der ``done``-Frame da ist, läuft nur noch der async Result-Fetch.
    // Schliesst der Server danach den WS, darf ein evtl. ``onerror`` die Promise
    // NICHT mehr ablehnen (Race zwischen Server-Close und Fetch-Abschluss).
    let terminalReceived = false;

    const onAbort = (): void => {
      // Abbruch: Job-Cancel-Frame fire-and-forget, dann ablehnen wie ``fetch``.
      try {
        ws.send(JSON.stringify({ type: 'cancel' }));
      } catch {
        /* WS schon zu */
      }
      finish(() => reject(new DOMException('Füll-Render abgebrochen', 'AbortError')));
    };

    const cleanup = (): void => {
      try {
        ws.close();
      } catch {
        /* schon zu */
      }
      if (signal !== undefined) signal.removeEventListener('abort', onAbort);
    };

    function finish(action: () => void): void {
      if (settled) return;
      settled = true;
      cleanup();
      action();
    }

    if (signal !== undefined) {
      if (signal.aborted) {
        onAbort();
        return;
      }
      signal.addEventListener('abort', onAbort);
    }

    ws.onmessage = buildWsHandler({
      jobId: start.job_id,
      setters: {
        markRunning: (_jobId, current, total) => {
          if (!settled) onProgress?.(current, total);
        },
        markDone: (_jobId, _previewUrl, resultUrl) => {
          terminalReceived = true;
          // ``resultUrl`` ist server-relativ → absolut machen + PNG holen.
          void resolveServerUrl(resultUrl)
            .then((abs) => fetch(abs))
            .then((r) => {
              if (!r.ok) throw new Error(`GET ${resultUrl}: HTTP ${r.status}`);
              return r.blob();
            })
            .then((blob) => finish(() => resolve(blob)))
            .catch((err) =>
              finish(() => reject(err instanceof Error ? err : new Error(String(err)))),
            );
        },
        markCancelled: () => {
          terminalReceived = true;
          finish(() => reject(new DOMException('Füll-Render abgebrochen', 'AbortError')));
        },
        markError: (_jobId, message) => {
          terminalReceived = true;
          finish(() => reject(new Error(message)));
        },
      },
      // Cleanup läuft über ``finish``; der WS wird dort geschlossen.
      onTerminal: () => {
        /* no-op — Schliessen erledigt finish() */
      },
    });
    ws.onerror = () => {
      // Nach einem Terminal-Frame ist ein Server-seitiges Schliessen normal —
      // dann läuft nur noch der Result-Fetch; nicht ablehnen.
      if (terminalReceived) return;
      finish(() => reject(new Error('WebSocket-Fehler (Verbindung verloren)')));
    };
  });
}
