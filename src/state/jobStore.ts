// Job-Lifecycle-State (Zustand-Store).
//
// Vierter Zustand-Store neben ``inputStore`` (Pipeline-Eingabe), ``uiStore`` (Form-UI-Tabs) und
// ``previewStore`` (Zoom/Pan/View-Mode). Löst die Insel in AppShell auf, wo Pipeline-Status
// bisher als lokaler ``useState<PipelineStatus>`` lebte.
//
// Zwei parallele Discriminated Unions:
// - ``pipeline`` — Haupt-Lifecycle (idle → starting → running → done/
//   cancelled/error). Sieben Varianten 1:1 aus dem heutigen AppShell.
// - ``reroll`` — Sub-State, der nur während eines Rerolls aktiv ist. Sitzt parallel zum
//   Haupt-State, damit während des Rerolls die alte Preview (``pipeline.kind === 'done'``)
//   sichtbar bleibt, bis der neue Job done meldet. ``rerollMarkDone`` schwappt **atomar** in
//   ``markDone(...) + reroll.idle`` (einziger ``set(...)``-Aufruf, damit React keinen Tweenstate
//   zwischen Haupt- und Sub-State sieht).
//
// Persistenz: bewusst keine (analog ``previewStore``). Job-State lebt
// nur für die laufende App-Session; ein App-Restart startet im
// ``idle``-Zustand.
//
// Import-Regel: ``state → api, state, lib``. Aktuell kein Import aus ``api`` nötig
// (Discriminated-Union hält keine API-Typen).
//
// Lifecycle der WebSocket-/Fetch-Aufrufe bleibt **bewusst** in AppShell: WebSocket-Handles sind
// imperative Object-Identity, kein reactive State.

import { create } from 'zustand';

export type PipelineStatus =
  | { kind: 'idle' }
  | { kind: 'starting' }
  | { kind: 'running'; jobId: string; current: number; total: number; phase: string }
  | { kind: 'cancelling'; jobId: string }
  | { kind: 'done'; jobId: string; previewSrc: string; downloadSrc: string }
  | { kind: 'cancelled'; jobId: string }
  | { kind: 'error'; jobId: string | null; message: string };

export type RerollStatus =
  | { kind: 'idle' }
  | { kind: 'starting' }
  | { kind: 'running'; jobId: string; current: number; total: number; phase: string }
  | { kind: 'error'; message: string };

export interface JobState {
  pipeline: PipelineStatus;
  reroll: RerollStatus;
}

export interface JobActions {
  // Haupt-Setter.
  markStarting: () => void;
  markRunning: (jobId: string, current: number, total: number, phase: string) => void;
  markCancelling: (jobId: string) => void;
  markDone: (jobId: string, previewSrc: string, downloadSrc: string) => void;
  markCancelled: (jobId: string) => void;
  markError: (jobId: string | null, message: string) => void;
  reset: () => void;
  // Reroll-Sub-Setter. ``startReroll()`` setzt nur den Sub-State — der Haupt-State (``done``)
  // bleibt unangetastet, damit die alte Preview sichtbar bleibt.
  startReroll: () => void;
  rerollMarkRunning: (jobId: string, current: number, total: number, phase: string) => void;
  rerollMarkDone: (jobId: string, previewSrc: string, downloadSrc: string) => void;
  rerollMarkError: (message: string) => void;
  rerollCancel: () => void;
}

export const JOB_DEFAULTS: JobState = {
  pipeline: { kind: 'idle' },
  reroll: { kind: 'idle' },
};

/**
 * Form-Lock-Prüfung. Pure-Funktion, damit Tests sie ohne Store-Instanz aufrufen können. Liefert
 * ``true``, wenn die Form-Felder + DropZone deaktiviert sein sollen.
 */
export function formLockedFromStatus(status: PipelineStatus): boolean {
  return (
    status.kind === 'starting' ||
    status.kind === 'running' ||
    status.kind === 'cancelling'
  );
}

export const useJobStore = create<JobState & JobActions>((set) => ({
  ...JOB_DEFAULTS,
  markStarting: () => set({ pipeline: { kind: 'starting' } }),
  markRunning: (jobId, current, total, phase) =>
    set({ pipeline: { kind: 'running', jobId, current, total, phase } }),
  markCancelling: (jobId) => set({ pipeline: { kind: 'cancelling', jobId } }),
  markDone: (jobId, previewSrc, downloadSrc) =>
    set({ pipeline: { kind: 'done', jobId, previewSrc, downloadSrc } }),
  markCancelled: (jobId) => set({ pipeline: { kind: 'cancelled', jobId } }),
  markError: (jobId, message) => set({ pipeline: { kind: 'error', jobId, message } }),
  reset: () => set(JOB_DEFAULTS),
  startReroll: () => set({ reroll: { kind: 'starting' } }),
  rerollMarkRunning: (jobId, current, total, phase) =>
    set({ reroll: { kind: 'running', jobId, current, total, phase } }),
  // Atomarer Swap: Haupt-State auf ``done`` UND Sub-State auf ``idle``
  // in einem einzigen ``set(...)``-Aufruf — Zustand notifiziert
  // Subscriber genau einmal, kein Render mit Misch-State.
  rerollMarkDone: (jobId, previewSrc, downloadSrc) =>
    set({
      pipeline: { kind: 'done', jobId, previewSrc, downloadSrc },
      reroll: { kind: 'idle' },
    }),
  rerollMarkError: (message) => set({ reroll: { kind: 'error', message } }),
  rerollCancel: () => set({ reroll: { kind: 'idle' } }),
}));

/**
 * Hook für die Form-Lock-UX. Liefert ``true`` während ``starting``, ``running``, ``cancelling``
 * — DropZone und alle Parameter-Felder deaktivieren in diesen Zuständen.
 *
 * Lebt im Store-Modul, weil das die einzige Quelle der Status-Wahrheit
 * ist. Konsumenten lesen den Hook direkt; die pure Funktion
 * ``formLockedFromStatus`` ist für Tests und Edge-Cases (z. B. wenn
 * man eine Statussnapshot-Variable hat, ohne den Store zu rufen).
 */
export function useFormLocked(): boolean {
  return useJobStore((s) => formLockedFromStatus(s.pipeline));
}
