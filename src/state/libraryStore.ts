// Library-Werkbank-Store.
//
// Hält den aktiven Library-Ordner, die geladenen Einträge, den
// aktuellen Selection-Pfad, einen optionalen Compare-Slot, den Sort-
// Modus und die nicht-destruktiven ``prepOps`` pro Pfad. Schreibt
// **niemals** in die anderen Stores (Composer/Tiles/Generate/TilesQ) —
// das macht ``src/lib/sendToHandlers.ts`` über die Send-To-Funktionen.
//
// **Sitzungs-Scope:** ``prepOps`` ist In-Memory; jeder ``openFolder``-Aufruf wirft die Map weg.
// Persistenz wandert.
//
// **orthogonale Slots:** ``selectedPath`` und ``compareSlotPath`` sind unabhängig. Shift-Klick im
// Grid setzt den Compare-Slot zusätzlich zur normalen Selection.
//
// **additive Erweiterung**: Such- und Duplikat-Werkzeug hängen
// als zwei orthogonale Flags an derselben Store-Instanz. ``searchActive`` und ``duplicatesActive``
// sind unabhängig toggle-bar; ``indexStatus`` fällt beim ``openFolder`` zurück auf
// ``'unknown'``, weil ein neuer Ordner notwendigerweise einen neuen Index braucht.
//
// Import-Regel: ``state → api, state, lib``. Importiert werden nur Library-Typen — keine
// Cross-Store-Reads.

import { create } from 'zustand';

import type {
  Cluster,
  CropRect,
  IndexProgress,
  IndexStatus,
  LibraryEntry,
  PrepOperations,
  SearchHit,
  SortDir,
  SortMode,
} from '../lib/libraryTypes';
import {
  MAX_RECENT_LIBRARY_FOLDERS,
  defaultPrepOps,
  prepOpsAreAutoClearable,
} from '../lib/libraryTypes';
import {
  DUPLICATE_STRICTNESS_DEFAULT,
  type DuplicateStrictness,
} from '../lib/duplicate_strictness';

export type EntriesLoadStatus =
  | { kind: 'idle' }
  | { kind: 'loading' }
  | { kind: 'done' }
  | { kind: 'error'; message: string };

export interface LibraryStateShape {
  /** Resolved-Pfad der aktiven Library-Wurzel (``null`` = nichts offen). */
  folderPath: string | null;
  /** Zuletzt geöffnete Library-Ordner (Quick-Picks im FolderPicker, max
   * :data:`MAX_RECENT_LIBRARY_FOLDERS`). MRU-Reihenfolge: aktuellster zuerst. */
  recentPaths: string[];
  /** Einträge im aktiven Ordner (sortiert wie vom Backend geliefert). */
  entries: LibraryEntry[];
  /** Lifecycle-Status für ``POST /library/open``. */
  entriesStatus: EntriesLoadStatus;

  /** Aktuell ausgewählter Eintrag (Detail-Pane-Quelle). */
  selectedPath: string | null;
  /** Compare-Slot — wenn gesetzt, schaltet das Detail-Pane auf Compare-Layout um. ``selectedPath``
   * bleibt erhalten. */
  compareSlotPath: string | null;

  /** Sortier-Achse für das Grid (UI-only, Default ``'name'``). */
  sortMode: SortMode;
  /** Sortier-Richtung für die Roh-Achsen. Default ``'asc'``. Gilt für name/modified/created/size;
   * duplicates/similarity ignorieren sie (eigene feste Reihenfolge). */
  sortDir: SortDir;

  /** Nicht-destruktive Prep-Operationen pro Pfad. Key = ``absolute_path``.
   * Identity-Pfad (rotate=0, crop=null) wird nicht hier gespeichert —
   * der Aufrufer ruft ``clearPrepOps`` statt einer Identity-Belegung. */
  prepOps: Record<string, PrepOperations>;

  /** Live-Rotations-Draft für die DetailPane-Vorschau.
   *
   * Wird im PrepZone-Slider bei jedem Tick geschrieben (vor dem
   * eigentlichen ``prepOps``-Commit, der erst bei MouseUp feuert) und
   * vom ``DetailPane`` als CSS-``transform: rotate(…)``-Vorschau gelesen.
   * Beim ``selectEntry`` fällt der Wert auf
   * ``prepOps[newPath]?.rotate_deg ?? 0`` zurück, damit der Sprung
   * nahtlos ist. Liegt **außerhalb** von ``prepOps``, weil er rein
   * UI-State ist und keinen Server-Roundtrip auslöst. */
  prepRotateDraft: number;

