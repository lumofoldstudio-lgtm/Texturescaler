// Tests für den WebSocket-Handler-Factory.
//
// Deckt alle vier Event-Typen (progress/done/cancelled/error) ab,
// dazu zwei Negativ-Pfade (ungültiges JSON; fremdes Frame-Format)
// und die ``onTerminal``-Lebens-Signale für done/cancelled/error.

import { describe, expect, it, vi } from 'vitest';

import { buildWsHandler, type WsHandlerSetters } from '../wsHandlers';

function buildSpies() {
  const setters: WsHandlerSetters = {
    markRunning: vi.fn(),
    markDone: vi.fn(),
    markCancelled: vi.fn(),
    markError: vi.fn(),
  };
  const onTerminal = vi.fn<() => void>();
  return { setters, onTerminal };
}

function makeEvent(payload: unknown): MessageEvent {
  return { data: JSON.stringify(payload) } as MessageEvent;
}

describe('buildWsHandler', () => {
  it('progress → markRunning, kein onTerminal', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler(makeEvent({ type: 'progress', current: 12, total: 100, phase: 'quilting' }));
    expect(setters.markRunning).toHaveBeenCalledWith('job-1', 12, 100, 'quilting');
    expect(setters.markDone).not.toHaveBeenCalled();
    expect(onTerminal).not.toHaveBeenCalled();
  });

  it('done → markDone mit Server-Urls + onTerminal', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler(
      makeEvent({
        type: 'done',
        preview_url: '/api/v1/preview/job-1',
        result_url: '/api/v1/result/job-1',
      }),
    );
    expect(setters.markDone).toHaveBeenCalledWith(
      'job-1',
      '/api/v1/preview/job-1',
      '/api/v1/result/job-1',
    );
    expect(onTerminal).toHaveBeenCalledOnce();
  });

  it('cancelled → markCancelled + onTerminal', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler(makeEvent({ type: 'cancelled' }));
    expect(setters.markCancelled).toHaveBeenCalledWith('job-1');
    expect(onTerminal).toHaveBeenCalledOnce();
  });

  it('error mit problem.detail → markError mit Detail-Message + onTerminal', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler(
      makeEvent({
        type: 'error',
        problem: { title: 'X', detail: 'kaputt' },
      }),
    );
    expect(setters.markError).toHaveBeenCalledWith('job-1', 'kaputt');
    expect(onTerminal).toHaveBeenCalledOnce();
  });

  it('error ohne problem-Feld → markError mit Fallback-Message', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler(makeEvent({ type: 'error' }));
    expect(setters.markError).toHaveBeenCalledWith('job-1', 'Unbekannter Fehler');
    expect(onTerminal).toHaveBeenCalledOnce();
  });

  it('ungueltiges JSON wird stumm verworfen', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler({ data: 'not-json' } as MessageEvent);
    expect(setters.markRunning).not.toHaveBeenCalled();
    expect(setters.markDone).not.toHaveBeenCalled();
    expect(setters.markCancelled).not.toHaveBeenCalled();
    expect(setters.markError).not.toHaveBeenCalled();
    expect(onTerminal).not.toHaveBeenCalled();
  });

  it('fremder Frame-Typ wird ignoriert', () => {
    const { setters, onTerminal } = buildSpies();
    const handler = buildWsHandler({ jobId: 'job-1', setters, onTerminal });
    handler(makeEvent({ type: 'mystery', payload: 42 }));
    expect(setters.markRunning).not.toHaveBeenCalled();
    expect(setters.markDone).not.toHaveBeenCalled();
    expect(setters.markCancelled).not.toHaveBeenCalled();
    expect(setters.markError).not.toHaveBeenCalled();
    expect(onTerminal).not.toHaveBeenCalled();
  });
});
