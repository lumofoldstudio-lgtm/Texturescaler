// SearchToggle-Smoke (Disabled-State + Activate ruft Index+Search).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import type { LibraryEntry } from '../../../lib/libraryTypes';
import { useLibraryStore } from '../../../state/libraryStore';
import * as actions from '../../../state/librarySearchActions';
import { SearchToggle } from '../SearchToggle';

function makeEntry(name: string): LibraryEntry {
  return {
    absolute_path: `/lib/${name}`,
    relative_path: name,
    filename: name,
    bytes: 100,
    mtime: 1,
    ctime: 1,
    parsed_cm: null,
    status: 'ok',
  };
}

beforeEach(() => {
  useLibraryStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
  useLibraryStore.getState().reset();
});

describe('SearchToggle', () => {
  it('ist disabled ohne Selection', () => {
    useLibraryStore.getState().setOpenFolderResult('/lib', [makeEntry('a.png')]);
    render(<SearchToggle />);
    const btn = screen.getByRole('button', { name: /Ähnlichkeitssuche/i });
    expect(btn).toBeDisabled();
  });

  it('Klick bei selectedPath + indexStatus="fresh" ruft nur triggerSearch', () => {
    const searchSpy = vi
      .spyOn(actions, 'triggerSearch')
      .mockResolvedValue(undefined);
    const indexSpy = vi.spyOn(actions, 'triggerIndex').mockResolvedValue();
    const a = makeEntry('a.png');
    useLibraryStore.getState().setOpenFolderResult('/lib', [a]);
    useLibraryStore.getState().selectEntry(a.absolute_path);
    useLibraryStore.getState().setIndexStatus('fresh');

    render(<SearchToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Ähnlichkeitssuche/i }));
    expect(searchSpy).toHaveBeenCalledWith('a.png', 10);
    expect(indexSpy).not.toHaveBeenCalled();
    expect(useLibraryStore.getState().searchActive).toBe(true);
  });

  it('Klick bei indexStatus="unknown" chained triggerIndex.then(triggerSearch)', async () => {
    const searchSpy = vi
      .spyOn(actions, 'triggerSearch')
      .mockResolvedValue(undefined);
    const indexSpy = vi.spyOn(actions, 'triggerIndex').mockResolvedValue();
    const a = makeEntry('a.png');
    useLibraryStore.getState().setOpenFolderResult('/lib', [a]);
    useLibraryStore.getState().selectEntry(a.absolute_path);

    render(<SearchToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Ähnlichkeitssuche/i }));
    // erst muss triggerIndex aufgelöst werden, dann ruft .then(triggerSearch).
    await Promise.resolve();
    await Promise.resolve();
    expect(indexSpy).toHaveBeenCalledTimes(1);
    expect(searchSpy).toHaveBeenCalledWith('a.png', 10);
  });

  it('Deaktivieren wirft Such-Resultate weg', () => {
    const a = makeEntry('a.png');
    useLibraryStore.getState().setOpenFolderResult('/lib', [a]);
    useLibraryStore.getState().selectEntry(a.absolute_path);
    useLibraryStore.getState().setSearchActive(true);
    useLibraryStore
      .getState()
      .setSearchResults([{ relative_path: 'b.png', score: 90, distance: 0.1 }], 'a.png');

    render(<SearchToggle />);
    fireEvent.click(screen.getByRole('button', { name: /Suche aktiv/i }));
    expect(useLibraryStore.getState().searchActive).toBe(false);
    expect(useLibraryStore.getState().searchResults).toBeNull();
  });
});
