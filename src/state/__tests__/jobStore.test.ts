// Tests für den Job-Store. Pattern aus ``previewStore.test.ts``: ``beforeEach``-Reset,
// Default-Werte, jeder Setter ändert die richtigen Felder, ``reset()`` stellt JOB_DEFAULTS wieder
// her. Zusatz:
// - Reroll-Sub-Setter werden separat geprüft (Haupt-State bleibt
//   während ``startReroll``/``rerollMarkRunning`` unangetastet).
// - ``rerollMarkDone`` schwappt **atomar**: Haupt-State auf ``done`` UND Sub-State auf ``idle`` in
//   einem einzigen ``set``.
// - ``formLockedFromStatus`` Tabellen-Test für alle sieben Hauptzustände.

import { beforeEach, describe, expect, it } from 'vitest';

import {
  JOB_DEFAULTS,
  formLockedFromStatus,
  useJobStore,
  type PipelineStatus,
} from '../jobStore';

describe('jobStore', () => {
  beforeEach(() => {
    useJobStore.getState().reset();
  });

  it('startet mit den Defaults (pipeline.idle + reroll.idle)', () => {
    const s = useJobStore.getState();
    expect(s.pipeline).toEqual({ kind: 'idle' });
    expect(s.reroll).toEqual({ kind: 'idle' });
  });

  it('markStarting setzt pipeline auf starting', () => {
    useJobStore.getState().markStarting();
    expect(useJobStore.getState().pipeline).toEqual({ kind: 'starting' });
  });

  it('markRunning setzt pipeline mit jobId/current/total/phase', () => {
    useJobStore.getState().markRunning('job-abc', 42, 200, 'quilting');
    expect(useJobStore.getState().pipeline).toEqual({
      kind: 'running',
      jobId: 'job-abc',
      current: 42,
      total: 200,
      phase: 'quilting',
    });
  });

  it('markCancelling setzt pipeline auf cancelling mit jobId', () => {
    useJobStore.getState().markCancelling('job-abc');
    expect(useJobStore.getState().pipeline).toEqual({
      kind: 'cancelling',
      jobId: 'job-abc',
    });
  });

  it('markDone setzt pipeline mit previewSrc/downloadSrc', () => {
    useJobStore.getState().markDone('job-abc', '/p.jpg', '/r.png');
    expect(useJobStore.getState().pipeline).toEqual({
      kind: 'done',
      jobId: 'job-abc',
      previewSrc: '/p.jpg',
      downloadSrc: '/r.png',
    });
  });

  it('markCancelled setzt pipeline auf cancelled mit jobId', () => {
    useJobStore.getState().markCancelled('job-abc');
    expect(useJobStore.getState().pipeline).toEqual({
      kind: 'cancelled',
      jobId: 'job-abc',
    });
  });

  it('markError mit jobId setzt pipeline auf error', () => {
    useJobStore.getState().markError('job-abc', 'boom');
    expect(useJobStore.getState().pipeline).toEqual({
      kind: 'error',
      jobId: 'job-abc',
      message: 'boom',
    });
  });

  it('markError mit jobId=null (Start-Phase-Fehler) ist erlaubt', () => {
    useJobStore.getState().markError(null, 'POST /generate failed');
    expect(useJobStore.getState().pipeline).toEqual({
      kind: 'error',
      jobId: null,
      message: 'POST /generate failed',
    });
  });

  it('reset stellt beide Sub-States auf idle zurueck', () => {
    useJobStore.getState().markRunning('j1', 10, 100, 'patches');
    useJobStore.getState().startReroll();
    useJobStore.getState().reset();
    expect(useJobStore.getState()).toMatchObject(JOB_DEFAULTS);
  });

  describe('Reroll-Sub-State', () => {
    it('startReroll setzt nur reroll, pipeline bleibt unangetastet', () => {
      useJobStore.getState().markDone('j1', '/p.jpg', '/r.png');
      useJobStore.getState().startReroll();
      const s = useJobStore.getState();
      expect(s.pipeline).toEqual({
        kind: 'done',
        jobId: 'j1',
        previewSrc: '/p.jpg',
        downloadSrc: '/r.png',
      });
      expect(s.reroll).toEqual({ kind: 'starting' });
    });

    it('rerollMarkRunning haelt Haupt-State auf done', () => {
      useJobStore.getState().markDone('j1', '/p.jpg', '/r.png');
      useJobStore.getState().startReroll();
      useJobStore.getState().rerollMarkRunning('j2', 5, 100, 'quilting');
      const s = useJobStore.getState();
      expect(s.pipeline.kind).toBe('done');
      expect(s.reroll).toEqual({
        kind: 'running',
        jobId: 'j2',
        current: 5,
        total: 100,
        phase: 'quilting',
      });
    });

    it('rerollMarkDone schwappt atomar (pipeline → done, reroll → idle)', () => {
      useJobStore.getState().markDone('j1', '/p1.jpg', '/r1.png');
      useJobStore.getState().startReroll();
      useJobStore.getState().rerollMarkRunning('j2', 50, 100, 'quilting');
      useJobStore.getState().rerollMarkDone('j2', '/p2.jpg', '/r2.png');
      const s = useJobStore.getState();
      expect(s.pipeline).toEqual({
        kind: 'done',
        jobId: 'j2',
        previewSrc: '/p2.jpg',
        downloadSrc: '/r2.png',
      });
      expect(s.reroll).toEqual({ kind: 'idle' });
    });

    it('rerollMarkError haelt Haupt-State auf done', () => {
      useJobStore.getState().markDone('j1', '/p.jpg', '/r.png');
      useJobStore.getState().startReroll();
      useJobStore.getState().rerollMarkError('WebSocket-Fehler während Reroll');
      const s = useJobStore.getState();
      expect(s.pipeline.kind).toBe('done');
      expect(s.reroll).toEqual({
        kind: 'error',
        message: 'WebSocket-Fehler während Reroll',
      });
    });

    it('rerollCancel setzt reroll auf idle, Haupt-State bleibt', () => {
      useJobStore.getState().markDone('j1', '/p.jpg', '/r.png');
      useJobStore.getState().startReroll();
      useJobStore.getState().rerollMarkRunning('j2', 5, 100, 'quilting');
      useJobStore.getState().rerollCancel();
      const s = useJobStore.getState();
      expect(s.pipeline.kind).toBe('done');
      expect(s.reroll).toEqual({ kind: 'idle' });
    });
  });

  describe('formLockedFromStatus', () => {
    const cases: Array<[PipelineStatus, boolean]> = [
      [{ kind: 'idle' }, false],
      [{ kind: 'starting' }, true],
      [
        { kind: 'running', jobId: 'j', current: 1, total: 2, phase: 'x' },
        true,
      ],
      [{ kind: 'cancelling', jobId: 'j' }, true],
      [
        { kind: 'done', jobId: 'j', previewSrc: '/p', downloadSrc: '/r' },
        false,
      ],
      [{ kind: 'cancelled', jobId: 'j' }, false],
      [{ kind: 'error', jobId: 'j', message: 'm' }, false],
    ];

    it.each(cases)('locked fuer %j ist %s', (status, expected) => {
      expect(formLockedFromStatus(status)).toBe(expected);
    });
  });
});
