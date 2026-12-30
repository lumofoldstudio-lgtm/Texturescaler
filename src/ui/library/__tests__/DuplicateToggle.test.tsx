// DuplicateToggle-Smoke (Toggle + Strictness-Popover + Re-Trigger).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useLibraryStore } from '../../../state/libraryStore';
import * as actions from '../../../state/librarySearchActions';
import { DuplicateToggle } from '../DuplicateToggle';

beforeEach(() => {
  useLibraryStore.getState().reset();
  useLibraryStore.getState().setOpenFolderResult('/lib', []);
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  useLibraryStore.getState().reset();
});

describe('DuplicateToggle', () => {
  it('Klick bei indexStatus="fresh" ruft nur triggerDuplicates', () => {
    const dupSpy = vi.spyOn(actions, 'triggerDuplicates').mockResolvedValue();
    const indexSpy = vi.spyOn(actions, 'triggerIndex').mockResolvedValue();
    useLibraryStore.getState().setIndexStatus('fresh');

    render(<DuplicateToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Duplikatensuche/i }));
    expect(dupSpy).toHaveBeenCalled();
    expect(indexSpy).not.toHaveBeenCalled();
    expect(useLibraryStore.getState().duplicatesActive).toBe(true);
  });

  it('Deaktivieren wirft Cluster weg und schaltet sortMode zurueck', () => {
    useLibraryStore.getState().setDuplicatesActive(true);
    useLibraryStore.getState().setDuplicateClusters([], []);
    useLibraryStore.getState().setSortMode('duplicates');

    render(<DuplicateToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Duplikate aktiv/i }));
    expect(useLibraryStore.getState().duplicatesActive).toBe(false);
    expect(useLibraryStore.getState().duplicateClusters).toBeNull();
    expect(useLibraryStore.getState().sortMode).toBe('name');
  });

  it('Strictness-Popover bietet drei Stufen + ruft setSearchStrictness', () => {
    render(<DuplicateToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Strenge:/i }));
    expect(screen.getByRole('menuitemradio', { name: /Streng/ })).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: /Normal/ })).toBeInTheDocument();
    expect(screen.getByRole('menuitemradio', { name: /Locker/ })).toBeInTheDocument();

    fireEvent.click(screen.getByRole('menuitemradio', { name: /Streng/ }));
    expect(useLibraryStore.getState().searchStrictness).toBe('strict');
  });

  it('Strictness-Wechsel bei aktivem Toggle re-triggert Duplikate', () => {
    const dupSpy = vi.spyOn(actions, 'triggerDuplicates').mockResolvedValue();
    useLibraryStore.getState().setDuplicatesActive(true);

    render(<DuplicateToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Strenge:/i }));
    fireEvent.click(screen.getByRole('menuitemradio', { name: /Locker/ }));
    expect(dupSpy).toHaveBeenCalledWith('loose');
  });
});
