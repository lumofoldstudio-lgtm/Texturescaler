import { useEffect, useMemo, useRef, useState } from 'react';

import { api, backendConnection, openProgressSocket, resolveServerUrl } from '../api/client';
import type { components } from '../api/types';
import { useInputStore } from '../state/inputStore';
import { useJobStore } from '../state/jobStore';
import { useUiStore } from '../state/uiStore';
import { buildGenerateRequest, type GenerateRequestBody } from '../lib/buildRequest';
import { loadLastPaths } from '../lib/persistence';
import { nextSeed } from '../lib/seed';
import { buildWsHandler, type WsHandlerSetters } from '../lib/wsHandlers';

import { ComposerPanel } from './composer/ComposerPanel';
import { DropZone } from './drop_zone/DropZone';
import { Footer, type HealthStatus } from './Footer';
import { LibraryPanel } from './library/LibraryPanel';
import { ParameterPanel, useFormValid } from './parameter_panel/ParameterPanel';
import { PreviewPanel } from './preview/PreviewPanel';
import { SourcePreview } from './source_preview/SourcePreview';
import { StartTile } from './start/StartTile';
import { Subheader } from './Subheader';
import { TilesPanel } from './tiles/TilesPanel';
import { TilesQPanel } from './tilesQ/TilesQPanel';
import { TopBar } from './TopBar';
import { WorkflowPanel } from './workflow/WorkflowPanel';
import styles from './AppShell.module.css';

// Generieren-Modus konsumiert beliebige Source-Dateien direkt (Direct-Drop-Pfad zurück). Der
// ``DropZone``-Mount im Generieren-Zweig ist wieder aktiv; der Composer-Adopt-Pfad
// (``handleAdoptMaster``, ``fetchAdoptedMaster``) ist raus — Composer und Generieren teilen kein
// State mehr.
//
// ``PipelineStatus`` lebt im ``jobStore``; AppShell hält nur noch ``socketRef`` + ``health`` als
// lokalen State.
//
// Inline-Buttons/Status-Texte leben in ``WorkflowPanel``; AppShell reicht die imperativen Handler
// durch. Form-Lock wird in DropZone und Parameter-Feldern selbst gelesen (``useFormLocked()``).
//
// Reroll-Pfad. Der ``ws.onmessage``-Body lebt in der reinen Lib-Funktion ``buildWsHandler``;
// Generieren- und Reroll-Pfad übergeben jeweils ihre eigenen Setter aus dem ``jobStore``.

type GenerateResponse = components['schemas']['GenerateResponse'];

async function probeHealth(setStatus: (s: HealthStatus) => void): Promise<void> {
  const tauri = '__TAURI_INTERNALS__' in window;
  let port: number;
  try {
    ({ port } = await backendConnection());
  } catch (err) {
    setStatus({
      kind: 'error',
      stage: 'invoke-port',
      message: err instanceof Error ? err.message : String(err),
      tauri,
    });
    return;
  }

  const url = `http://127.0.0.1:${port}/api/v1/health`;

  try {
    const client = await api();
    const result = await client.GET('/api/v1/health');
    if (result.data === undefined) {
      setStatus({
        kind: 'error',
        stage: 'fetch',
        message: `HTTP ${result.response.status} ${result.response.statusText}`,
        tauri,
        port,
        url,
      });
      return;
    }
    setStatus({ kind: 'ok', version: result.data.version });
  } catch (err) {
    setStatus({
      kind: 'error',
      stage: 'fetch',
      message: err instanceof Error ? err.message : String(err),
      tauri,
      port,
      url,
    });
  }
}

