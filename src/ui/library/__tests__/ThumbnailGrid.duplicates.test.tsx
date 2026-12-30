// ThumbnailGrid im Cluster-Sortier-Modus.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import type { LibraryEntry } from '../../../lib/libraryTypes';
import { useLibraryStore } from '../../../state/libraryStore';
import { ThumbnailGrid } from '../ThumbnailGrid';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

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
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  useLibraryStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useLibraryStore.getState().reset();
});

describe('ThumbnailGrid (Duplicates-Modus)', () => {
  it('Cluster + Singletons werden mit Divider-Headern gerendert', () => {
    const entries = [
      makeEntry('a.png'),
      makeEntry('b.png'),
      makeEntry('c.png'),
      makeEntry('d.png'),
    ];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    useLibraryStore.getState().setDuplicatesActive(true);
    useLibraryStore.getState().setDuplicateClusters(
      [
        {
          cluster_id: 0,
          members: [
            { relative_path: 'a.png', hamming_to_centroid: 0 },
            { relative_path: 'b.png', hamming_to_centroid: 2 },
          ],
        },
      ],
      ['c.png', 'd.png'],
    );
    useLibraryStore.getState().setSortMode('duplicates');

    render(<ThumbnailGrid />);
    expect(screen.getByText('Cluster 1: 2 Treffer')).toBeInTheDocument();
    expect(screen.getByText('Singletons: 2')).toBeInTheDocument();
    // Die zwei Cluster-Member tragen jeweils ein Cluster-Match-Badge.
    expect(screen.getAllByTestId('score-badge-cluster')).toHaveLength(2);
  });

  it('Search-Hits triggern ein Search-Badge auf der passenden Kachel', () => {
    const entries = [makeEntry('a.png'), makeEntry('b.png')];
    useLibraryStore.getState().setOpenFolderResult('/lib', entries);
    useLibraryStore
      .getState()
      .setSearchResults(
        [{ relative_path: 'b.png', score: 87, distance: 0.13 }],
        'a.png',
      );

    render(<ThumbnailGrid />);
    const badges = screen.getAllByTestId('score-badge-search');
    expect(badges).toHaveLength(1);
    expect(badges[0]).toHaveTextContent('87 %');
  });
});
