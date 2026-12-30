// Tiles-Q-Store für den Nahtlos-Q-Modus (UC-TilesQ).
//
// Schwester zu ``tilesStore.ts``. Eigener Store ohne Cross-Import.
// Unterschiede zum Store:
//
// * ``softEdge`` raus.
// * ``patchPx`` rein (Quilting-Patch-Kantenlänge).
// * ``tolerance`` rein (L2-Toleranz für Patch-Sampling).
// * ``seed`` rein als persistenter State.
//
// Import-Regel: ``state → lib`` — Typen liegen in ``src/lib/tilesQTypes.ts``, damit auch pure
// Helfer + UI sie sehen.

import { create } from 'zustand';

import {
  TILES_Q_DEFAULT_PATCH_PX,
  TILES_Q_DEFAULT_SEAM_WIDTH_PX,
  TILES_Q_DEFAULT_TILE_PX,
  TILES_Q_DEFAULT_TOLERANCE,
  type CellBakeQ,
  type CellTransformQ,
  type CompositionQEntry,
  type GridLayoutQ,
  type TilesQCropSlice,
  type TilesQSampleSlice,
} from '../lib/tilesQTypes';

export type {
  CellBakeQ,
  CellTransformQ,
  CompositionQEntry,
  GridLayoutQ,
  TilesQCropSlice,
  TilesQSampleSlice,
} from '../lib/tilesQTypes';

/** Stabiler Map-Key für den ``cellBakes``-Slice aus Zell-Koordinaten
 * (1:1 zu ``tilesCellKey`` der KI-Seite). */
export function tilesQCellKey(row: number, col: number): string {
  return `${row}/${col}`;
}

/** Lifecycle-Status des ``POST /tiles-q-compose``-Roundtrips. Spiegelt :type:`TilesComposeStatus`,
 * eigenständig deklariert (kein Cross-Modul-Import). */
export type TilesQComposeStatus =
  | { kind: 'idle' }
  | { kind: 'running' }
  | { kind: 'done'; composition: CompositionQEntry }
  | { kind: 'error'; message: string };

/** Aktiver Schritt im 3-Schritt-Wizard (1:1-Spiegel von :type:`TilesStep` auf der KI-Seite).
 *
 * - ``'crop'``    — Sample auswählen, Crop-Rahmen + Tile-Pixelmasse setzen.
 * - ``'grid'``    — Kachel-Grid komponieren (Rotate/Flip/Edge-Add) +
 *                   Quilting-Parameter, dann „Komponieren" drücken.
 * - ``'preview'`` — fertiges Komposit-PNG ansehen (read-only, außer
 *                   Zurück-Sprung). Wird automatisch erreicht, wenn
 *                   ``setComposeDone`` feuert.
 *
 * Die Step-Wahl ist eine reine UI-Angelegenheit; ``crop``, ``grid`` und
 * ``currentComposition`` leben unabhängig davon weiter — der User kann
 * frei zwischen Schritten wechseln, ohne Daten zu verlieren. */
export type TilesQStep = 'crop' | 'grid' | 'preview';

/** Default-Initialwerte für den Crop-Slice. */
export const TILES_Q_CROP_DEFAULTS: TilesQCropSlice = {
  x: 0,
  y: 0,
  zoom: 1.0,
  tileWPx: TILES_Q_DEFAULT_TILE_PX,
  tileHPx: TILES_Q_DEFAULT_TILE_PX,
  frameHShare: null,
  frameOffsetX: 0,
  frameOffsetY: 0,
};