async function startGenerate(
  file: Blob,
  filename: string,
  params: GenerateRequestBody,
): Promise<GenerateResponse> {
  const client = await api();
  const formData = new FormData();
  formData.append('source', file, filename);
  formData.append('params', JSON.stringify(params));

  // openapi-fetch erlaubt für multipart einen eigenen ``bodySerializer``.
  // Der ``body``-Cast ist nötig, weil das generierte Typenmodell die
  // beiden Felder als ``string`` erwartet (so liefert FastAPI die
  // Multipart-Body-Spec).
  const { data, error, response } = await client.POST('/api/v1/generate', {
    body: {
      source: '' as unknown as string,
      params: '' as unknown as string,
    },
    bodySerializer: () => formData,
  });
  if (error !== undefined || data === undefined) {
    const status = response.status;
    // RFC-7807-Body ausschlachten (``detail``) — der Backend-Endpoint
    // liefert bei 400/422 ein strukturiertes Error-Body, das wir bisher
    // verschluckt haben. Sichtbarmachen ist die ganze Änderung.
    let detail: string | undefined;
    try {
      const body = (error ?? {}) as { detail?: unknown };
      if (typeof body.detail === 'string') {
        detail = body.detail;
      }
    } catch {
      /* error war kein Objekt — Status bleibt die einzige Info. */
    }
    const suffix = detail !== undefined ? ` — ${detail}` : '';
    throw new Error(`POST /generate fehlgeschlagen (HTTP ${status})${suffix}`);
  }
  return data;
}

/**
 * Setter-Adapter für den Haupt-Lifecycle. ``markDone`` aus dem Store
 * erwartet absolute ``<img src>``-URLs; der WS-Handler liefert aber
 * Server-relative Pfade aus ``DoneEvent.preview_url``. Der Adapter
 * macht das ``resolveServerUrl``-Double-Fetch und ruft dann den
 * eigentlichen Setter.
 */
function buildMainSetters(): WsHandlerSetters {
  return {
    markRunning: (jobId, current, total, phase) =>
      useJobStore.getState().markRunning(jobId, current, total, phase),
    markDone: (jobId, previewUrl, resultUrl) => {
      void Promise.all([resolveServerUrl(previewUrl), resolveServerUrl(resultUrl)]).then(
        ([previewSrc, downloadSrc]) => {
          useJobStore.getState().markDone(jobId, previewSrc, downloadSrc);
        },
      );
    },
    markCancelled: (jobId) => useJobStore.getState().markCancelled(jobId),
    markError: (jobId, message) => useJobStore.getState().markError(jobId, message),
  };
}

/**
 * Setter-Adapter für den Reroll-Sub-State. ``markDone`` schwappt atomar in ``pipeline.done`` +
 * ``reroll.idle`` (Atomic-Swap, siehe jobStore-Doku). ``markCancelled`` mapped auf
 * ``rerollCancel()``: der Sub-State fällt zurück auf ``idle``, der Haupt-State (``done``) bleibt
 * unangetastet — alte Preview bleibt sichtbar. ``markError`` mapped auf ``rerollMarkError()`` und
 * verliert die ``jobId`` bewusst (Sub-State hält keine Job-ID im Error-Zweig — ist optisch im UI
 * nicht nötig, der Haupt-Job-Stamp läuft weiter).
 */
function buildRerollSetters(): WsHandlerSetters {
  return {
    markRunning: (jobId, current, total, phase) =>
      useJobStore.getState().rerollMarkRunning(jobId, current, total, phase),
    markDone: (jobId, previewUrl, resultUrl) => {
      void Promise.all([resolveServerUrl(previewUrl), resolveServerUrl(resultUrl)]).then(
        ([previewSrc, downloadSrc]) => {
          useJobStore.getState().rerollMarkDone(jobId, previewSrc, downloadSrc);
        },
      );
    },
    markCancelled: () => useJobStore.getState().rerollCancel(),
    markError: (_jobId, message) => useJobStore.getState().rerollMarkError(message),
  };
}