  /** Ob das „Zuschneiden"-Werkzeug aktiv ist (Toggle in der PrepZone). Reiner UI-State, der das
   * Crop-Overlay im DetailPane ein-/ ausblendet. Beim ``selectEntry``/``openFolder`` fällt er auf
   * ``false`` — der Tool-Zustand wandert nicht zwischen Einträgen. */
  cropActive: boolean;

  /** Live-Crop-Draft für das DetailPane-Overlay. Wird beim Ziehen/Resizen des Rahmens bei jedem
   * Tick geschrieben (analog ``prepRotateDraft``), damit das Overlay flüssig folgt;
   * ``prepOps.crop`` selbst committet erst bei MouseUp. ``null`` = kein aktiver Draft (Overlay
   * rendert dann aus ``prepOps[path].crop`` bzw. dem Default-Rahmen). Beim ``selectEntry`` folgt
   * er ``prepOps[path].crop``. */
  prepCropDraft: CropRect | null;


  /** Such-Toggle in der LibraryPanel-Toolbar. Orthogonal zum Duplikat-Toggle; beide können
   * gleichzeitig aktiv sein. */
  searchActive: boolean;
  /** Trefferliste der letzten Suche; ``null`` = noch nicht gesucht.
   * Leere Liste = gesucht, aber keine Treffer (selten — Selbst-Match
   * landet typischerweise als erstes Element). */
  searchResults: SearchHit[] | null;
  /** ``LibraryEntry.relative_path`` der Query — erlaubt dem Frontend, stale Responses zu erkennen,
   * falls man die Selection während des Requests gewechselt hat. */
  searchQueryPath: string | null;


  /** Duplikat-Toggle in der LibraryPanel-Toolbar. */
  duplicatesActive: boolean;
  /** Cluster aus dem letzten ``/duplicates``-Call; ``null`` = noch nicht
   * berechnet. Leere Liste = berechnet, aber keine Cluster gefunden
   * (alle Einträge sind Singletons). */
  duplicateClusters: Cluster[] | null;
  /** Singleton-Pfade aus dem letzten ``/duplicates``-Call. Leer wenn
   * ``duplicateClusters === null`` (noch nicht berechnet). */
  duplicateSingletons: string[];
  /** Aktuell gewählte Strenge-Stufe. Wird beim ``openFolder`` **nicht** zurückgesetzt —
   * Präferenz gilt ordner-uebergreifend. */
  searchStrictness: DuplicateStrictness;


  /** Status des persistierten ``_textureindex.json``. ``'unknown'`` beim
   * ``openFolder``, ``'fresh'`` nach erfolgreicher Indexierung,
   * ``'building'`` während eines laufenden Jobs. */
  indexStatus: IndexStatus;
  /** ``job_id`` des aktuell laufenden Index-Jobs; ``null`` wenn kein Job aktiv. Toast-Komponente
   * liest das. */
  indexJobId: string | null;
  /** Live-Fortschritt des Index-Jobs; ``null`` außerhalb ``'building'``. */
  indexProgress: IndexProgress | null;
}

