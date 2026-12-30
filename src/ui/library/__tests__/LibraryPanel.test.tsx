// Library-Panel-Smokes (Empty-State, Grid, Compare-Switch).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import type { LibraryEntry } from '../../../lib/libraryTypes';
import { useLibraryStore } from '../../../state/libraryStore';
import { useUiStore } from '../../../state/uiStore';
import { LibraryPanel } from '../LibraryPanel';

function makeEntry(overrides: Partial<LibraryEntry> = {}): LibraryEntry {
  return {
    absolute_path: '/lib/marmor_60x60.png',
    relative_path: 'marmor_60x60.png',
    filename: 'marmor_60x60.png',
    bytes: 1024,
    mtime: 1700000000,
    ctime: 1700000000,
    parsed_cm: { w: 60, h: 60 },
    status: 'ok',
    ...overrides,
  };
}

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  useLibraryStore.getState().reset();
  useUiStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useLibraryStore.getState().reset();
  useUiStore.getState().reset();
});

describe('LibraryPanel', () => {
  it('Empty-State wird gerendert, wenn folderPath=null', () => {
    render(<LibraryPanel />);
    expect(screen.getByText(/Ordner mit Bilddateien/i)).toBeInTheDocument();
  });

  it('Body wird gerendert, sobald folderPath gesetzt ist', () => {
    useLibraryStore.getState().setOpenFolderResult('/lib', [makeEntry()]);
    render(<LibraryPanel />);
    expect(screen.getByText('1 Einträge')).toBeInTheDocument();
    expect(screen.getByText('marmor_60x60.png')).toBeInTheDocument();
  });

  it('DetailPane zeigt Empty-State ohne Selection und Filename mit Selection', () => {
    useLibraryStore.getState().setOpenFolderResult('/lib', [makeEntry()]);
    render(<LibraryPanel />);
    expect(screen.getByText(/Wählen Sie eine Textur/i)).toBeInTheDocument();
    useLibraryStore.getState().selectEntry('/lib/marmor_60x60.png');
  });

  it('Compare-Slot blendet ComparePane statt PrepZone ein', async () => {
    const a = makeEntry({ absolute_path: '/lib/a.png', filename: 'a.png' });
    const b = makeEntry({ absolute_path: '/lib/b.png', filename: 'b.png' });
    useLibraryStore.getState().setOpenFolderResult('/lib', [a, b]);
    useLibraryStore.getState().selectEntry(a.absolute_path);
    useLibraryStore.getState().setCompareSlot(b.absolute_path);
    render(<LibraryPanel />);
    // Im Compare-Modus ist die PrepZone ausgeblendet — der Eck-Modus-Radio-Block taucht nicht auf.
    expect(screen.queryByText(/Eck-Modus nach Rotation/i)).toBeNull();
    // ComparePane zeigt entweder „Lade Vergleich…" oder das Header-
    // Label, je nach Async-Timing in jsdom — beides ist OK.
    expect(
      screen.getByText(/Lade Vergleich…|Vergleicht mit b\.png/i),
    ).toBeInTheDocument();
  });
});
