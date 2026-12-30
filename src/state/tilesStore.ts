// Tiles-Store für den Kacheln-Modus (UC-Tiles).
//
// Reuse passiert ausschließlich auf Pure-Funktions-Ebene (``tiles_crop_geometry.ts``,
// ``buildTilesComposeRequest.ts``).
//
// Slice-Begründung:
// - ``sample``  — die geladene Sample-Datei + ihre native Pixel-Größe.
//   Ohne Sample ist der Kacheln-Modus leer (User muss erst eine Datei
//   wählen). Analog Composer.
// - ``crop``    — rechteckiger Pan+Zoom-Crop des Sample-Layers unter dem
//   bildschirmfesten Crop-Rahmen plus ``tileWPx``/``tileHPx``-Pixelmasse.
//   Crop-Rect in Foto-Pixeln wird per :func:`computeTilesCropRectInPhotoPx`
//   aus diesen Werten + Viewport + Sample abgeleitet (``tiles_crop_geometry.ts``).
// - ``grid`` — Liste der Zell-Transformen (M x N im Grid). Default ist 1x1 mit Identität — die UI
//   startet mit einer einzigen Zelle, der User wächst per Edge-Add-Pfeilen.
// - ``seamWidthPx``/``softEdge`` — Naht-Masken-Parameter. Defaults 24 / false.
// - ``composeStatus``     — Lifecycle-Anzeige für den ``POST /tiles-compose``,
//   Discriminated Union analog ``composerStore.ComposeStatus``.
// - ``currentComposition``— die zuletzt persistierte Komposition aus dem
//   Endpoint. ``null`` solange noch kein Roundtrip lief.
// - ``step``             — aktiver 3-Schritt-Wizard-Schritt
//   (``'crop'`` → ``'grid'`` → ``'preview'``). UI-only; ``setComposeDone``
//   schaltet automatisch auf ``'preview'``, ``setSample`` zurück auf
//   ``'crop'``. User-Sprung zwischen Schritten löscht keine Daten.
//
// **Persistenz: keine.** Komposit-Daten leben backend-seitig; im Frontend startet jeder App-Start
// frisch (analog Composer). Mode-Restore hängt an :func:`loadLastPaths` und ist explizit nicht
// Teil.
//
// Import-Regel: ``state → lib`` — die Typen liegen in ``src/lib/tilesTypes.ts``, damit auch pure
// Helfer + UI sie sehen.

import { create } from 'zustand';

import {
  TILES_DEFAULT_SEAM_WIDTH_PX,
  TILES_DEFAULT_TILE_PX,
  type CellBake,
  type CellTransform,
  type CompositionEntry,
  type GridLayout,
  type TilesCropSlice,
  type TilesSampleSlice,
} from '../lib/tilesTypes';

export type {
  CellBake,
  CellTransform,
  CompositionEntry,
  GridLayout,
  TilesCropSlice,
  TilesSampleSlice,
} from '../lib/tilesTypes';

/** Stabiler Map-Key für den ``cellBakes``-Slice aus Zell-Koordinaten. */
export function tilesCellKey(row: number, col: number): string {
  return `${row}/${col}`;
}

/** Lifecycle-Status des ``POST /tiles-compose``-Roundtrips. Identische Form wie
 * :type:`ComposeStatus` im Composer, aber eigenständig deklariert (kein Cross-Modul-Import). */
export type TilesComposeStatus =
  | { kind: 'idle' }
  | { kind: 'running' }
  | { kind: 'done'; composition: CompositionEntry }
  | { kind: 'error'; message: string };

/** Aktiver Schritt im 3-Schritt-Wizard.
 *
 * - ``'crop'``    — Sample auswählen, Crop-Rahmen + Tile-Pixelmasse setzen.
 * - ``'grid'``    — Kachel-Grid komponieren (Rotate/Flip/Edge-Add) +
 *                   Naht-Parameter, dann „Komponieren" drücken.
 * - ``'preview'`` — fertiges Komposit-PNG ansehen (read-only, außer
 *                   Zurück-Sprung). Wird automatisch erreicht, wenn
 *                   ``setComposeDone`` feuert.
 *
 * Die Step-Wahl ist eine reine UI-Angelegenheit; ``crop``, ``grid`` und
 * ``currentComposition`` leben unabhängig davon weiter, sodass der User
 * frei zwischen Schritten hin- und herwechseln kann, ohne Daten zu
 * verlieren. */
