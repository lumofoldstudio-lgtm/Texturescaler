// Typsicherer Backend-Client auf Basis von ``openapi-fetch`` und den aus ``openapi.json``
// generierten Typen in ``./types``. Ersetzt den handgepflegten Wrapper
// (``apiGet``/``HealthResponse``); die einzige Source-of-Truth für Request-/Response-Shapes ist
// jetzt das Pydantic-Modell auf der Backend-Seite.
//
// Verbindung:
//
// - In der Tauri-App liefert der Command ``get_backend_connection`` Port und
//   Sitzungsschlüssel (Dev: Port ``8000`` ohne Schlüssel).
// - Im reinen Browser-Dev (``npm run dev`` ohne Tauri) gilt
//   ``VITE_BACKEND_PORT``, default ``8000``, ohne Schlüssel.
//
// Anmeldung: ``api()`` und ``serverFetch()`` senden den Schlüssel im Header.
// ``<img src>``, Download-Links und WebSockets können keine Header setzen; sie
// bekommen eine signierte Adresse. Die Signatur gilt nur für genau diese
// Adresse, der Schlüssel selbst steht nie in einer URL.
//
// Wichtig: die Path-Keys in ``paths`` enthalten das ``/api/v1``-Praefix
// bereits (FastAPI emittiert die Routen so in ``openapi.json``). Der
// ``baseUrl`` setzt deshalb nur Origin (``http://127.0.0.1:<port>``),
// sonst entstünde ``…/api/v1/api/v1/generate``.

import createClient from 'openapi-fetch';

import type { paths } from './types';

const DEFAULT_DEV_PORT = 8000;

export interface BackendConnection {
  port: number;
  session: string | null;
}

let _connectionPromise: Promise<BackendConnection> | null = null;

async function resolveConnection(): Promise<BackendConnection> {
  if ('__TAURI_INTERNALS__' in window) {
    // Dynamic import, damit ``@tauri-apps/api`` im reinen Browser-Dev
    // nicht geladen werden muss (kein falsches globales Tauri-Objekt).
    const { invoke } = await import('@tauri-apps/api/core');
    return invoke<BackendConnection>('get_backend_connection');
  }
  const port = Number(import.meta.env.VITE_BACKEND_PORT) || DEFAULT_DEV_PORT;
  return { port, session: null };
}

/** Port und Sitzung des Backends. Wartet in der App, bis es gestartet ist;
 * ein Fehlschlag wird nicht gemerkt, der nächste Aufruf versucht es neu. */
export function backendConnection(): Promise<BackendConnection> {
  if (_connectionPromise === null) {
    _connectionPromise = resolveConnection().catch((err: unknown) => {
      _connectionPromise = null;
      throw err;
    });
  }
  return _connectionPromise;
}

function originOf(connection: BackendConnection): string {
  return `http://127.0.0.1:${connection.port}`;
}

function authHeaders(connection: BackendConnection): Record<string, string> {
  return connection.session === null
    ? {}
    : { Authorization: `Bearer ${connection.session}` };
}

/** Gegenstück zu ``backend.api.security.sign_target``. ``target`` ist Pfad
 * plus Query, genau so, wie er in der URL steht. */
export async function signTarget(
  session: string,
  method: 'GET' | 'WS',
  target: string,
): Promise<string> {
  const encoder = new TextEncoder();
  const key = await crypto.subtle.importKey(
    'raw',
    encoder.encode(session),
    { name: 'HMAC', hash: 'SHA-256' },
    false,
    ['sign'],
  );
  const digest = await crypto.subtle.sign('HMAC', key, encoder.encode(`${method}\n${target}`));
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, '0')).join('');
}

async function signed(
  connection: BackendConnection,
  method: 'GET' | 'WS',
  target: string,
): Promise<string> {
  if (connection.session === null) return target;
  const sig = await signTarget(connection.session, method, target);
  return `${target}${target.includes('?') ? '&' : '?'}sig=${sig}`;
}

let _clientPromise: Promise<ReturnType<typeof createClient<paths>>> | null = null;

/** Liefert den memoizierten ``openapi-fetch``-Client. */
export async function api(): Promise<ReturnType<typeof createClient<paths>>> {
  if (_clientPromise === null) {
    _clientPromise = backendConnection()
      .then((connection) =>
        createClient<paths>({
          baseUrl: originOf(connection),
          headers: authHeaders(connection),
        }),
      )
      .catch((err: unknown) => {
        _clientPromise = null;
        throw err;
      });
  }
  return _clientPromise;
}

/** ``fetch`` gegen das Backend mit Sitzungs-Header, für alles, was
 * ``openapi-fetch`` nicht abdeckt (Multipart). */
export async function serverFetch(
  serverRelativePath: string,
  init: RequestInit = {},
): Promise<Response> {
  const connection = await backendConnection();
  const headers = new Headers(init.headers);
  for (const [name, value] of Object.entries(authHeaders(connection))) {
    headers.set(name, value);
  }
  return fetch(`${originOf(connection)}${serverRelativePath}`, { ...init, headers });
}

/**
 * Baut aus einem Server-Pfad wie ``"/api/v1/preview/<job_id>"`` eine
 * vollständige, zum **Lesen** signierte URL für ``<img src>``, Download-Links
 * und ``fetch``-GETs. Query-Parameter gehören vorher in den Pfad: Danach
 * angehängte machen die Signatur ungültig.
 */
export async function resolveServerUrl(serverRelativePath: string): Promise<string> {
  const connection = await backendConnection();
  return `${originOf(connection)}${await signed(connection, 'GET', serverRelativePath)}`;
}

/**
 * Öffnet einen WebSocket auf ``/api/v1/progress/<job_id>``. Der Aufrufer
 * registriert ``onmessage``/``onclose``/``onerror`` selbst — wir geben
 * bewusst keine Promise-Variante zurück, weil die Events über Zeit
 * fliessen und sich schlecht in ein einzelnes ``await`` pressen lassen.
 */
export async function openProgressSocket(jobId: string): Promise<WebSocket> {
  const connection = await backendConnection();
  const target = await signed(connection, 'WS', `/api/v1/progress/${jobId}`);
  return new WebSocket(`ws://127.0.0.1:${connection.port}${target}`);
}