export interface LibraryActions {
  /** Setzt Lifecycle auf ``loading``, leert ``entries``, verwirft ``prepOps`` sowie
   * Selection/Compare. Setzt auch die Such-/Duplikat-Slots zurück und fällt ``indexStatus`` auf
   * ``'unknown'``. ``searchStrictness`` bleibt erhalten. */
  startOpenFolder: () => void;
  /** Final-State eines erfolgreichen ``library/open``-Roundtrips. */
  setOpenFolderResult: (folderPath: string, entries: LibraryEntry[]) => void;
  /** Error-State; ``folderPath``/``entries`` bleiben unverändert, damit
   * der User die letzte funktionierende Library sieht. */
  setOpenFolderError: (message: string) => void;
  /** Selection-Setter (Click). ``null`` clearen erlaubt. */
  selectEntry: (path: string | null) => void;
  /** Compare-Slot setzen (Shift-Klick). */
  setCompareSlot: (path: string | null) => void;
  /** Compare-Slot leeren (Schliessen-Button im Compare-Layout). */
  clearCompareSlot: () => void;
  /** Sort-Achse wählen. */
  setSortMode: (mode: SortMode) => void;
  /** Sort-Richtung setzen. */
  setSortDir: (dir: SortDir) => void;
  /** Prep-Ops für einen Pfad schreiben. Aufrufer normalisiert den
   * Identity-Fall (rotate=0+crop=null) und ruft :func:`clearPrepOps`
   * statt eines Identity-Setters — sonst sammeln sich „leere" Einträge. */
  setPrepOps: (path: string, ops: PrepOperations) => void;
  /** Prep-Ops für einen Pfad entfernen. */
  clearPrepOps: (path: string) => void;
  /** Live-Rotations-Draft setzen (Slider-Tick). Schreibt nicht in ``prepOps``; der Aufrufer
   * (PrepZone) ruft :func:`setPrepOps` erst beim Slider-Commit (MouseUp/Blur). */
  setPrepRotateDraft: (deg: number) => void;
  /** Rotations-Commit für den selektierten Pfad (Canvas-Rotations-Overlay, MouseUp/Keyup). Schreibt
   * ``rotate_deg`` über den aktuellen Stand und löscht den Eintrag bei Auto-Clear-Identität —
   * verhält sich exakt wie der PrepZone-Slider-Commit. No-op ohne Selektion. */
  commitPrepRotate: (deg: number) => void;
  /** „Zuschneiden"-Werkzeug an/aus. */
  setCropActive: (v: boolean) => void;
  /** Live-Crop-Draft setzen (Overlay-Drag). Schreibt nicht in ``prepOps``; der Aufrufer
   * (CropOverlay) committet ``crop`` erst bei MouseUp über :func:`setPrepOps`. */
  setPrepCropDraft: (crop: CropRect | null) => void;
  /** Komplett-Reset (Tests, AppShell-Mount). */
  reset: () => void;

  // Search-Toggle + Resultate.
  setSearchActive: (v: boolean) => void;
  /** Setzt Resultate + Query-Pfad in einem Aufruf, damit beide Felder
   * niemals divergieren. ``null`` clearen = "noch nicht gesucht". */
  setSearchResults: (hits: SearchHit[] | null, queryPath: string | null) => void;

  // Duplicate-Toggle + Resultate.
  setDuplicatesActive: (v: boolean) => void;
  /** Setzt Cluster + Singletons in einem Aufruf, damit der Geometrie-
   * Adapter konsistent rendert. ``null`` clearen = "noch nicht berechnet";
   * Singletons werden in diesem Fall auf ``[]`` gesetzt. */
  setDuplicateClusters: (clusters: Cluster[] | null, singletons: string[]) => void;
  /** Strenge-Stufe wählen. Der Aufrufer (DuplicateToggle) ruft bei aktivem Duplikat-Toggle
   * anschließend ``triggerDuplicates()`` neu. */
  setSearchStrictness: (s: DuplicateStrictness) => void;

  // Index-Lifecycle.
  setIndexStatus: (s: IndexStatus) => void;
  setIndexJobId: (id: string | null) => void;
  setIndexProgress: (p: IndexProgress | null) => void;
}

export const LIBRARY_DEFAULTS: LibraryStateShape = {
  folderPath: null,
  recentPaths: [],
  entries: [],
  entriesStatus: { kind: 'idle' },
  selectedPath: null,
  compareSlotPath: null,
  sortMode: 'name',
  sortDir: 'asc',
  prepOps: {},
  prepRotateDraft: 0,
  cropActive: false,
  prepCropDraft: null,
  // Such-Slot
  searchActive: false,
  searchResults: null,
  searchQueryPath: null,
  // Duplikat-Slot
  duplicatesActive: false,
  duplicateClusters: null,
  duplicateSingletons: [],
  searchStrictness: DUPLICATE_STRICTNESS_DEFAULT,
  // Index-Lifecycle
  indexStatus: 'unknown',
  indexJobId: null,
  indexProgress: null,
};

function pushRecent(existing: string[], path: string): string[] {
  const dedup = existing.filter((p) => p !== path);
  return [path, ...dedup].slice(0, MAX_RECENT_LIBRARY_FOLDERS);
}

