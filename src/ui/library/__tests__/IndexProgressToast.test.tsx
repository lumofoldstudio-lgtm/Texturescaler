// IndexProgressToast-Smoke (Render-Bedingung + Cancel-Click).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useLibraryStore } from '../../../state/libraryStore';
import * as actions from '../../../state/librarySearchActions';
import { IndexProgressToast } from '../IndexProgressToast';

beforeEach(() => {
  useLibraryStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  useLibraryStore.getState().reset();
});

describe('IndexProgressToast', () => {
  it('rendert nichts, wenn kein Job laeuft', () => {
    const { container } = render(<IndexProgressToast />);
    expect(container.firstChild).toBeNull();
  });

  it('rendert Fortschritts-Bar bei indexStatus="building"', () => {
    useLibraryStore.getState().setIndexStatus('building');
    useLibraryStore.getState().setIndexJobId('job-1');
    useLibraryStore
      .getState()
      .setIndexProgress({ current: 25, total: 100, phase: 'fingerprint' });
    render(<IndexProgressToast />);
    expect(screen.getByText(/Indexiere Ordner/)).toBeInTheDocument();
    expect(screen.getByText('25 / 100')).toBeInTheDocument();
    expect(screen.getByText('fingerprint')).toBeInTheDocument();
  });

  it('Cancel-Click ruft cancelIndexJob', () => {
    const cancelSpy = vi
      .spyOn(actions, 'cancelIndexJob')
      .mockResolvedValue(undefined);
    useLibraryStore.getState().setIndexStatus('building');
    useLibraryStore.getState().setIndexJobId('job-42');
    render(<IndexProgressToast />);
    fireEvent.click(screen.getByRole('button', { name: /Abbrechen/ }));
    expect(cancelSpy).toHaveBeenCalledWith('job-42');
  });
});
