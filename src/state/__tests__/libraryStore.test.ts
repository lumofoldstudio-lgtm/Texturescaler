// Tests für den Library-Werkbank-Store. Additive Tests für Search-/Duplikat-/Index-Slots.

import { beforeEach, describe, expect, it } from 'vitest';

import type {
  Cluster,
  LibraryEntry,
  SearchHit,
} from '../../lib/libraryTypes';
import { LIBRARY_DEFAULTS, useLibraryStore } from '../libraryStore';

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

describe('libraryStore', () => {
  beforeEach(() => {
    useLibraryStore.getState().reset();
  });

  describe('Defaults', () => {
    it('startet leer: folderPath=null, entries=[], idle, sortMode=name', () => {
      const s = useLibraryStore.getState();
      expect(s.folderPath).toBeNull();
      expect(s.entries).toEqual([]);
      expect(s.entriesStatus).toEqual({ kind: 'idle' });
      expect(s.selectedPath).toBeNull();
      expect(s.compareSlotPath).toBeNull();
      expect(s.sortMode).toBe('name');
      expect(s.prepOps).toEqual({});
      expect(s.recentPaths).toEqual([]);
    });

    it('LIBRARY_DEFAULTS hat die erwartete Shape', () => {
      expect(LIBRARY_DEFAULTS.sortMode).toBe('name');
      expect(LIBRARY_DEFAULTS.recentPaths).toEqual([]);
    });

    it('Such-/Duplikat-/Index-Slots starten leer', () => {
      const s = useLibraryStore.getState();
      expect(s.searchActive).toBe(false);
      expect(s.searchResults).toBeNull();
      expect(s.searchQueryPath).toBeNull();
      expect(s.duplicatesActive).toBe(false);
      expect(s.duplicateClusters).toBeNull();
      expect(s.duplicateSingletons).toEqual([]);
      expect(s.searchStrictness).toBe('normal');
      expect(s.indexStatus).toBe('unknown');
      expect(s.indexJobId).toBeNull();
      expect(s.indexProgress).toBeNull();
    });
  });

  describe('Open-Folder-Lifecycle', () => {
    it('startOpenFolder setzt loading + leert Eintraege, Selection, PrepOps', () => {
      const s = useLibraryStore.getState();
      s.setPrepOps('/lib/a.png', { rotate_deg: 3, fill_voids: 'reflect' });
      s.selectEntry('/lib/a.png');
      s.setCompareSlot('/lib/b.png');
      s.startOpenFolder();
      const after = useLibraryStore.getState();
      expect(after.entriesStatus).toEqual({ kind: 'loading' });
      expect(after.entries).toEqual([]);
      expect(after.selectedPath).toBeNull();
      expect(after.compareSlotPath).toBeNull();
      expect(after.prepOps).toEqual({});
    });

    it('setOpenFolderResult schreibt Pfad + Entries, pusht in recentPaths', () => {
      const s = useLibraryStore.getState();
      const entries = [makeEntry()];
      s.setOpenFolderResult('/lib', entries);
      const after = useLibraryStore.getState();
      expect(after.folderPath).toBe('/lib');
      expect(after.entries).toBe(entries);
      expect(after.entriesStatus).toEqual({ kind: 'done' });
      expect(after.recentPaths).toEqual(['/lib']);
    });

    it('zweiter Open verschiebt den Pfad nach vorne (MRU)', () => {
      const s = useLibraryStore.getState();
      s.setOpenFolderResult('/a', []);
      s.setOpenFolderResult('/b', []);
      s.setOpenFolderResult('/a', []);
      expect(useLibraryStore.getState().recentPaths).toEqual(['/a', '/b']);
    });

    it('recentPaths wird auf 5 Eintraege gedeckelt', () => {
      const s = useLibraryStore.getState();
      for (const folder of ['/a', '/b', '/c', '/d', '/e', '/f']) {
        s.setOpenFolderResult(folder, []);
      }
      const recent = useLibraryStore.getState().recentPaths;
      expect(recent).toHaveLength(5);
      expect(recent[0]).toBe('/f');
    });

    it('setOpenFolderError schreibt error-Status, behaelt Daten', () => {
      const s = useLibraryStore.getState();
      s.setOpenFolderResult('/lib', [makeEntry()]);
      s.setOpenFolderError('disk full');
      const after = useLibraryStore.getState();
      expect(after.entriesStatus).toEqual({ kind: 'error', message: 'disk full' });
      expect(after.entries).toHaveLength(1);
      expect(after.folderPath).toBe('/lib');
    });
  });

  describe('Selection + Compare', () => {
    it('selectEntry und setCompareSlot sind unabhaengig', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.setCompareSlot('/lib/b.png');
      const after = useLibraryStore.getState();
      expect(after.selectedPath).toBe('/lib/a.png');
      expect(after.compareSlotPath).toBe('/lib/b.png');
    });

    it('clearCompareSlot leert nur den Compare-Slot', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.setCompareSlot('/lib/b.png');
      s.clearCompareSlot();
      const after = useLibraryStore.getState();
      expect(after.selectedPath).toBe('/lib/a.png');
      expect(after.compareSlotPath).toBeNull();
    });
  });

  describe('Prep-Ops', () => {
    it('setPrepOps speichert pro Pfad, clearPrepOps entfernt selektiv', () => {
      const s = useLibraryStore.getState();
      s.setPrepOps('/lib/a.png', { rotate_deg: 3, fill_voids: 'reflect' });
      s.setPrepOps('/lib/b.png', { rotate_deg: 0, fill_voids: 'lama' });
      let prep = useLibraryStore.getState().prepOps;
      expect(Object.keys(prep)).toHaveLength(2);
      s.clearPrepOps('/lib/a.png');
      prep = useLibraryStore.getState().prepOps;
      expect(prep['/lib/a.png']).toBeUndefined();
      expect(prep['/lib/b.png']).toBeDefined();
    });

    it('clearPrepOps fuer unbekannten Pfad ist No-op', () => {
      const s = useLibraryStore.getState();
      s.setPrepOps('/lib/a.png', { rotate_deg: 3, fill_voids: 'reflect' });
      const before = useLibraryStore.getState().prepOps;
      s.clearPrepOps('/lib/c.png');
      const after = useLibraryStore.getState().prepOps;
      expect(after).toEqual(before);
    });

    // Canvas-Rotations-Overlay-Commit.
    it('commitPrepRotate schreibt rotate_deg fuer den selektierten Pfad', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.commitPrepRotate(12.5);
      const ops = useLibraryStore.getState().prepOps['/lib/a.png'];
      expect(ops?.rotate_deg).toBe(12.5);
      expect(ops?.fill_voids).toBe('reflect');
    });

    it('commitPrepRotate(0) loescht einen reinen Rotations-Eintrag (Auto-Clear)', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.commitPrepRotate(7);
      expect(useLibraryStore.getState().prepOps['/lib/a.png']).toBeDefined();
      s.commitPrepRotate(0);
      expect(useLibraryStore.getState().prepOps['/lib/a.png']).toBeUndefined();
    });

    it('commitPrepRotate erhaelt andere Ops (Flip) und loescht bei 0 NICHT', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.setPrepOps('/lib/a.png', {
        rotate_deg: 5,
        fill_voids: 'reflect',
        flip_h: true,
      });
      s.commitPrepRotate(0);
      const ops = useLibraryStore.getState().prepOps['/lib/a.png'];
      expect(ops?.rotate_deg).toBe(0);
      expect(ops?.flip_h).toBe(true);
    });

    // Bug „Vorschau veraltet" bei großen Q-Füllungen: der Commit muss den Live-Draft exakt
    // nachziehen. Reproduziert die Overlay-MouseUp, die anders rundet als das letzte MouseMove
    // (Draft 12,3 vs. Commit 12,4).
    it('commitPrepRotate zieht prepRotateDraft auf den committeten Winkel nach', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.setPrepRotateDraft(12.3); // letzter MouseMove-Wert
      s.commitPrepRotate(12.4); // abweichende MouseUp-Position
      const st = useLibraryStore.getState();
      expect(st.prepOps['/lib/a.png']?.rotate_deg).toBe(12.4);
      // Ohne diesen Sync bliebe der Draft auf 12,3 → rotateSettled=false →
      // frisch gefüllte Vorschau gälte fälschlich als „veraltet".
      expect(st.prepRotateDraft).toBe(12.4);
    });

    it('commitPrepRotate(0) synct den Draft auch im Auto-Clear-Fall auf 0', () => {
      const s = useLibraryStore.getState();
      s.selectEntry('/lib/a.png');
      s.setPrepRotateDraft(7);
      s.commitPrepRotate(0);
      expect(useLibraryStore.getState().prepRotateDraft).toBe(0);
    });

    it('commitPrepRotate ohne Selektion ist No-op', () => {
      const s = useLibraryStore.getState();
      s.selectEntry(null);
      s.commitPrepRotate(10);
      expect(useLibraryStore.getState().prepOps).toEqual({});
    });
  });

  describe('Search-Slot', () => {
    const HIT_A: SearchHit = { relative_path: 'a.png', score: 100, distance: 0 };
    const HIT_B: SearchHit = { relative_path: 'b.png', score: 92, distance: 0.08 };

    it('setSearchActive togglet das Flag', () => {
      const s = useLibraryStore.getState();
      s.setSearchActive(true);
      expect(useLibraryStore.getState().searchActive).toBe(true);
      s.setSearchActive(false);
      expect(useLibraryStore.getState().searchActive).toBe(false);
    });

    it('setSearchResults schreibt Treffer + Query-Pfad zusammen', () => {
      const s = useLibraryStore.getState();
      s.setSearchResults([HIT_A, HIT_B], 'a.png');
      const after = useLibraryStore.getState();
      expect(after.searchResults).toEqual([HIT_A, HIT_B]);
      expect(after.searchQueryPath).toBe('a.png');
    });

    it('setSearchResults(null, null) clear-t beide Felder zusammen', () => {
      const s = useLibraryStore.getState();
      s.setSearchResults([HIT_A], 'a.png');
      s.setSearchResults(null, null);
      const after = useLibraryStore.getState();
      expect(after.searchResults).toBeNull();
      expect(after.searchQueryPath).toBeNull();
    });
  });

  describe('Duplikat-Slot', () => {
    const CLUSTER: Cluster = {
      cluster_id: 0,
      members: [
        { relative_path: 'a.png', hamming_to_centroid: 0 },
        { relative_path: 'b.png', hamming_to_centroid: 3 },
      ],
    };

    it('setDuplicatesActive togglet das Flag', () => {
      const s = useLibraryStore.getState();
      s.setDuplicatesActive(true);
      expect(useLibraryStore.getState().duplicatesActive).toBe(true);
    });

    it('setDuplicateClusters schreibt Cluster + Singletons zusammen', () => {
      const s = useLibraryStore.getState();
      s.setDuplicateClusters([CLUSTER], ['c.png']);
      const after = useLibraryStore.getState();
      expect(after.duplicateClusters).toEqual([CLUSTER]);
      expect(after.duplicateSingletons).toEqual(['c.png']);
    });

    it('setDuplicateClusters(null, ...) leert Singletons automatisch mit', () => {
      const s = useLibraryStore.getState();
      s.setDuplicateClusters([CLUSTER], ['c.png']);
      s.setDuplicateClusters(null, ['ignored.png']);
      const after = useLibraryStore.getState();
      expect(after.duplicateClusters).toBeNull();
      expect(after.duplicateSingletons).toEqual([]);
    });

    it('setSearchStrictness aktualisiert die Stufe', () => {
      const s = useLibraryStore.getState();
      s.setSearchStrictness('strict');
      expect(useLibraryStore.getState().searchStrictness).toBe('strict');
      s.setSearchStrictness('loose');
      expect(useLibraryStore.getState().searchStrictness).toBe('loose');
    });
  });

  describe('Index-Lifecycle', () => {
    it('setIndexStatus / setIndexJobId / setIndexProgress sind unabhaengige Setter', () => {
      const s = useLibraryStore.getState();
      s.setIndexStatus('building');
      s.setIndexJobId('job-123');
      s.setIndexProgress({ current: 12, total: 100, phase: 'indexing' });
      const after = useLibraryStore.getState();
      expect(after.indexStatus).toBe('building');
      expect(after.indexJobId).toBe('job-123');
      expect(after.indexProgress).toEqual({ current: 12, total: 100, phase: 'indexing' });
    });

    it('setIndexProgress(null) clear-t den Fortschritt', () => {
      const s = useLibraryStore.getState();
      s.setIndexProgress({ current: 5, total: 50, phase: 'indexing' });
      s.setIndexProgress(null);
      expect(useLibraryStore.getState().indexProgress).toBeNull();
    });
  });

  describe('startOpenFolder reset-Verhalten', () => {
    it('wirft Such-/Duplikat-/Index-Slots weg, behaelt searchStrictness', () => {
      const s = useLibraryStore.getState();
      s.setSearchActive(true);
      s.setSearchResults([{ relative_path: 'a.png', score: 50, distance: 0.5 }], 'a.png');
      s.setDuplicatesActive(true);
      s.setDuplicateClusters(
        [
          {
            cluster_id: 0,
            members: [
              { relative_path: 'a.png', hamming_to_centroid: 0 },
              { relative_path: 'b.png', hamming_to_centroid: 2 },
            ],
          },
        ],
        ['c.png'],
      );
      s.setSearchStrictness('loose');
      s.setIndexStatus('fresh');
      s.setIndexJobId('job-xyz');
      s.setIndexProgress({ current: 10, total: 10, phase: 'indexing' });

      s.startOpenFolder();
      const after = useLibraryStore.getState();
      expect(after.searchActive).toBe(false);
      expect(after.searchResults).toBeNull();
      expect(after.searchQueryPath).toBeNull();
      expect(after.duplicatesActive).toBe(false);
      expect(after.duplicateClusters).toBeNull();
      expect(after.duplicateSingletons).toEqual([]);
      expect(after.indexStatus).toBe('unknown');
      expect(after.indexJobId).toBeNull();
      expect(after.indexProgress).toBeNull();
      // Präferenz bleibt erhalten über Ordner-Wechsel hinweg.
      expect(after.searchStrictness).toBe('loose');
    });
  });

  describe('Reset', () => {
    it('reset setzt zurueck auf Defaults', () => {
      const s = useLibraryStore.getState();
      s.setOpenFolderResult('/lib', [makeEntry()]);
      s.setPrepOps('/lib/a.png', { rotate_deg: 3, fill_voids: 'reflect' });
      s.selectEntry('/lib/a.png');
      s.reset();
      const after = useLibraryStore.getState();
      expect(after.folderPath).toBeNull();
      expect(after.entries).toEqual([]);
      expect(after.prepOps).toEqual({});
      expect(after.selectedPath).toBeNull();
    });
  });
});
