// ThumbnailGrid-Smokes (Sort + Selection + Compare-Shift).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import type { LibraryEntry } from '../../../lib/libraryTypes';
import { useLibraryStore } from '../../../state/libraryStore';
import { ThumbnailGrid } from '../ThumbnailGrid';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

function makeEntry(
  name: string,
  mtime = 1700000000,
  bytes = 1024,
  ctime = mtime,
): LibraryEntry {
  return {
    absolute_path: `/lib/${name}`,
    relative_path: name,
    filename: name,
    bytes,
    mtime,
    ctime,
    parsed_cm: null,
    status: 'ok',
  };
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  useLibraryStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useLibraryStore.getState().reset();
});

describe('ThumbnailGrid', () => {
  it('rendert alle Eintraege bei kleinem Grid (kein Window)', () => {
    const entries = [makeEntry('a.png'), makeEntry('b.png'), makeEntry('c.png')];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    render(<ThumbnailGrid />);
    expect(screen.getAllByRole('button', { name: /\.png/ })).toHaveLength(3);
    expect(screen.getByText('3 Einträge')).toBeInTheDocument();
  });

  // Reihenfolge der gerenderten Kacheln (DOM-Reihenfolge der ``*.png``-Buttons;
  // Sort-/Dichte-/Richtungs-Buttons matchen nicht).
  function cellOrder(): string[] {
    return screen
      .getAllByRole('button', { name: /\.png$/ })
      .map((b) => b.textContent ?? '');
  }

  it('Achsen-Buttons setzen modified/created', () => {
    useLibraryStore.getState().setOpenFolderResult('/lib', [makeEntry('a.png')]);
    render(<ThumbnailGrid />);
    fireEvent.click(screen.getByRole('button', { name: 'Geändert' }));
    expect(useLibraryStore.getState().sortMode).toBe('modified');
    fireEvent.click(screen.getByRole('button', { name: 'Erstellt' }));
    expect(useLibraryStore.getState().sortMode).toBe('created');
  });

  it('sortiert nach Geaendert in beiden Richtungen', () => {
    // makeEntry(name, mtime, bytes, ctime)
    const entries = [
      makeEntry('mid.png', 200),
      makeEntry('old.png', 100),
      makeEntry('new.png', 300),
    ];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    render(<ThumbnailGrid />);
    fireEvent.click(screen.getByRole('button', { name: 'Geändert' }));
    // Default asc: alt → neu.
    expect(cellOrder()).toEqual(['old.png', 'mid.png', 'new.png']);
    // Richtungs-Toggle → absteigend.
    fireEvent.click(
      screen.getByRole('button', { name: /Sortierrichtung/ }),
    );
    expect(useLibraryStore.getState().sortDir).toBe('desc');
    expect(cellOrder()).toEqual(['new.png', 'mid.png', 'old.png']);
  });

  it('sortiert nach Erstellt unabhaengig von Geaendert', () => {
    // a: spät geändert, früh erstellt; b: früh geändert, spät erstellt.
    const entries = [
      makeEntry('a.png', 300, 1024, 100),
      makeEntry('b.png', 100, 1024, 300),
    ];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    render(<ThumbnailGrid />);
    fireEvent.click(screen.getByRole('button', { name: 'Geändert' }));
    expect(cellOrder()).toEqual(['b.png', 'a.png']); // mtime asc
    fireEvent.click(screen.getByRole('button', { name: 'Erstellt' }));
    expect(cellOrder()).toEqual(['a.png', 'b.png']); // ctime asc
  });

  it('sortiert nach Groesse aufsteigend, Toggle dreht', () => {
    const entries = [
      makeEntry('big.png', 1, 900),
      makeEntry('small.png', 1, 100),
    ];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    render(<ThumbnailGrid />);
    fireEvent.click(screen.getByRole('button', { name: 'Größe' }));
    expect(cellOrder()).toEqual(['small.png', 'big.png']);
    fireEvent.click(
      screen.getByRole('button', { name: /Sortierrichtung/ }),
    );
    expect(cellOrder()).toEqual(['big.png', 'small.png']);
  });

  it('Klick auf eine Kachel setzt selectedPath', () => {
    const entries = [makeEntry('a.png'), makeEntry('b.png')];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    render(<ThumbnailGrid />);
    const cell = screen.getByRole('button', { name: 'a.png' });
    fireEvent.click(cell);
    expect(useLibraryStore.getState().selectedPath).toBe('/lib/a.png');
  });

  it('Shift-Klick setzt compareSlotPath statt selectedPath', () => {
    const entries = [makeEntry('a.png'), makeEntry('b.png')];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    render(<ThumbnailGrid />);
    const cell = screen.getByRole('button', { name: 'b.png' });
    fireEvent.click(cell, { shiftKey: true });
    expect(useLibraryStore.getState().compareSlotPath).toBe('/lib/b.png');
    expect(useLibraryStore.getState().selectedPath).toBeNull();
  });
});
