// WebSocket-Message-Handler-Fabrik.
//
// Extrahiert aus dem alten Inline-Handler in ``src/ui/AppShell.tsx`` (Stand, Zeilen 202-235).
// Beide Lifecycle-Pfade — Generieren (Haupt-State) und Reroll (Sub-State) — sprechen dasselbe
// Backend-Protokoll, brauchen aber jeweils eigene Setter (``markRunning`` vs.
// ``rerollMarkRunning`` usw.). Statt den Handler-Body zu duplizieren, baut diese Fabrik einen
// reinen ``(event: MessageEvent) => void``, dem die vier Setter als Konfiguration mitgegeben
// werden.
//
// Schicht-Einordnung: ``src/lib/`` — pure Funktion ohne State, ohne
// React-Hooks, ohne Store-Import. Aufrufer reichen die Setter aus
// dem ``jobStore`` durch (typed-Aliase unten), damit eslint-
// boundaries glücklich bleibt (``lib`` darf nur ``lib`` importieren).
//
// Der zweite Parameter ``onTerminal`` signalisiert dem Aufrufer
// (AppShell), dass die Server-Sequenz vorbei ist und der Socket
// geschlossen werden kann; das hatte im alten Inline-Handler die
// Form ``ws.close()`` direkt im jeweiligen Branch.
//
// Auf einen ``ResolvedUrlPair`` warten wir nicht — die ``done``-
// Variante reicht die rohen Server-Pfade weiter und überlässt es
// dem Aufrufer (AppShell), sie mit ``resolveServerUrl`` zu
// absoluten ``<img src>``-URLs zu machen. Das hält das Lib-Modul
// frei von api-Imports.

/** Setter-Trio (running/done) + Terminal-Setter (cancelled/error). */
export interface WsHandlerSetters {
  markRunning: (jobId: string, current: number, total: number, phase: string) => void;
  markDone: (jobId: string, previewUrl: string, resultUrl: string) => void;
  markCancelled: (jobId: string) => void;
  markError: (jobId: string | null, message: string) => void;
}

/**
 * Discriminated Union der vom Backend per WebSocket emittierten
 * Events. Spiegelt die Pydantic-Modelle in
 * ``backend/api/schemas/progress.py``. ``unknown``-Felder werden
 * defensiv abgefangen — fremde Frames werden ignoriert.
 */
type ProgressEvent =
  | { type: 'progress'; current: number; total: number; phase: string }
  | { type: 'done'; preview_url: string; result_url: string }
  | { type: 'cancelled' }
  | { type: 'error'; problem?: { title?: string; detail?: string } };

function parseEvent(raw: unknown): ProgressEvent | null {
  if (typeof raw !== 'object' || raw === null || !('type' in raw)) return null;
  const tagged = raw as { type: unknown };
  if (typeof tagged.type !== 'string') return null;
  return raw as ProgressEvent;
}

export interface BuildWsHandlerOptions {
  /** Job-ID, die das Backend in ``POST /generate`` vergeben hat —
   *  Setter wollen sie als ersten Parameter. */
  jobId: string;
  setters: WsHandlerSetters;
  /** Wird gerufen, sobald ein Terminal-Frame (done/cancelled/error)
   *  angekommen ist; AppShell nutzt das, um den ``socketRef`` zu
   *  schließen. */
  onTerminal: () => void;
}

/**
 * Baut einen ``onmessage``-Handler, der die vier vom Backend
 * gesendeten Frame-Typen auf die jeweils passenden Setter mapped.
 * Fremde Frames werden geschluckt; ungültiges JSON ebenfalls.
 *
 * ``done.preview_url`` und ``done.result_url`` kommen als
 * Server-relative Pfade (``/api/v1/preview/<id>``) — der Aufrufer
 * muss sie ggf. über ``resolveServerUrl`` zu absoluten ``<img
 * src>``-URLs erweitern, **bevor** er ``markDone`` ruft. Damit dies
 * im Aufrufer klar wird, dokumentiert die ``markDone``-Signatur in
 * ``WsHandlerSetters`` die Parameter ausdrücklich als "Url".
 */
export function buildWsHandler(opts: BuildWsHandlerOptions): (event: MessageEvent) => void {
  const { jobId, setters, onTerminal } = opts;

  return (event: MessageEvent) => {
    let raw: unknown;
    try {
      raw = JSON.parse(event.data as string);
    } catch {
      return;
    }
    const ev = parseEvent(raw);
    if (ev === null) return;

    if (ev.type === 'progress') {
      setters.markRunning(jobId, ev.current, ev.total, ev.phase);
      return;
    }
    if (ev.type === 'done') {
      setters.markDone(jobId, ev.preview_url, ev.result_url);
      onTerminal();
      return;
    }
    if (ev.type === 'cancelled') {
      setters.markCancelled(jobId);
      onTerminal();
      return;
    }
    if (ev.type === 'error') {
      const msg = ev.problem?.detail ?? ev.problem?.title ?? 'Unbekannter Fehler';
      setters.markError(jobId, msg);
      onTerminal();
      return;
    }
  };
}