export const useLibraryStore = create<LibraryStateShape & LibraryActions>(
  (set, get) => ({
    ...LIBRARY_DEFAULTS,

    startOpenFolder: () =>
      set({
        entriesStatus: { kind: 'loading' },
        entries: [],
        selectedPath: null,
        compareSlotPath: null,
        // PrepOps wandern weg, sobald die Library wechselt (oder nochmal geöffnet wird). Der
        // Live-Draft folgt mit. Crop-Tool + Crop-Draft ebenso zurücksetzen.
        prepOps: {},
        prepRotateDraft: 0,
        cropActive: false,
        prepCropDraft: null,
        // Such-/Duplikat-Resultate und Index-Status gelten nur für den vorigen Ordner. Toggles
        // bleiben in OFF, Toast verschwindet. ``searchStrictness`` bleibt bewusst erhalten —
        // User-Präferenz.
        searchActive: false,
        searchResults: null,
        searchQueryPath: null,
        duplicatesActive: false,
        duplicateClusters: null,
        duplicateSingletons: [],
        indexStatus: 'unknown',
        indexJobId: null,
        indexProgress: null,
      }),

    setOpenFolderResult: (folderPath, entries) =>
      set((s) => ({
        folderPath,
        entries,
        entriesStatus: { kind: 'done' },
        recentPaths: pushRecent(s.recentPaths, folderPath),
      })),

    setOpenFolderError: (message) =>
      set({ entriesStatus: { kind: 'error', message } }),

    selectEntry: (path) =>
      // Live-Draft folgt der gespeicherten Rotation des neuen Eintrags (oder 0 bei leerem
      // ``prepOps``); ohne diesen Reset schleppt sich der Slider-Wert des vorigen Eintrags ins
      // DetailPane.
      set((s) => ({
        selectedPath: path,
        prepRotateDraft:
          path !== null && s.prepOps[path] !== undefined
            ? s.prepOps[path].rotate_deg
            : 0,
        // Crop-Tool fällt beim Eintrag-Wechsel zu; der Crop-Draft folgt dem gespeicherten
        // ``crop`` des neuen Eintrags (oder null).
        cropActive: false,
        prepCropDraft:
          path !== null && s.prepOps[path] !== undefined
            ? (s.prepOps[path].crop ?? null)
            : null,
      })),

    setCompareSlot: (path) => set({ compareSlotPath: path }),

    clearCompareSlot: () => set({ compareSlotPath: null }),

    setSortMode: (mode) => set({ sortMode: mode }),

    setSortDir: (dir) => set({ sortDir: dir }),

    setPrepOps: (path, ops) =>
      set((s) => ({ prepOps: { ...s.prepOps, [path]: ops } })),

    clearPrepOps: (path) =>
      set((s) => {
        if (!(path in s.prepOps)) return s;
        const next = { ...s.prepOps };
        delete next[path];
        return { prepOps: next };
      }),

    setPrepRotateDraft: (deg) => set({ prepRotateDraft: deg }),

    // Identisch zum PrepZone-Slider-Commit (``commitOps``): über den aktuellen Stand spreaden,
    // dann Auto-Clear-Identität → ``clearPrepOps``, sonst ``setPrepOps``. So committen
    // Slider/Number und Canvas-Overlay gleich.
    commitPrepRotate: (deg) => {
      const { selectedPath, prepOps } = get();
      if (selectedPath === null) return;
      // Den Live-Draft exakt auf den committeten Winkel ziehen. Sonst lief ``prepRotateDraft`` dem
      // committeten ``ops.rotate_deg`` um einen Snap-Schritt hinterher — die
      // ``RotationScaleOverlay``-MouseUp ruft nur ``onCommit`` (nicht ``onChange``), und ihre
      // Pixelposition kann anders auf 0,1° runden als das letzte MouseMove. Die DetailPane-Frische
      // prüft ``rotateDraft === committedRotate`` strikt; eine solche Mini-Differenz ließ die
      // frisch gefüllte Q-Vorschau fälschlich als „veraltet" gelten.
      set({ prepRotateDraft: deg });
      const next: PrepOperations = {
        ...(prepOps[selectedPath] ?? defaultPrepOps()),
        rotate_deg: deg,
      };
      if (prepOpsAreAutoClearable(next)) {
        get().clearPrepOps(selectedPath);
      } else {
        get().setPrepOps(selectedPath, next);
      }
    },

    setCropActive: (v) => set({ cropActive: v }),

    setPrepCropDraft: (crop) => set({ prepCropDraft: crop }),

    reset: () => set(LIBRARY_DEFAULTS),

    // Search-Setter.
    setSearchActive: (v) => set({ searchActive: v }),
    setSearchResults: (hits, queryPath) =>
      set({ searchResults: hits, searchQueryPath: queryPath }),

    // Duplicate-Setter.
    setDuplicatesActive: (v) => set({ duplicatesActive: v }),
    setDuplicateClusters: (clusters, singletons) =>
      set({
        duplicateClusters: clusters,
        // ``null`` clearen → Singletons-Liste leeren, sonst könnten sich
        // veraltete Singletons aus einem früheren Lauf halten.
        duplicateSingletons: clusters === null ? [] : singletons,
      }),
    setSearchStrictness: (s) => set({ searchStrictness: s }),

    // Index-Setter.
    setIndexStatus: (s) => set({ indexStatus: s }),
    setIndexJobId: (id) => set({ indexJobId: id }),
    setIndexProgress: (p) => set({ indexProgress: p }),
  }),
);