/** Default-Grid: 1x1, Zelle (0,0) ohne Rotation oder Flip. */
export const TILES_Q_GRID_DEFAULT: GridLayoutQ = [
  { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
];

export interface TilesQStateShape {
  /** Geladenes Sample-Foto (File + Pixel-Maße + Object-URL). */
  sample: TilesQSampleSlice | null;
  /** Rechteckiger Pan/Zoom-Crop + Tile-Pixelmaße. */
  crop: TilesQCropSlice;
  /** Grid-Layout: M*N Zellen mit Per-Cell-Transformen. */
  grid: GridLayoutQ;
  /** Naht-Maskenbreite in Pixeln. */
  seamWidthPx: number;
  /** Quilting-Patch-Kantenlänge in Pixeln. */
  patchPx: number;
  /** L2-Toleranz für das Patch-Sampling. */
  tolerance: number;
  /** Basis-Seed (UI hat einen Würfel-Button). */
  seed: number;
  /** Lifecycle des Compose-POST. */
  composeStatus: TilesQComposeStatus;
  /** Letzte vom Endpoint persistierte Komposition. */
  currentComposition: CompositionQEntry | null;
  /** Aktiver Schritt im 3-Schritt-Wizard (Crop → Kacheln → Vorschau).
   * ``setSample``/``clearSample``/``clearCurrentComposition`` zählen als Edit-Intent →
   * ``'crop'``; ``setComposeDone`` schaltet automatisch auf ``'preview'``. */
  step: TilesQStep;
  /** Letzte gemessene Pixel-Größe des CropCanvas-Viewports.
   *
   * Persistiert im Store statt im Panel-State, weil der canvasHost-Div **nur in Schritt
   * ``'crop'``** im DOM ist (Schritte ``'grid'`` und ``'preview'`` zeigen eine andere
   * Layout-Variante). Ohne diesen Viewport würden ``CropThumbnailQ`` und ``GridEditorQ`` in
   * Schritt 2 einen leeren ``cropRect`` rendern (= keine Foto-Hintergründe). */
  cropViewport: { w: number; h: number };
  /** Gebackene Per-Zellen-Raster („Ecken füllen"), key ``"row/col"``. Der Compose-Builder injiziert
   * die ``cellId`` als ``filled_cell_id``; der ``previewObjectUrl`` versorgt das ``<img>`` im
   * GridEditorQ. 1:1 zum ``cellBakes``-Slice der KI-Seite (``tilesStore``). */
  cellBakes: Record<string, CellBakeQ>;
}

export interface TilesQActions {
  /** Schreibt das Sample, revoke't alte ObjectURLs und resettet Crop + Grid + Composition.
   * ``patchPx``/``tolerance``/``seed`` bleiben — der User könnte zwei Samples mit den gleichen
   * Quilting-Parametern vergleichen. */
  setSample: (sample: TilesQSampleSlice) => void;
  /** Entfernt das aktuelle Sample und revoke't den ObjectURL. */
  clearSample: () => void;
  setCropPan: (x: number, y: number) => void;
  setCropZoom: (zoom: number) => void;
  setCropZoomAndPan: (zoom: number, x: number, y: number) => void;
  setTileSize: (tileWPx: number, tileHPx: number) => void;
  /** Override für die visuelle Rahmen-Höhe (Anteil ``viewport.h``).
   * ``null`` = Default-Share-Geometrie zurückholen. */
  setFrameHShare: (share: number | null) => void;
  /** Verschiebt den Frame-Mittelpunkt vom Viewport-Mittelpunkt in CSS-Pixeln
   * (asymmetrischer Edge-Drag). Geometrie klemmt auf Viewport-Grenzen. */
  setFrameOffset: (x: number, y: number) => void;
  resetCrop: () => void;
  /** Komplett neues Grid setzen. */
  setGrid: (grid: GridLayoutQ) => void;
  /** Fügt eine einzelne Zelle hinzu (Replace-Semantik). */
  addCell: (cell: CellTransformQ) => void;
  /** Patcht ein Subset der Felder einer Zelle. No-op bei nicht-Treffer. */
  updateCell: (
    row: number,
    col: number,
    patch: Partial<Omit<CellTransformQ, 'row' | 'col'>>,
  ) => void;
  /** Entfernt die Zelle. No-op bei nicht-Treffer. */
  removeCell: (row: number, col: number) => void;
  resetGrid: () => void;
  setSeamWidthPx: (v: number) => void;
  setPatchPx: (v: number) => void;
  setTolerance: (v: number) => void;
  setSeed: (v: number) => void;
  setComposeRunning: () => void;
  setComposeDone: (composition: CompositionQEntry) => void;
  setComposeError: (message: string) => void;
  setComposeIdle: () => void;
  clearCurrentComposition: () => void;
  /** Setzt den aktiven Wizard-Schritt. Der Aufrufer (Stepper-UI) ist
   * dafür verantwortlich, ``'preview'`` nur dann zu erlauben, wenn
   * ``currentComposition`` existiert — der Store erzwingt das nicht. */
  setStep: (step: TilesQStep) => void;
  /** Schreibt die zuletzt gemessenen Pixelmasse des CropCanvas-Viewports
   * — siehe ``cropViewport``-Doku im State-Shape. */
  setCropViewport: (w: number, h: number) => void;
  /** Setzt/ersetzt den Bake einer Zelle (revoke't den alten ObjectURL bei Ersatz). */
  setCellBake: (row: number, col: number, bake: CellBakeQ) => void;
  /** Droppt den Bake einer Zelle (+ revoke). No-op, wenn keiner liegt. */
  clearCellBake: (row: number, col: number) => void;
  reset: () => void;
}

export const TILES_Q_DEFAULTS: TilesQStateShape = {
  sample: null,
  crop: { ...TILES_Q_CROP_DEFAULTS },
  grid: TILES_Q_GRID_DEFAULT.map((c) => ({ ...c })),
  seamWidthPx: TILES_Q_DEFAULT_SEAM_WIDTH_PX,
  patchPx: TILES_Q_DEFAULT_PATCH_PX,
  tolerance: TILES_Q_DEFAULT_TOLERANCE,
  seed: 0,
  composeStatus: { kind: 'idle' },
  currentComposition: null,
  step: 'crop',
  cropViewport: { w: 0, h: 0 },
  cellBakes: {},
};

function revokeIfPresent(url: string | undefined | null): void {
  if (!url) return;
  try {
    URL.revokeObjectURL(url);
  } catch {
    /* URL evtl. schon ungültig — wie im Composer ignorieren. */
  }
}

/** Revoke't alle ObjectURLs eines ``cellBakes``-Maps (Invalidierung/Reset). */
function revokeAllBakesQ(bakes: Record<string, CellBakeQ>): void {
  for (const bake of Object.values(bakes)) {
    revokeIfPresent(bake.previewObjectUrl);
  }
}

/** Patch, das **alle** Bakes droppt (+ revoke) — oder ``undefined``, wenn
 * keine existieren (kein Re-Render-Sturm beim rAF-Pan). 1:1 zu ``dropAllBakes``
 * (KI). */
function dropAllBakesQ(
  s: TilesQStateShape,
): { cellBakes: Record<string, CellBakeQ> } | undefined {
  if (Object.keys(s.cellBakes).length === 0) return undefined;
  revokeAllBakesQ(s.cellBakes);
  return { cellBakes: {} };
}

/** Patch, das den Bake **einer** Zelle droppt (+ revoke) — oder ``undefined``,
 * wenn an (row, col) keiner liegt. */
function dropBakeAtQ(
  s: TilesQStateShape,
  row: number,
  col: number,
): { cellBakes: Record<string, CellBakeQ> } | undefined {
  const key = tilesQCellKey(row, col);
  const bake = s.cellBakes[key];
  if (bake === undefined) return undefined;
  revokeIfPresent(bake.previewObjectUrl);
  const next = { ...s.cellBakes };
  delete next[key];
  return { cellBakes: next };
}

export const useTilesQStore = create<TilesQStateShape & TilesQActions>(
  (set, get) => ({
    ...TILES_Q_DEFAULTS,

    setSample: (sample) => {
      const before = get();
      if (
        before.sample?.objectUrl &&
        before.sample.objectUrl !== sample.objectUrl
      ) {
        revokeIfPresent(before.sample.objectUrl);
      }
      if (before.currentComposition?.previewObjectUrl) {
        revokeIfPresent(before.currentComposition.previewObjectUrl);
      }
      revokeAllBakesQ(before.cellBakes);
      set({
        sample,
        crop: { ...TILES_Q_CROP_DEFAULTS },
        grid: TILES_Q_GRID_DEFAULT.map((c) => ({ ...c })),
        currentComposition: null,
        composeStatus: { kind: 'idle' },
        step: 'crop',
        cellBakes: {},
      });
    },

    clearSample: () => {
      const before = get();
      revokeIfPresent(before.sample?.objectUrl);
      revokeIfPresent(before.currentComposition?.previewObjectUrl);
      revokeAllBakesQ(before.cellBakes);
      set({
        sample: null,
        crop: { ...TILES_Q_CROP_DEFAULTS },
        grid: TILES_Q_GRID_DEFAULT.map((c) => ({ ...c })),
        currentComposition: null,
        composeStatus: { kind: 'idle' },
        step: 'crop',
        cellBakes: {},
      });
    },

    // Crop-Setter invalidieren **alle** Bakes (das gebackene Raster wird aus
    // dem Crop-Ausschnitt gerendert — änderter Crop ⇒ stale Raster). 1:1 zur
    // KI-Seite; ``dropAllBakesQ`` liefert nur dann ein Patch, wenn überhaupt
    // Bakes existieren (kein rAF-Pan-Overhead im Normalfall).
    setCropPan: (x, y) => set((s) => ({ crop: { ...s.crop, x, y }, ...dropAllBakesQ(s) })),

    setCropZoom: (zoom) => set((s) => ({ crop: { ...s.crop, zoom }, ...dropAllBakesQ(s) })),

    setCropZoomAndPan: (zoom, x, y) =>
      set((s) => ({ crop: { ...s.crop, zoom, x, y }, ...dropAllBakesQ(s) })),

    setTileSize: (tileWPx, tileHPx) =>
      set((s) => ({ crop: { ...s.crop, tileWPx, tileHPx }, ...dropAllBakesQ(s) })),

    setFrameHShare: (share) =>
      set((s) => ({ crop: { ...s.crop, frameHShare: share }, ...dropAllBakesQ(s) })),

    setFrameOffset: (x, y) =>
      set((s) => ({
        crop: { ...s.crop, frameOffsetX: x, frameOffsetY: y },
        ...dropAllBakesQ(s),
      })),

    resetCrop: () =>
      set((s) => ({ crop: { ...TILES_Q_CROP_DEFAULTS }, ...dropAllBakesQ(s) })),

    setGrid: (grid) => set((s) => ({ grid, ...dropAllBakesQ(s) })),

    addCell: (cell) =>
      set((s) => {
        const filtered = s.grid.filter(
          (c) => !(c.row === cell.row && c.col === cell.col),
        );
        // Replace-Semantik: ein evtl. vorhandener Bake derselben Position
        // gehört zum alten Transform ⇒ droppen.
        return { grid: [...filtered, cell], ...dropBakeAtQ(s, cell.row, cell.col) };
      }),

    // Jeder ``updateCell`` ist eine Transform-Änderung (rot90/flip/zoom/ fine_angle) ⇒ der Bake
    // dieser Zelle wird stale.
    updateCell: (row, col, patch) =>
      set((s) => ({
        grid: s.grid.map((c) =>
          c.row === row && c.col === col ? { ...c, ...patch } : c,
        ),
        ...dropBakeAtQ(s, row, col),
      })),

    removeCell: (row, col) =>
      set((s) => ({
        grid: s.grid.filter((c) => !(c.row === row && c.col === col)),
        ...dropBakeAtQ(s, row, col),
      })),

    resetGrid: () =>
      set((s) => ({
        grid: TILES_Q_GRID_DEFAULT.map((c) => ({ ...c })),
        ...dropAllBakesQ(s),
      })),

    setSeamWidthPx: (v) => set({ seamWidthPx: v }),
    setPatchPx: (v) => set({ patchPx: v }),
    setTolerance: (v) => set({ tolerance: v }),
    setSeed: (v) => set({ seed: v }),

    setComposeRunning: () => set({ composeStatus: { kind: 'running' } }),

    setComposeDone: (composition) => {
      const before = get();
      if (
        before.currentComposition?.previewObjectUrl &&
        before.currentComposition.previewObjectUrl !==
          composition.previewObjectUrl
      ) {
        revokeIfPresent(before.currentComposition.previewObjectUrl);
      }
      // Atomarer Swap: Status + Komposition + Schritt in einem ``set(...)``, damit der Wizard
      // direkt nach dem Komponieren (und nach jedem Reroll) in den Vorschau-Schritt springt.
      set({
        composeStatus: { kind: 'done', composition },
        currentComposition: composition,
        step: 'preview',
      });
    },

    setComposeError: (message) =>
      set({ composeStatus: { kind: 'error', message } }),

    setComposeIdle: () => set({ composeStatus: { kind: 'idle' } }),

    clearCurrentComposition: () => {
      const before = get();
      revokeIfPresent(before.currentComposition?.previewObjectUrl);
      set({
        currentComposition: null,
        composeStatus: { kind: 'idle' },
        step: 'crop',
      });
    },

    setStep: (step) => set({ step }),

    setCropViewport: (w, h) => set({ cropViewport: { w, h } }),

    setCellBake: (row, col, bake) =>
      set((s) => {
        const key = tilesQCellKey(row, col);
        const prev = s.cellBakes[key];
        if (prev && prev.previewObjectUrl !== bake.previewObjectUrl) {
          revokeIfPresent(prev.previewObjectUrl);
        }
        return { cellBakes: { ...s.cellBakes, [key]: bake } };
      }),

    clearCellBake: (row, col) => set((s) => dropBakeAtQ(s, row, col) ?? {}),

    reset: () => {
      // Sample- + Kompositions- + Bake-ObjectURLs freigeben (sonst Leck bei
      // Remount mit lebendem Sample), analog ``clearSample``.
      const before = get();
      revokeAllBakesQ(before.cellBakes);
      revokeIfPresent(before.sample?.objectUrl);
      revokeIfPresent(before.currentComposition?.previewObjectUrl);
      set({
        ...TILES_Q_DEFAULTS,
        crop: { ...TILES_Q_CROP_DEFAULTS },
        grid: TILES_Q_GRID_DEFAULT.map((c) => ({ ...c })),
        cellBakes: {},
      });
    },
  }),
);

// Selektor-Hooks. ---------------------------------------------------------------------------

export function useTilesQSample(): TilesQSampleSlice | null {
  return useTilesQStore((s) => s.sample);
}

export function useTilesQCrop(): TilesQCropSlice {
  return useTilesQStore((s) => s.crop);
}

export function useTilesQGrid(): GridLayoutQ {
  return useTilesQStore((s) => s.grid);
}

export function useTilesQSeamWidthPx(): number {
  return useTilesQStore((s) => s.seamWidthPx);
}

export function useTilesQPatchPx(): number {
  return useTilesQStore((s) => s.patchPx);
}

export function useTilesQTolerance(): number {
  return useTilesQStore((s) => s.tolerance);
}

export function useTilesQSeed(): number {
  return useTilesQStore((s) => s.seed);
}

export function useTilesQComposeStatus(): TilesQComposeStatus {
  return useTilesQStore((s) => s.composeStatus);
}

export function useTilesQCurrentComposition(): CompositionQEntry | null {
  return useTilesQStore((s) => s.currentComposition);
}

export function useTilesQStep(): TilesQStep {
  return useTilesQStore((s) => s.step);
}

export function useTilesQSetStep(): (step: TilesQStep) => void {
  return useTilesQStore((s) => s.setStep);
}

export function useTilesQCropViewport(): { w: number; h: number } {
  return useTilesQStore((s) => s.cropViewport);
}

export function useTilesQCellBakes(): Record<string, CellBakeQ> {
  return useTilesQStore((s) => s.cellBakes);
}
