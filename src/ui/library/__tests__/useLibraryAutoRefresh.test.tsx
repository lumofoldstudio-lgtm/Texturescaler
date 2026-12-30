// Bibliothek-Refresh — Tests für ``useLibraryAutoRefresh``.
//
// Geprüft wird das Trigger-Verhalten (Modus-Eintritt = Mount,
// Fenster-Fokus) plus die Invariante, dass der Refetch über
// ``setOpenFolderResult`` läuft und damit Selection + ``prepOps``
// erhält (kein ``startOpenFolder``-Reset).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, waitFor } from '@testing-library/react';

import type { LibraryEntry } from '../../../lib/libraryTypes';
import { useLibraryStore } from '../../../state/libraryStore';
import { openLibraryAt } from '../open_library';
import { useLibraryAutoRefresh } from '../useLibraryAutoRefresh';

vi.mock('../open_library', () => ({
  openLibraryAt: vi.fn(),
}));

const openLibraryAtMock = vi.mocked(openLibraryAt);

function makeEntry(overrides: Partial<LibraryEntry> = {}): LibraryEntry {
  return {
    absolute_path: '/lib/marmor.png',
    relative_path: 'marmor.png',
    filename: 'marmor.png',
    bytes: 1024,
    mtime: 1700000000,
    ctime: 1700000000,
    parsed_cm: { w: 60, h: 60 },
    status: 'ok',
    ...overrides,
  };
}

function Probe() {
  useLibraryAutoRefresh();
  return null;
}

beforeEach(() => {
  useLibraryStore.getState().reset();
  openLibraryAtMock.mockReset();
});

afterEach(() => {
  cleanup();
  useLibraryStore.getState().reset();
});

describe('useLibraryAutoRefresh', () => {
  it('liest beim Mount (Modus-Eintritt) neu ein, wenn ein Ordner offen ist', async () => {
    useLibraryStore.getState().setOpenFolderResult('/lib', [makeEntry()]);
    openLibraryAtMock.mockResolvedValue({
      folderPath: '/lib',
      entries: [makeEntry({ mtime: 1700000999 })],
    });

    render(<Probe />);

    await waitFor(() => expect(openLibraryAtMock).toHaveBeenCalledWith('/lib'));
    await waitFor(() =>
      expect(useLibraryStore.getState().entries[0]?.mtime).toBe(1700000999),
    );
  });

  it('macht nichts, wenn kein Ordner offen ist (Empty-State)', async () => {
    // reset() → folderPath === null
    render(<Probe />);
    // Kurz warten, damit ein etwaiger Refetch feuern könnte.
    await waitFor(() => expect(openLibraryAtMock).not.toHaveBeenCalled());
  });

  it('liest bei Fenster-Fokus neu ein', async () => {
    useLibraryStore.getState().setOpenFolderResult('/lib', [makeEntry()]);
    openLibraryAtMock.mockResolvedValue({
      folderPath: '/lib',
      entries: [makeEntry()],
    });

    render(<Probe />);
    // Mount-Refetch abwarten (inFlight wieder frei).
    await waitFor(() => expect(openLibraryAtMock).toHaveBeenCalledTimes(1));

    window.dispatchEvent(new Event('focus'));
    await waitFor(() => expect(openLibraryAtMock).toHaveBeenCalledTimes(2));
  });

  it('erhaelt Selection und prepOps (nutzt setOpenFolderResult, nicht startOpenFolder)', async () => {
    const entry = makeEntry();
    useLibraryStore.getState().setOpenFolderResult('/lib', [entry]);
    useLibraryStore.getState().selectEntry(entry.absolute_path);
    useLibraryStore
      .getState()
      .setPrepOps(entry.absolute_path, { rotate_deg: 5, fill_voids: 'mirror' });

    openLibraryAtMock.mockResolvedValue({
      folderPath: '/lib',
      entries: [makeEntry({ mtime: 1700000999 })],
    });

    render(<Probe />);

    await waitFor(() => expect(openLibraryAtMock).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(useLibraryStore.getState().entries[0]?.mtime).toBe(1700000999),
    );

    const state = useLibraryStore.getState();
    expect(state.selectedPath).toBe(entry.absolute_path);
    expect(state.prepOps[entry.absolute_path]).toEqual({
      rotate_deg: 5,
      fill_voids: 'mirror',
    });
  });
});