// ---------------------------------------------------------------------------
// Selektor-Hooks (analog ``useTiles*``).
// ---------------------------------------------------------------------------

export function useLibraryFolderPath(): string | null {
  return useLibraryStore((s) => s.folderPath);
}

export function useLibraryEntries(): LibraryEntry[] {
  return useLibraryStore((s) => s.entries);
}

export function useLibraryEntriesStatus(): EntriesLoadStatus {
  return useLibraryStore((s) => s.entriesStatus);
}

export function useLibrarySelectedPath(): string | null {
  return useLibraryStore((s) => s.selectedPath);
}

export function useLibraryCompareSlotPath(): string | null {
  return useLibraryStore((s) => s.compareSlotPath);
}

export function useLibrarySortMode(): SortMode {
  return useLibraryStore((s) => s.sortMode);
}

export function useLibrarySortDir(): SortDir {
  return useLibraryStore((s) => s.sortDir);
}

export function useLibraryRecentPaths(): string[] {
  return useLibraryStore((s) => s.recentPaths);
}

export function useLibraryPrepOps(): Record<string, PrepOperations> {
  return useLibraryStore((s) => s.prepOps);
}

/** Selektor: liefert die Prep-Ops eines konkreten Pfads (oder
 * ``undefined``). Bequem für die Send-To-Buttons + DetailPane-Badge. */
export function useLibraryPrepOpsFor(
  path: string | null,
): PrepOperations | undefined {
  return useLibraryStore((s) => (path === null ? undefined : s.prepOps[path]));
}

/** Live-Rotations-Draft für die DetailPane-CSS-Vorschau.
 *
 * Wird vom PrepZone-Slider live geschrieben; gelesen vom DetailPane,
 * das das aktive Vorschau-``<img>`` mit ``transform: rotate(…deg)``
 * dreht (schwarzer Hintergrund-Container macht die Eck-Dreiecke
 * sichtbar). Bei ``selectedPath``-Wechsel fällt der Wert auf den
 * gespeicherten ``prepOps``-Eintrag bzw. 0 zurück (siehe
 * :func:`selectEntry`). */
export function useLibraryPrepRotateDraft(): number {
  return useLibraryStore((s) => s.prepRotateDraft);
}

/** Ob das „Zuschneiden"-Werkzeug aktiv ist (Overlay sichtbar). */
export function useLibraryCropActive(): boolean {
  return useLibraryStore((s) => s.cropActive);
}

/** Live-Crop-Draft für das DetailPane-Overlay. */
export function useLibraryPrepCropDraft(): CropRect | null {
  return useLibraryStore((s) => s.prepCropDraft);
}


export function useLibrarySearchActive(): boolean {
  return useLibraryStore((s) => s.searchActive);
}

export function useLibrarySearchResults(): SearchHit[] | null {
  return useLibraryStore((s) => s.searchResults);
}

export function useLibrarySearchQueryPath(): string | null {
  return useLibraryStore((s) => s.searchQueryPath);
}

export function useLibraryDuplicatesActive(): boolean {
  return useLibraryStore((s) => s.duplicatesActive);
}

export function useLibraryDuplicateClusters(): Cluster[] | null {
  return useLibraryStore((s) => s.duplicateClusters);
}

export function useLibraryDuplicateSingletons(): string[] {
  return useLibraryStore((s) => s.duplicateSingletons);
}

export function useLibraryStrictness(): DuplicateStrictness {
  return useLibraryStore((s) => s.searchStrictness);
}

export function useLibraryIndexStatus(): IndexStatus {
  return useLibraryStore((s) => s.indexStatus);
}

export function useLibraryIndexJobId(): string | null {
  return useLibraryStore((s) => s.indexJobId);
}

export function useLibraryIndexProgress(): IndexProgress | null {
  return useLibraryStore((s) => s.indexProgress);
}
