// Tests für den Cluster-→-Grid-Row-Adapter.

import { describe, expect, it } from 'vitest';

import type { Cluster, LibraryEntry } from '../libraryTypes';
import { flattenClustersToRows, type GridRow } from '../library_cluster_geometry';

function makeEntry(relative: string): LibraryEntry {
  return {
    absolute_path: `/lib/${relative}`,
    relative_path: relative,
    filename: relative,
    bytes: 1024,
    mtime: 1700000000,
    ctime: 1700000000,
    parsed_cm: null,
    status: 'ok',
  };
}

function makeCluster(id: number, paths: { rel: string; hamming: number }[]): Cluster {
  return {
    cluster_id: id,
    members: paths.map((p) => ({
      relative_path: p.rel,
      hamming_to_centroid: p.hamming,
    })),
  };
}

describe('flattenClustersToRows', () => {
  it('leerer Input liefert leere Liste', () => {
    const rows = flattenClustersToRows({
      clusters: [],
      singletons: [],
      entries: [],
      columnCount: 4,
    });
    expect(rows).toEqual([]);
  });

  it('nur Singletons → ein Divider + chunked Members-Rows ohne Cluster-Divider', () => {
    const entries = ['a.png', 'b.png', 'c.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [],
      singletons: ['a.png', 'b.png', 'c.png'],
      entries,
      columnCount: 4,
    });
    expect(rows).toHaveLength(2);
    expect(rows[0]?.kind).toBe('divider');
    expect((rows[0] as Extract<GridRow, { kind: 'divider' }>).label).toBe('Singletons: 3');
    expect((rows[0] as Extract<GridRow, { kind: 'divider' }>).clusterId).toBe(-1);
    expect(rows[1]?.kind).toBe('members');
    expect((rows[1] as Extract<GridRow, { kind: 'members' }>).entries).toHaveLength(3);
  });

  it('Cluster bekommt Divider mit Label "Cluster N: M Treffer" (1-basiert)', () => {
    const entries = ['x.png', 'y.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'x.png', hamming: 0 },
          { rel: 'y.png', hamming: 4 },
        ]),
      ],
      singletons: [],
      entries,
      columnCount: 4,
    });
    expect(rows[0]?.kind).toBe('divider');
    const divider = rows[0] as Extract<GridRow, { kind: 'divider' }>;
    expect(divider.label).toBe('Cluster 1: 2 Treffer');
    expect(divider.clusterId).toBe(0);
    expect(divider.memberCount).toBe(2);
  });

  it('singleton-Sektion liegt am Ende wenn Cluster + Singletons vorhanden', () => {
    const entries = ['a.png', 'b.png', 's.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'a.png', hamming: 0 },
          { rel: 'b.png', hamming: 3 },
        ]),
      ],
      singletons: ['s.png'],
      entries,
      columnCount: 4,
    });
    // [cluster-divider, cluster-members, singletons-divider, singletons-members]
    expect(rows).toHaveLength(4);
    expect(rows[0]?.kind).toBe('divider');
    expect((rows[0] as Extract<GridRow, { kind: 'divider' }>).label).toMatch(/^Cluster 1/);
    expect(rows[2]?.kind).toBe('divider');
    expect((rows[2] as Extract<GridRow, { kind: 'divider' }>).label).toBe('Singletons: 1');
  });

  it('Cluster mit 5 Mitgliedern + columnCount 4 → 2 Members-Rows (4 + 1)', () => {
    const entries = ['m1.png', 'm2.png', 'm3.png', 'm4.png', 'm5.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'm1.png', hamming: 0 },
          { rel: 'm2.png', hamming: 1 },
          { rel: 'm3.png', hamming: 2 },
          { rel: 'm4.png', hamming: 3 },
          { rel: 'm5.png', hamming: 4 },
        ]),
      ],
      singletons: [],
      entries,
      columnCount: 4,
    });
    // 1 Divider + 2 Members-Rows
    expect(rows).toHaveLength(3);
    expect(rows[0]?.kind).toBe('divider');
    expect(rows[1]?.kind).toBe('members');
    expect((rows[1] as Extract<GridRow, { kind: 'members' }>).entries).toHaveLength(4);
    expect(rows[2]?.kind).toBe('members');
    expect((rows[2] as Extract<GridRow, { kind: 'members' }>).entries).toHaveLength(1);
  });

  it('clusterMatchPcts werden aus hamming_to_centroid berechnet', () => {
    const entries = ['c.png', 'd.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'c.png', hamming: 0 },
          { rel: 'd.png', hamming: 5 },
        ]),
      ],
      singletons: [],
      entries,
      columnCount: 4,
    });
    const membersRow = rows[1] as Extract<GridRow, { kind: 'members' }>;
    // Hamming 0 → 100 %, Hamming 5 → 92 % (round(100 * (1 - 5/64)))
    expect(membersRow.clusterMatchPcts.get('c.png')).toBe(100);
    expect(membersRow.clusterMatchPcts.get('d.png')).toBe(92);
  });

  it('Singleton-Members-Row hat leere clusterMatchPcts', () => {
    const entries = [makeEntry('s.png')];
    const rows = flattenClustersToRows({
      clusters: [],
      singletons: ['s.png'],
      entries,
      columnCount: 4,
    });
    const membersRow = rows[1] as Extract<GridRow, { kind: 'members' }>;
    expect(membersRow.clusterMatchPcts.size).toBe(0);
  });

  it('Cluster-Member ohne LibraryEntry wird stillschweigend uebersprungen', () => {
    const entries = [makeEntry('present.png')];
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'present.png', hamming: 0 },
          { rel: 'gone.png', hamming: 3 },
        ]),
      ],
      singletons: [],
      entries,
      columnCount: 4,
    });
    // Cluster wird gerendert, aber nur mit dem sichtbaren Mitglied.
    expect(rows).toHaveLength(2);
    const divider = rows[0] as Extract<GridRow, { kind: 'divider' }>;
    expect(divider.memberCount).toBe(1);
    expect(divider.label).toBe('Cluster 1: 1 Treffer');
    const membersRow = rows[1] as Extract<GridRow, { kind: 'members' }>;
    expect(membersRow.entries).toHaveLength(1);
    expect(membersRow.entries[0]?.relative_path).toBe('present.png');
  });

  it('Cluster mit allen Members verloren → ganz uebersprungen, kein leerer Divider', () => {
    const entries = [makeEntry('present.png')];
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'gone1.png', hamming: 0 },
          { rel: 'gone2.png', hamming: 4 },
        ]),
      ],
      singletons: ['present.png'],
      entries,
      columnCount: 4,
    });
    // Cluster komplett gedroppt → nur Singleton-Block bleibt.
    expect(rows).toHaveLength(2);
    expect((rows[0] as Extract<GridRow, { kind: 'divider' }>).label).toBe('Singletons: 1');
  });

  it('Cluster-Reihenfolge bleibt erhalten (Backend-Determinismus)', () => {
    const entries = ['a.png', 'b.png', 'c.png', 'd.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(1, [
          { rel: 'a.png', hamming: 0 },
          { rel: 'b.png', hamming: 2 },
        ]),
        makeCluster(0, [
          { rel: 'c.png', hamming: 0 },
          { rel: 'd.png', hamming: 3 },
        ]),
      ],
      singletons: [],
      entries,
      columnCount: 4,
    });
    const dividers = rows.filter((r) => r.kind === 'divider') as Extract<
      GridRow,
      { kind: 'divider' }
    >[];
    expect(dividers).toHaveLength(2);
    expect(dividers[0]?.clusterId).toBe(1);
    expect(dividers[1]?.clusterId).toBe(0);
  });

  it('rowKeys sind unique fuer stable React-keys', () => {
    const entries = ['a.png', 'b.png', 'c.png', 'd.png', 'e.png'].map(makeEntry);
    const rows = flattenClustersToRows({
      clusters: [
        makeCluster(0, [
          { rel: 'a.png', hamming: 0 },
          { rel: 'b.png', hamming: 1 },
        ]),
        makeCluster(1, [
          { rel: 'c.png', hamming: 0 },
          { rel: 'd.png', hamming: 1 },
        ]),
      ],
      singletons: ['e.png'],
      entries,
      columnCount: 1,
    });
    const keys = rows.map((r) => r.rowKey);
    expect(new Set(keys).size).toBe(keys.length);
  });
});
