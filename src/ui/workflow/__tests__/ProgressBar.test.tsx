// Render-Tests für den HTML5-``<progress>``-Balken. Zusätzlich der ``source='reroll'``-Pfad:
// dieselbe Komponente liest den Reroll-Sub-State, mit eigenem Start-Label und ohne
// ``cancelling``-Variante.
//
// Die ProgressBar liest den State direkt aus dem ``jobStore``;
// jeder Test setzt den passenden Setter und prüft die DOM-Ausgabe.

import '@testing-library/jest-dom/vitest';

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import { useJobStore } from '../../../state/jobStore';
import { ProgressBar } from '../ProgressBar';

beforeEach(() => {
  useJobStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useJobStore.getState().reset();
});

describe('ProgressBar (source=main, default)', () => {
  it('idle: rendert nichts (null)', () => {
    const { container } = render(<ProgressBar />);
    expect(container.firstChild).toBeNull();
  });

  it('starting: indeterminate <progress> ohne value, Start-Text', () => {
    useJobStore.getState().markStarting();
    render(<ProgressBar />);
    const progress = screen.getByRole('progressbar');
    // HTML5: kein ``value``-Attribut bedeutet indeterminate; jsdom
    // spiegelt das in ``getAttribute('value') === null``.
    expect(progress.getAttribute('value')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Job wird gestartet');
  });

  it('running: determinate <progress value/max>, Phase-Text mit jobId-Praefix', () => {
    useJobStore.getState().markRunning('abcdef1234', 42, 200, 'quilting');
    render(<ProgressBar />);
    const progress = screen.getByRole('progressbar');
    expect(progress).toHaveAttribute('value', '42');
    expect(progress).toHaveAttribute('max', '200');
    const output = screen.getByRole('status');
    expect(output).toHaveTextContent('abcdef12');
    expect(output).toHaveTextContent('quilting');
    expect(output).toHaveTextContent('42');
    expect(output).toHaveTextContent('200');
  });

  it('cancelling: indeterminate <progress>, Abbruch-Text mit jobId-Praefix', () => {
    useJobStore.getState().markCancelling('abcdef1234');
    render(<ProgressBar />);
    const progress = screen.getByRole('progressbar');
    expect(progress.getAttribute('value')).toBeNull();
    const output = screen.getByRole('status');
    expect(output).toHaveTextContent('abcdef12');
    expect(output).toHaveTextContent('Abbruch läuft');
  });

  it('done: rendert nichts (WorkflowPanel mountet die Bar hier nicht)', () => {
    useJobStore.getState().markDone('abcdef1234', '/p.jpg', '/r.png');
    const { container } = render(<ProgressBar />);
    expect(container.firstChild).toBeNull();
  });

  it('cancelled: rendert nichts', () => {
    useJobStore.getState().markCancelled('abcdef1234');
    const { container } = render(<ProgressBar />);
    expect(container.firstChild).toBeNull();
  });

  it('error: rendert nichts (Fehler-Text lebt im WorkflowPanel)', () => {
    useJobStore.getState().markError('abcdef1234', 'boom');
    const { container } = render(<ProgressBar />);
    expect(container.firstChild).toBeNull();
  });
});

describe('ProgressBar (source=reroll)', () => {
  it('reroll.idle: rendert nichts', () => {
    const { container } = render(<ProgressBar source="reroll" />);
    expect(container.firstChild).toBeNull();
  });

  it('reroll.starting: indeterminate <progress>, Reroll-Start-Label', () => {
    useJobStore.getState().startReroll();
    render(<ProgressBar source="reroll" />);
    const progress = screen.getByRole('progressbar');
    expect(progress.getAttribute('value')).toBeNull();
    expect(screen.getByRole('status')).toHaveTextContent('Würfeln wird gestartet');
  });

  it('reroll.running: determinate <progress value/max>, Phase-Text', () => {
    useJobStore.getState().rerollMarkRunning('abcdef1234', 7, 80, 'quilting');
    render(<ProgressBar source="reroll" />);
    const progress = screen.getByRole('progressbar');
    expect(progress).toHaveAttribute('value', '7');
    expect(progress).toHaveAttribute('max', '80');
    const output = screen.getByRole('status');
    expect(output).toHaveTextContent('abcdef12');
    expect(output).toHaveTextContent('quilting');
  });

  it('reroll.error: rendert nichts (Fehler-Text lebt im WorkflowPanel)', () => {
    useJobStore.getState().rerollMarkError('boom');
    const { container } = render(<ProgressBar source="reroll" />);
    expect(container.firstChild).toBeNull();
  });

  it('haupt-State und reroll-State stoeren sich nicht: running im main, idle im reroll → reroll rendert null', () => {
    useJobStore.getState().markRunning('abcdef1234', 5, 50, 'quilting');
    const { container } = render(<ProgressBar source="reroll" />);
    expect(container.firstChild).toBeNull();
  });
});
