// Cluster-→-Grid-Row-Adapter.
//
// Bei ``sortMode === 'duplicates'`` ist die Grid-Reihenfolge nicht mehr
// ein flaches Sort-Array, sondern eine geschachtelte Cluster-Member-
// Struktur mit Divider-Headern dazwischen. Damit das virtualisierte
// Grid (``ThumbnailGrid``) seine bestehende ``computeVisibleWindow``-
// Mechanik weiter benutzen kann, brauchen wir eine **flache Liste von
// Rows**, die alle dieselbe Höhe haben — Divider und Member-Reihen
// beide ``ROW_HEIGHT`` px (siehe ``library_grid_geometry.ts``).
//
// Diese Funktion ist der einzige Ort, der die Cluster-Struktur in eine Render-Sequenz übersetzt.
// ``ThumbnailGrid`` bleibt frei von Cluster-Logik.
//
// Reihenfolge der Rows:
//   1. Für jeden Cluster (in ``clusters``-Reihenfolge, deterministisch
//      vom Backend sortiert): erst ein DividerRow ("Cluster N: M
//      Treffer"), dann Members in Chunks von ``columnCount``.
//   2. Wenn ``singletons`` nicht leer: ein DividerRow
//      ("Singletons: N"), dann Singleton-Einträge ebenfalls in
//      ``columnCount``-Chunks.
//
// Member ohne korrespondierenden ``LibraryEntry`` (Index kennt einen
// Pfad, der Live-Walk nicht) werden stillschweigend ausgelassen — der
// ``indexedPathToAbsolute``-Helper loggt das Warning. Falls dadurch ein
// Cluster auf 0 sichtbare Mitglieder schrumpft, wird der Cluster
// übersprungen (kein leerer Divider).
//
// Import-Regel: ``lib → lib``. Pure Funktion ohne State-/API-Imports.

import type { Cluster, LibraryEntry } from './libraryTypes';
import { mapHammingToScorePct } from './duplicate_scoring';

export type GridRow =
  | {
      kind: 'divider';
      /** Identität für ``key``-Stable React-Render. */
      rowKey: string;
      /** "Cluster N: M Treffer" oder "Singletons: N". */
      label: string;
      /** Optional für Tooltip-Verwendung: Cluster-ID, ``-1`` für die
       * Singleton-Sektion. */
      clusterId: number;
      /** Anzahl Member im folgenden Block (UI kann Count im Header
       * anzeigen). */
      memberCount: number;
    }
  | {
      kind: 'members';
      /** Identität für ``key``. */
      rowKey: string;
      /** Bis zu ``columnCount`` Einträge; letzte Row eines Blocks darf
       * unterfüllt sein. */
      entries: LibraryEntry[];
      /** Hamming-→-%-Mapping pro Member-``relative_path``. Für
       * Singletons leer; für Cluster-Member über
       * ``mapHammingToScorePct(hamming_to_centroid)`` befüllt. */
      clusterMatchPcts: Map<string, number>;
    };

const EMPTY_MATCH_PCTS: Map<string, number> = new Map();

function chunk<T>(items: readonly T[], size: number): T[][] {
  if (size < 1) return [items.slice()];
  const out: T[][] = [];
  for (let i = 0; i < items.length; i += size) {
    out.push(items.slice(i, i + size));
  }
  return out;
}

interface FlattenArgs {
  clusters: readonly Cluster[];
  singletons: readonly string[];
  entries: readonly LibraryEntry[];
  columnCount: number;
}

/** Plattet Cluster + Singletons in eine flache GridRow-Liste.
 *
 * Liefert eine Sequenz, in der sich Divider und Member-Reihen
 * abwechseln. Jede Row ist eine darstellungsbreite Einheit; der
 * Aufrufer (``ThumbnailGrid``) reicht ``flatRows.length`` als
 * ``totalEntries`` an :func:`computeVisibleWindow` und rendert je nach
 * ``kind`` einen ``ClusterDivider`` oder eine Reihe ``ThumbnailCell``s. */
export function flattenClustersToRows(args: FlattenArgs): GridRow[] {
  const { clusters, singletons, entries, columnCount } = args;

  // Pfad-Index für O(1)-Mapping (statt ``entries.find()`` pro Member —
  // bei 1000 Einträgen und 200 Cluster-Member sonst 200 000 Vergleiche).
  const byRelative = new Map<string, LibraryEntry>();
  for (const entry of entries) {
    byRelative.set(entry.relative_path, entry);
  }

  const rows: GridRow[] = [];

  for (const cluster of clusters) {
    const visibleMembers: LibraryEntry[] = [];
    const matchPcts = new Map<string, number>();
    for (const member of cluster.members) {
      const entry = byRelative.get(member.relative_path);
      if (entry === undefined) {
        // Index kennt den Pfad, Live-Walk nicht — z. B. Datei nach dem
        // letzten ``library/open`` gelöscht. Drop ohne Warning hier;
        // ``indexedPathsToAbsolutes`` kann analog warnen, wenn ein
        // anderer Konsument dieselbe Daten konsumiert.
        continue;
      }
      visibleMembers.push(entry);
      matchPcts.set(member.relative_path, mapHammingToScorePct(member.hamming_to_centroid));
    }
    if (visibleMembers.length === 0) continue;

    rows.push({
      kind: 'divider',
      rowKey: `cluster-divider-${cluster.cluster_id}`,
      label: `Cluster ${cluster.cluster_id + 1}: ${visibleMembers.length} Treffer`,
      clusterId: cluster.cluster_id,
      memberCount: visibleMembers.length,
    });
    const chunks = chunk(visibleMembers, columnCount);
    chunks.forEach((rowEntries, i) => {
      rows.push({
        kind: 'members',
        rowKey: `cluster-${cluster.cluster_id}-row-${i}`,
        entries: rowEntries,
        clusterMatchPcts: matchPcts,
      });
    });
  }

  if (singletons.length > 0) {
    const visibleSingletons: LibraryEntry[] = [];
    for (const relativePath of singletons) {
      const entry = byRelative.get(relativePath);
      if (entry !== undefined) visibleSingletons.push(entry);
    }
    if (visibleSingletons.length > 0) {
      rows.push({
        kind: 'divider',
        rowKey: 'singletons-divider',
        label: `Singletons: ${visibleSingletons.length}`,
        clusterId: -1,
        memberCount: visibleSingletons.length,
      });
      const chunks = chunk(visibleSingletons, columnCount);
      chunks.forEach((rowEntries, i) => {
        rows.push({
          kind: 'members',
          rowKey: `singletons-row-${i}`,
          entries: rowEntries,
          clusterMatchPcts: EMPTY_MATCH_PCTS,
        });
      });
    }
  }

  return rows;
}