export function AppShell() {
  const [health, setHealth] = useState<HealthStatus>({ kind: 'loading' });
  const pipeline = useJobStore((s) => s.pipeline);
  const reroll = useJobStore((s) => s.reroll);
  const mode = useUiStore((s) => s.mode);
  const socketRef = useRef<WebSocket | null>(null);
  const formValid = useFormValid();
  // Submit-Snapshot zieht den Form-State per Selector — der Hook
  // re-rendert AppShell bei jeder relevanten Änderung, was für
  // den ``disabled``-Zustand des Knopfs notwendig ist.
  const sourceFile = useInputStore((s) => s.source_file);

  // Source-Object-URL für die Vergleichs-Ansicht. Eigener Lifecycle neben dem DropZone-Thumbnail
  // (das hat seinen eigenen URL); wird beim Datei-Wechsel oder Unmount sauber revoked.
  const sourceObjectUrl = useMemo(() => {
    if (sourceFile === null) return null;
    return URL.createObjectURL(sourceFile);
  }, [sourceFile]);
  useEffect(() => {
    return () => {
      if (sourceObjectUrl !== null) URL.revokeObjectURL(sourceObjectUrl);
    };
  }, [sourceObjectUrl]);

  useEffect(() => {
    let cancelled = false;
    const safeSet = (s: HealthStatus) => {
      if (!cancelled) setHealth(s);
    };
    void probeHealth(safeSet);
    return () => {
      cancelled = true;
    };
  }, []);

  // Persistenz beim Mount lesen und auf die Stores anwenden. Browser-Dev liefert ``null`` (kein
  // Tauri-FS) und überlässt die Defaults aus den Store-Initialisierern. Persistiert werden nur
  // ``last_mode`` und ``d4_augmentation`` (vgl. ``persistence.ts``).
  useEffect(() => {
    let cancelled = false;
    void (async () => {
      const persisted = await loadLastPaths();
      if (cancelled || persisted === null) return;
      useUiStore.getState().setActiveTab(persisted.last_mode);
      useInputStore.getState().setD4Augmentation(persisted.d4_augmentation);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  useEffect(() => {
    return () => {
      socketRef.current?.close();
    };
  }, []);

  // Undo/Redo-Hotkeys sind weg — der Single-Tile-Composer hat keine Undo-Historie für
  // Pan/Zoom/Compose.

  const handleRunPipeline = async (): Promise<void> => {
    if (sourceFile === null) return;
    useJobStore.getState().markStarting();
    let jobId: string | null = null;
    try {
      // 1) Source-Blob kommt aus dem inputStore (von der DropZone gefüllt). Test-Sample-Fallback
      //    ist raus.
      const params = buildGenerateRequest(useInputStore.getState());
      const job = await startGenerate(sourceFile, sourceFile.name, params);
      jobId = job.job_id;
      useJobStore.getState().markRunning(job.job_id, 0, 1, 'starting');

      // 3) WebSocket-Subscribe.
      const ws = await openProgressSocket(job.job_id);
      socketRef.current = ws;

      ws.onmessage = buildWsHandler({
        jobId: job.job_id,
        setters: buildMainSetters(),
        onTerminal: () => ws.close(),
      });
      ws.onerror = () => {
        useJobStore
          .getState()
          .markError(job.job_id, 'WebSocket-Fehler (Verbindung verloren)');
      };
    } catch (err) {
      const message = err instanceof Error ? err.message : String(err);
      useJobStore.getState().markError(jobId, message);
    }
  };

  const handleCancel = (): void => {
    const current = useJobStore.getState().pipeline;
    if (current.kind !== 'running') return;
    socketRef.current?.send(JSON.stringify({ type: 'cancel' }));
    useJobStore.getState().markCancelling(current.jobId);
  };

  const handleReset = (): void => {
    socketRef.current?.close();
    socketRef.current = null;
    useJobStore.getState().reset();
  };

  const handleReroll = async (): Promise<void> => {
    if (sourceFile === null) {
      useJobStore.getState().rerollMarkError('Source-Datei verloren');
      return;
    }
    // 1) Alten Socket sauber zumachen — Cancel-Frame fire-and-forget,
    //    auch wenn der alte Job längst done ist (kein Schaden; das
    //    Backend ignoriert den Frame bei Terminal-Jobs).
    try {
      socketRef.current?.send(JSON.stringify({ type: 'cancel' }));
    } catch {
      /* WS bereits zu */
    }
    socketRef.current?.close();
    socketRef.current = null;

    // 2) Neuer Seed, in inputStore eintragen (SeedField re-rendert
    //    sofort, der User sieht den neuen Würfelwert).
    const newSeed = nextSeed();
    useInputStore.getState().setSeed(newSeed);

    // 3) Reroll-Sub-State starten — Haupt-State (``done``) bleibt bewusst stehen, alte Preview
    //    bleibt sichtbar.
    useJobStore.getState().startReroll();

    // 4) Identischer Start-Flow wie Generieren, nur mit
    //    Reroll-Settern.
    try {
      const params = buildGenerateRequest(useInputStore.getState());
      const job = await startGenerate(sourceFile, sourceFile.name, params);
      useJobStore.getState().rerollMarkRunning(job.job_id, 0, 1, 'starting');
      const ws = await openProgressSocket(job.job_id);
      socketRef.current = ws;
      ws.onmessage = buildWsHandler({
        jobId: job.job_id,
        setters: buildRerollSetters(),
        onTerminal: () => ws.close(),
      });
      ws.onerror = () => {
        useJobStore
          .getState()
          .rerollMarkError('WebSocket-Fehler während Würfeln');
      };
    } catch (err) {
      useJobStore
        .getState()
        .rerollMarkError(err instanceof Error ? err.message : String(err));
    }
  };

  // Direkt-Lade-Pfad für die Generieren-Start-Kachel — spiegelt das Verhalten der ``DropZone``.
  // ``loadSourceFile`` leert dabei beide cm-Maß-Paare, damit der User die realen Maße selbst
  // eingibt.
  const handleGenerateFile = (file: File): void => {
    useInputStore.getState().loadSourceFile(file);
  };

  const handleRerollCancel = (): void => {
    const current = useJobStore.getState().reroll;
    if (current.kind !== 'running' && current.kind !== 'starting') return;
    // ``cancel``-Frame an das Backend; der ``cancelled``-Antwort-Frame schwappt im Reroll-Handler
    // auf ``rerollCancel()`` und der Sub-State fällt auf ``idle`` zurück. Bis dahin ist der
    // Reroll-Cancel-Button im UI weiter sichtbar — Latenz ist im Smoke ≤ 1 s.
    try {
      socketRef.current?.send(JSON.stringify({ type: 'cancel' }));
    } catch {
      /* WS bereits zu — wir können den Sub-State trotzdem optimistisch
         auf idle ziehen, sonst bleibt der Button hängen. */
      useJobStore.getState().rerollCancel();
    }
  };

  return (
    <div className={styles.shell}>
      <div className={styles.header}>
        <TopBar />
      </div>
      <div className={styles.subheader}>
        <Subheader />
      </div>
      <main className={styles.main}>
        {mode === 'library' && (
          <div className={styles.libraryContainer}>
            <LibraryPanel />
          </div>
        )}
        {mode === 'generate' && (
          <div className={styles.generateLayout}>
            <section className={styles.generateParams}>
              <h2 className={styles.subTitle}>Eingabe</h2>
              <ParameterPanel />
              <WorkflowPanel
                onGenerate={() => void handleRunPipeline()}
                onCancel={handleCancel}
                onReset={handleReset}
                onReroll={() => void handleReroll()}
                onRerollCancel={handleRerollCancel}
                healthOk={health.kind === 'ok'}
                formValid={formValid}
                sourceFile={sourceFile}
              />
            </section>
            <div className={styles.generateCanvas}>
              {sourceFile === null ? (
                <StartTile
                  title="Textur hierher ziehen"
                  subtitle="oder eine Datei zum Vergrößern auswählen"
                  pikto={{ mode: 'quilting', variant: 'a' }}
                  onFile={handleGenerateFile}
                />
              ) : (
                <>
                  <DropZone />
                  <SourcePreview />
                </>
              )}
            </div>
            {pipeline.kind === 'done' && (
              <PreviewPanel
                previewSrc={pipeline.previewSrc}
                downloadSrc={pipeline.downloadSrc}
                sourceObjectUrl={sourceObjectUrl}
                jobId={pipeline.jobId}
                rerollActive={reroll.kind !== 'idle'}
              />
            )}
          </div>
        )}
        {mode === 'compose' && (
          <div className={styles.composeContainer}>
            <ComposerPanel />
          </div>
        )}
        {mode === 'tiles' && (
          <div className={styles.composeContainer}>
            <TilesPanel />
          </div>
        )}
        {mode === 'tilesQ' && (
          <div className={styles.composeContainer}>
            <TilesQPanel />
          </div>
        )}
      </main>
      <div className={styles.footer}>
        <Footer health={health} />
      </div>
    </div>
  );
}