export type TilesStep = 'crop' | 'grid' | 'preview';

/** Default-Initialwerte für den Crop-Slice. */
export const TILES_CROP_DEFAULTS: TilesCropSlice = {
  x: 0,
  y: 0,
  zoom: 1.0,
  tileWPx: TILES_DEFAULT_TILE_PX,
  tileHPx: TILES_DEFAULT_TILE_PX,
  frameHShare: null,
  frameOffsetX: 0,
  frameOffsetY: 0,
};

/** Default-Grid: 1x1, Zelle (0,0) ohne Rotation oder Flip. */
export const TILES_GRID_DEFAULT: GridLayout = [
  { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
];

export interface TilesStateShape {
  /** Geladenes Sample-Foto (File + Pixel-Maße + Object-URL). */
  sample: TilesSampleSlice | null;
  /** Rechteckiger Pan/Zoom-Crop + Tile-Pixelmaße. */
  crop: TilesCropSlice;
  /** Grid-Layout: M*N Zellen mit Per-Cell-Transformen. */
  grid: GridLayout;
  /** Naht-Maskenbreite in Pixeln. */
  seamWidthPx: number;
  /** Soft-Edge-Toggle. */
  softEdge: boolean;
  /** Lifecycle des Compose-POST. */
  composeStatus: TilesComposeStatus;
  /** Letzte vom Endpoint persistierte Komposition. */
  currentComposition: CompositionEntry | null;
  /** Aktiver Schritt im 3-Schritt-Wizard (Crop → Kacheln → Vorschau).
   * ``setSample``/``clearSample``/``clearCurrentComposition`` zählen
   * als Edit-Intent → ``'crop'``; ``setComposeDone`` schaltet auto-
   * matisch auf ``'preview'``. */
  step: TilesStep;
  /** Letzte gemessene Pixel-Größe des CropCanvas-Viewports.
   *
   * Persistiert im Store statt im Panel-State, weil der canvasHost-Div
   * **nur in Schritt ``'crop'``** im DOM ist (Schritte ``'grid'`` und
   * ``'preview'`` zeigen eine andere Layout-Variante). Beim Mode-Wechsel
   * unmountet ``TilesPanel`` und ein Re-Mount in Schritt ``'grid'``
   * fuhrt zu ``el === null`` → ResizeObserver kann nichts messen.
   * Ohne diesen Viewport würden ``CropThumbnail`` und ``GridEditor``
   * einen leeren ``cropRect`` rendern (= keine Foto-Hintergründe). */
  cropViewport: { w: number; h: number };
  /** Per-Zellen-Backe-Cache („Ecken füllen"), key ``"row/col"``. Jede gebackene Zelle hält
   * ``cellId`` (geht beim Komponieren als ``filled_cell_id`` mit) + ``previewObjectUrl``
   * (Editor-``<img>``). Wird bei jeder Transform- **und** Crop-Änderung invalidiert, damit
   * Anzeige + Compose nie ein stale Raster verwenden (siehe ``updateCell`` und die Crop-Setter). */
  cellBakes: Record<string, CellBake>;
}

export interface TilesActions {
  /** Schreibt das Sample, revoke't alte ObjectURLs und resettet Crop +
   * Grid + Composition. Begründung analog Composer: neues Foto, neue
   * Initial-Ansicht; das alte Komposit gehört zum alten Sample. */
  setSample: (sample: TilesSampleSlice) => void;
  /** Entfernt das aktuelle Sample und revoke't den ObjectURL. */
  clearSample: () => void;
  /** Atomarer Pan-Setter. */
  setCropPan: (x: number, y: number) => void;
  /** Atomarer Zoom-Setter. */
  setCropZoom: (zoom: number) => void;
  /** Kombinierter Wheel-Zoom-am-Mauszeiger-Setter (analog Composer). */
  setCropZoomAndPan: (zoom: number, x: number, y: number) => void;
  /** Setter für die Eingangskachel-Pixelmasse. Verändert den Aspekt
   * des Crop-Rahmens; UI sollte danach den Pan re-clampen. */
  setTileSize: (tileWPx: number, tileHPx: number) => void;
  /** Override für die visuelle Rahmen-Höhe (Anteil ``viewport.h``).
   * ``null`` = Default-Share-Geometrie zurückholen. */
  setFrameHShare: (share: number | null) => void;
  /** Verschiebt den Frame-Mittelpunkt vom Viewport-Mittelpunkt in CSS-Pixeln.
   * Vom asymmetrischen Edge-Drag gesetzt — die Geometrie klemmt den Offset
   * so, dass der Frame im Viewport bleibt. ``0/0`` = mittig. */
  setFrameOffset: (x: number, y: number) => void;
  /** Crop komplett zurücksetzen (Tile-Size auf Defaults). */
  resetCrop: () => void;
  /** Komplett neues Grid setzen. Wird vom Edge-Add-Pfeil + Per-Cell-
   * Toolbar gerufen — die Mathematik (welche Zelle, welcher Transform)
   * lebt im UI bzw. Pure-Helfer, der Store hält nur das Ergebnis. */
  setGrid: (grid: GridLayout) => void;
  /** Fügt eine einzelne Zelle hinzu. Wenn die Position (row, col) bereits belegt ist, gewinnt die
   * neue Zelle (Replace-Semantik) — der Aufrufer garantiert über den Edge-Add-Pfad, dass das
   * nicht passiert. Speziell für den Edge-Add-Workflow, damit der Aufrufer nicht jedes Mal die
   * ganze Liste rebuilden muss. */
  addCell: (cell: CellTransform) => void;
  /** Aktualisiert die Zelle an (row, col) per Partial-Patch (rot90/flip_x/
   * flip_y). No-op, wenn die Position nicht im Grid existiert. */
  updateCell: (row: number, col: number, patch: Partial<Omit<CellTransform, 'row' | 'col'>>) => void;
  /** Entfernt die Zelle an (row, col). No-op, wenn nicht vorhanden. Der Caller garantiert, dass das
   * Grid danach nicht „spaltet" — der Store prüft das nicht. */
  removeCell: (row: number, col: number) => void;
  /** Setzt das Grid auf 1x1-Default zurück (Identitäts-Zelle). */
  resetGrid: () => void;
  /** Schreibt das Backe-Ergebnis („Ecken füllen") für die Zelle an (row, col). Revoke't einen
   * evtl. vorhandenen älteren Bake derselben Zelle. */
  setCellBake: (row: number, col: number, bake: CellBake) => void;
  /** Entfernt den Bake der Zelle an (row, col) (+ revoke). No-op, wenn keiner vorhanden ist. */
  clearCellBake: (row: number, col: number) => void;
  /** Naht-Masken-Setter. */
  setSeamWidthPx: (v: number) => void;
  setSoftEdge: (v: boolean) => void;
  /** Compose-Lifecycle-Setter. ``setComposeDone`` schreibt zugleich
   * ``currentComposition``, damit Subscriber Status + Komposition in
   * einem einzigen Re-Render bekommen (atomarer Swap, analog Composer). */
  setComposeRunning: () => void;
  setComposeDone: (composition: CompositionEntry) => void;
  setComposeError: (message: string) => void;
  setComposeIdle: () => void;
  /** Räumt den ``previewObjectUrl`` der aktuellen Komposition und setzt
   * ``currentComposition=null`` + Status auf idle. */
  clearCurrentComposition: () => void;
  /** Setzt den aktiven Wizard-Schritt. Der Aufrufer (Stepper-UI) ist
   * dafür verantwortlich, ``'preview'`` nur dann zu erlauben, wenn
   * ``currentComposition`` existiert — der Store erzwingt das nicht. */
  setStep: (step: TilesStep) => void;
  /** Schreibt die zuletzt gemessenen Pixelmasse des CropCanvas-Viewports
   * — siehe ``cropViewport``-Doku im State-Shape. */
  setCropViewport: (w: number, h: number) => void;
  /** Default-Reset (Tests, AppShell-Mount). Revoke't keine URLs — die
   * Tests setzen ihre Fake-Blob-URLs gar nicht erst auf den Browser. */
  reset: () => void;
}

export const TILES_DEFAULTS: TilesStateShape = {
  sample: null,
  crop: { ...TILES_CROP_DEFAULTS },
  grid: TILES_GRID_DEFAULT.map((c) => ({ ...c })),
  seamWidthPx: TILES_DEFAULT_SEAM_WIDTH_PX,
  softEdge: false,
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
function revokeAllBakes(bakes: Record<string, CellBake>): void {
  for (const bake of Object.values(bakes)) {
    revokeIfPresent(bake.previewObjectUrl);
  }
}

/** Liefert ein Patch, das **alle** Bakes droppt (+ revoke) — aber nur, wenn
 * überhaupt welche existieren. Sonst ``undefined``, damit der Spread in den
 * Crop-Settern keine neue ``cellBakes``-Identitaet erzeugt (kein Re-Render-
 * Sturm beim rAF-Pan, falls noch nichts gebacken ist). */
function dropAllBakes(
  s: TilesStateShape,
): { cellBakes: Record<string, CellBake> } | undefined {
  if (Object.keys(s.cellBakes).length === 0) return undefined;
  revokeAllBakes(s.cellBakes);
  return { cellBakes: {} };
}

/** Liefert ein Patch, das den Bake **einer** Zelle droppt (+ revoke) — oder
 * ``undefined``, wenn an (row, col) keiner liegt (kein unnötiges Re-Render). */
function dropBakeAt(
  s: TilesStateShape,
  row: number,
  col: number,
): { cellBakes: Record<string, CellBake> } | undefined {
  const key = tilesCellKey(row, col);
  const bake = s.cellBakes[key];
  if (bake === undefined) return undefined;
  revokeIfPresent(bake.previewObjectUrl);
  const next = { ...s.cellBakes };
  delete next[key];
  return { cellBakes: next };
}

export const useTilesStore = create<TilesStateShape & TilesActions>(
  (set, get) => ({
    ...TILES_DEFAULTS,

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
      revokeAllBakes(before.cellBakes);
      set({
        sample,
        crop: { ...TILES_CROP_DEFAULTS },
        grid: TILES_GRID_DEFAULT.map((c) => ({ ...c })),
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
      revokeAllBakes(before.cellBakes);
      set({
        sample: null,
        crop: { ...TILES_CROP_DEFAULTS },
        grid: TILES_GRID_DEFAULT.map((c) => ({ ...c })),
        currentComposition: null,
        composeStatus: { kind: 'idle' },
        step: 'crop',
        cellBakes: {},
      });
    },

    // Crop-Setter invalidieren **alle** Bakes (das gebackene Raster wird aus
    // dem Crop-Ausschnitt gerendert — änderter Crop ⇒ stale Raster). Der
    // ``dropAllBakes``-Spread liefert nur dann ein ``cellBakes``-Patch, wenn
    // überhaupt Bakes existieren (kein rAF-Pan-Overhead im Normalfall).
    setCropPan: (x, y) => set((s) => ({ crop: { ...s.crop, x, y }, ...dropAllBakes(s) })),

    setCropZoom: (zoom) => set((s) => ({ crop: { ...s.crop, zoom }, ...dropAllBakes(s) })),

    setCropZoomAndPan: (zoom, x, y) =>
      set((s) => ({ crop: { ...s.crop, zoom, x, y }, ...dropAllBakes(s) })),

    setTileSize: (tileWPx, tileHPx) =>
      set((s) => ({ crop: { ...s.crop, tileWPx, tileHPx }, ...dropAllBakes(s) })),

    setFrameHShare: (share) =>
      set((s) => ({ crop: { ...s.crop, frameHShare: share }, ...dropAllBakes(s) })),

    setFrameOffset: (x, y) =>
      set((s) => ({
        crop: { ...s.crop, frameOffsetX: x, frameOffsetY: y },
        ...dropAllBakes(s),
      })),

    resetCrop: () =>
      set((s) => ({ crop: { ...TILES_CROP_DEFAULTS }, ...dropAllBakes(s) })),

    // Komplett-Ersatz des Grids: alle Bakes droppen, da die alte Zell-Zu-
    // Raster-Zuordnung nicht mehr verlässlich gilt.
    setGrid: (grid) => set((s) => ({ grid, ...dropAllBakes(s) })),

    addCell: (cell) =>
      set((s) => {
        const filtered = s.grid.filter(
          (c) => !(c.row === cell.row && c.col === cell.col),
        );
        // Replace-Semantik: ein evtl. vorhandener Bake derselben Position
        // gehört zum alten Transform ⇒ droppen.
        return { grid: [...filtered, cell], ...dropBakeAt(s, cell.row, cell.col) };
      }),

    // Jeder ``updateCell`` ist eine Transform-Änderung (rot90/flip/zoom/ fine_angle) ⇒ der Bake
    // dieser Zelle wird stale.
    updateCell: (row, col, patch) =>
      set((s) => ({
        grid: s.grid.map((c) =>
          c.row === row && c.col === col ? { ...c, ...patch } : c,
        ),
        ...dropBakeAt(s, row, col),
      })),

    removeCell: (row, col) =>
      set((s) => ({
        grid: s.grid.filter((c) => !(c.row === row && c.col === col)),
        ...dropBakeAt(s, row, col),
      })),

    resetGrid: () =>
      set((s) => ({ grid: TILES_GRID_DEFAULT.map((c) => ({ ...c })), ...dropAllBakes(s) })),

    setCellBake: (row, col, bake) =>
      set((s) => {
        const key = tilesCellKey(row, col);
        const prev = s.cellBakes[key];
        if (prev && prev.previewObjectUrl !== bake.previewObjectUrl) {
          revokeIfPresent(prev.previewObjectUrl);
        }
        return { cellBakes: { ...s.cellBakes, [key]: bake } };
      }),

    clearCellBake: (row, col) =>
      set((s) => dropBakeAt(s, row, col) ?? {}),

    setSeamWidthPx: (v) => set({ seamWidthPx: v }),
    setSoftEdge: (v) => set({ softEdge: v }),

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
      // Atomarer Swap: Status + Komposition in einem einzigen ``set(...)``,
      // damit Subscriber kein Render-Tweenstate sehen (done ohne Komposition).
      // ``step`` wird hier mitgeschaltet, sodass der Wizard direkt nach dem
      // Komponieren in den Vorschau-Schritt springt (statt dass der User
      // selbst klicken muss).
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

    reset: () => {
      // Alle ObjectURLs freigeben: Bakes + Sample + Komposition (sonst Leck
      // bei Remount mit lebendem Sample), analog ``clearSample``.
      const before = get();
      revokeAllBakes(before.cellBakes);
      revokeIfPresent(before.sample?.objectUrl);
      revokeIfPresent(before.currentComposition?.previewObjectUrl);
      set({
        ...TILES_DEFAULTS,
        crop: { ...TILES_CROP_DEFAULTS },
        grid: TILES_GRID_DEFAULT.map((c) => ({ ...c })),
        cellBakes: {},
      });
    },
  }),
);

// ---------------------------------------------------------------------------
// Selektor-Hooks (analog ``useComposer*``).
// ---------------------------------------------------------------------------

export function useTilesSample(): TilesSampleSlice | null {
  return useTilesStore((s) => s.sample);
}

export function useTilesCrop(): TilesCropSlice {
  return useTilesStore((s) => s.crop);
}

export function useTilesGrid(): GridLayout {
  return useTilesStore((s) => s.grid);
}

export function useTilesSeamWidthPx(): number {
  return useTilesStore((s) => s.seamWidthPx);
}

export function useTilesSoftEdge(): boolean {
  return useTilesStore((s) => s.softEdge);
}

export function useTilesComposeStatus(): TilesComposeStatus {
  return useTilesStore((s) => s.composeStatus);
}

export function useTilesCurrentComposition(): CompositionEntry | null {
  return useTilesStore((s) => s.currentComposition);
}

export function useTilesStep(): TilesStep {
  return useTilesStore((s) => s.step);
}

export function useTilesSetStep(): (step: TilesStep) => void {
  return useTilesStore((s) => s.setStep);
}

export function useTilesCropViewport(): { w: number; h: number } {
  return useTilesStore((s) => s.cropViewport);
}

export function useTilesCellBakes(): Record<string, CellBake> {
  return useTilesStore((s) => s.cellBakes);
}
