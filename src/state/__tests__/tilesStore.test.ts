// Tests für den Kacheln-Store.
//
// Deckt die Setter-Semantik aus :mod:`tilesStore.ts`: Sample/Crop/Grid-
// Slices, Compose-Lifecycle, Defaults und Reset. ObjectURL-Cleanup wird
// über einen ``URL.revokeObjectURL``-Spy verifiziert (jsdom hat die
// API als no-op, deshalb stuben wir's manuell — analog Composer-Tests,
// die das gleiche Pattern nicht haben, weil dort die Defensive im Try-
// Catch verschluckt wird).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  TILES_CROP_DEFAULTS,
  TILES_GRID_DEFAULT,
  useTilesStore,
} from '../tilesStore';
import type { CompositionEntry, TilesSampleSlice } from '../tilesStore';

function makeFakeSample(
  overrides: Partial<TilesSampleSlice> = {},
): TilesSampleSlice {
  return {
    file:
      overrides.file ??
      new File([new Uint8Array([0])], 'demo.png', { type: 'image/png' }),
    width: overrides.width ?? 2000,
    height: overrides.height ?? 1500,
    objectUrl: overrides.objectUrl ?? 'blob:fake-sample',
  };
}

function makeFakeComposition(
  overrides: Partial<CompositionEntry> = {},
): CompositionEntry {
  return {
    masterId: 'abc',
    url: '/api/v1/master/abc',
    metaUrl: '/api/v1/master/abc/meta',
    tileWPx: 512,
    tileHPx: 512,
    compositeWPx: 1024,
    compositeHPx: 1024,
    cropRect: { x: 0, y: 0, w: 700, h: 700 },
    grid: [
      { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
      { row: 0, col: 1, rot90: 0, flip_x: true, flip_y: false },
      { row: 1, col: 0, rot90: 0, flip_x: false, flip_y: true },
      { row: 1, col: 1, rot90: 0, flip_x: true, flip_y: true },
    ],
    seamWidthPx: 24,
    softEdge: false,
    sourceFilename: 'demo.png',
    seed: 0,
    createdAt: '2026-05-18T00:00:00Z',
    previewObjectUrl: 'blob:fake-composition',
    ...overrides,
  };
}

describe('tilesStore', () => {
  beforeEach(() => {
    useTilesStore.getState().reset();
  });

  describe('Defaults', () => {
    it('startet leer: sample=null, crop=Defaults, grid=1x1, idle, step=crop', () => {
      const s = useTilesStore.getState();
      expect(s.sample).toBeNull();
      expect(s.crop).toEqual(TILES_CROP_DEFAULTS);
      expect(s.grid).toEqual(TILES_GRID_DEFAULT);
      expect(s.seamWidthPx).toBe(24);
      expect(s.softEdge).toBe(false);
      expect(s.composeStatus).toEqual({ kind: 'idle' });
      expect(s.currentComposition).toBeNull();
      expect(s.step).toBe('crop');
    });
  });

  describe('Sample/Crop/Grid', () => {
    it('setSample legt das Sample und resettet Crop + Grid + Composition', () => {
      const fake = makeFakeSample();
      // State vorab verändern, damit der Reset sichtbar ist
      useTilesStore.getState().setCropZoomAndPan(3, 50, 60);
      useTilesStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: false,
      });
      useTilesStore.getState().setSample(fake);
      const s = useTilesStore.getState();
      expect(s.sample).toEqual(fake);
      expect(s.crop).toEqual(TILES_CROP_DEFAULTS);
      expect(s.grid).toEqual(TILES_GRID_DEFAULT);
      expect(s.currentComposition).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
    });

    it('setCropPan setzt nur x/y', () => {
      useTilesStore.getState().setCropZoom(2.5);
      useTilesStore.getState().setTileSize(256, 128);
      useTilesStore.getState().setCropPan(123, -45);
      const s = useTilesStore.getState();
      expect(s.crop).toEqual({
        x: 123,
        y: -45,
        zoom: 2.5,
        tileWPx: 256,
        tileHPx: 128,
        frameHShare: null,
        frameOffsetX: 0,
        frameOffsetY: 0,
      });
    });

    it('setFrameOffset setzt nur frameOffsetX/Y', () => {
      useTilesStore.getState().setCropPan(50, 60);
      useTilesStore.getState().setFrameOffset(40, -20);
      const s = useTilesStore.getState();
      expect(s.crop.frameOffsetX).toBe(40);
      expect(s.crop.frameOffsetY).toBe(-20);
      expect(s.crop.x).toBe(50);
      expect(s.crop.y).toBe(60);
    });

    it('setCropZoomAndPan ist atomar (drei Felder)', () => {
      useTilesStore.getState().setCropZoomAndPan(3, 10, 20);
      const s = useTilesStore.getState();
      expect(s.crop.zoom).toBe(3);
      expect(s.crop.x).toBe(10);
      expect(s.crop.y).toBe(20);
    });

    it('setTileSize aendert nur tileWPx/tileHPx', () => {
      useTilesStore.getState().setCropPan(50, 50);
      useTilesStore.getState().setTileSize(800, 400);
      const s = useTilesStore.getState();
      expect(s.crop.tileWPx).toBe(800);
      expect(s.crop.tileHPx).toBe(400);
      expect(s.crop.x).toBe(50);
      expect(s.crop.y).toBe(50);
    });

    it('resetCrop stellt CROP_DEFAULTS wieder her, laesst Grid intakt', () => {
      useTilesStore.getState().setCropZoomAndPan(5, 99, 99);
      useTilesStore.getState().setTileSize(800, 400);
      useTilesStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 0,
        flip_x: true,
        flip_y: false,
      });
      useTilesStore.getState().resetCrop();
      const s = useTilesStore.getState();
      expect(s.crop).toEqual(TILES_CROP_DEFAULTS);
      // Grid bleibt
      expect(s.grid.length).toBe(2);
    });
  });

  describe('Grid', () => {
    it('addCell fuegt eine neue Zelle hinzu', () => {
      useTilesStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: false,
      });
      const s = useTilesStore.getState();
      expect(s.grid.length).toBe(2);
      expect(s.grid).toContainEqual({
        row: 0,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: false,
      });
    });

    it('addCell mit existierender Position ersetzt die Zelle (Replace-Semantik)', () => {
      useTilesStore.getState().addCell({
        row: 0,
        col: 0,
        rot90: 2,
        flip_x: true,
        flip_y: true,
      });
      const s = useTilesStore.getState();
      expect(s.grid.length).toBe(1);
      expect(s.grid[0]).toEqual({
        row: 0,
        col: 0,
        rot90: 2,
        flip_x: true,
        flip_y: true,
      });
    });

    it('updateCell patcht ein Subset der Felder', () => {
      useTilesStore.getState().updateCell(0, 0, { rot90: 3, flip_x: true });
      const s = useTilesStore.getState();
      expect(s.grid[0]).toEqual({
        row: 0,
        col: 0,
        rot90: 3,
        flip_x: true,
        flip_y: false,
      });
    });

    it('updateCell auf nicht-existierende Position ist No-op', () => {
      useTilesStore.getState().updateCell(5, 5, { rot90: 1 });
      expect(useTilesStore.getState().grid).toEqual(TILES_GRID_DEFAULT);
    });

    it('removeCell entfernt die Zelle an (row, col)', () => {
      useTilesStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 0,
        flip_x: true,
        flip_y: false,
      });
      useTilesStore.getState().removeCell(0, 0);
      const s = useTilesStore.getState();
      expect(s.grid.length).toBe(1);
      expect(s.grid[0]?.col).toBe(1);
    });

    it('resetGrid setzt auf 1x1-Default zurueck', () => {
      useTilesStore.getState().addCell({
        row: 1,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: true,
      });
      useTilesStore.getState().resetGrid();
      expect(useTilesStore.getState().grid).toEqual(TILES_GRID_DEFAULT);
    });

    it('setGrid ueberschreibt das Grid komplett', () => {
      const next = [
        { row: 0, col: 0, rot90: 0 as const, flip_x: false, flip_y: false },
        { row: 0, col: 1, rot90: 0 as const, flip_x: true, flip_y: false },
      ];
      useTilesStore.getState().setGrid(next);
      expect(useTilesStore.getState().grid).toEqual(next);
    });
  });

  describe('Naht-Maske', () => {
    it('setSeamWidthPx und setSoftEdge wirken direkt', () => {
      useTilesStore.getState().setSeamWidthPx(40);
      useTilesStore.getState().setSoftEdge(true);
      const s = useTilesStore.getState();
      expect(s.seamWidthPx).toBe(40);
      expect(s.softEdge).toBe(true);
    });
  });

  describe('Compose-Lifecycle', () => {
    it('setComposeRunning/Error/Idle wechseln den Status', () => {
      useTilesStore.getState().setComposeRunning();
      expect(useTilesStore.getState().composeStatus).toEqual({
        kind: 'running',
      });
      useTilesStore.getState().setComposeError('boom');
      expect(useTilesStore.getState().composeStatus).toEqual({
        kind: 'error',
        message: 'boom',
      });
      useTilesStore.getState().setComposeIdle();
      expect(useTilesStore.getState().composeStatus).toEqual({ kind: 'idle' });
    });

    it('setComposeDone schreibt composeStatus UND currentComposition atomar', () => {
      const comp = makeFakeComposition();
      useTilesStore.getState().setComposeDone(comp);
      const s = useTilesStore.getState();
      expect(s.currentComposition).toEqual(comp);
      expect(s.composeStatus).toEqual({ kind: 'done', composition: comp });
    });

    it('clearCurrentComposition leert nur die Komposition + setzt idle', () => {
      useTilesStore.getState().setSample(makeFakeSample());
      useTilesStore.getState().setComposeDone(makeFakeComposition());
      useTilesStore.getState().clearCurrentComposition();
      const s = useTilesStore.getState();
      expect(s.currentComposition).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
      expect(s.sample).not.toBeNull();
    });
  });

  describe('ObjectURL-Cleanup', () => {
    const revokeSpy = vi.fn();
    let originalRevoke: typeof URL.revokeObjectURL;

    beforeEach(() => {
      originalRevoke = URL.revokeObjectURL;
      URL.revokeObjectURL = revokeSpy;
      revokeSpy.mockClear();
    });

    afterEach(() => {
      URL.revokeObjectURL = originalRevoke;
    });

    it('setSample revoked den alten Sample-URL', () => {
      useTilesStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:b' }));
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
    });

    it('setSample revoked auch die ObjectURL einer alten Komposition', () => {
      useTilesStore.getState().setSample(makeFakeSample());
      useTilesStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      useTilesStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:b' }));
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });

    it('clearSample revoked Sample-URL und Komposition-URL', () => {
      useTilesStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      useTilesStore.getState().clearSample();
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });

    it('clearCurrentComposition revoked nur die Komposition-URL', () => {
      useTilesStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      revokeSpy.mockClear();
      useTilesStore.getState().clearCurrentComposition();
      expect(revokeSpy).toHaveBeenCalledTimes(1);
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });

    it('reset revoked Sample-URL und Komposition-URL (kein Leck bei Remount)', () => {
      useTilesStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      revokeSpy.mockClear();
      useTilesStore.getState().reset();
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });
  });

  describe('cropViewport', () => {
    it('Default-Wert ist 0/0', () => {
      const s = useTilesStore.getState();
      expect(s.cropViewport).toEqual({ w: 0, h: 0 });
    });

    it('setCropViewport schreibt die Pixelmasse', () => {
      useTilesStore.getState().setCropViewport(800, 600);
      expect(useTilesStore.getState().cropViewport).toEqual({ w: 800, h: 600 });
    });

    it('cropViewport ueberlebt einen step-Wechsel + Sample-Reset', () => {
      // Reproduziert den Bug-Pfad: User misst Viewport in Schritt crop,
      // wechselt step → Mode → step zurück. Der Viewport muss erhalten
      // bleiben, damit CropThumbnail + GridEditor weiter Foto rendern.
      useTilesStore.getState().setCropViewport(800, 600);
      useTilesStore.getState().setStep('grid');
      // setSample setzt step zurück, soll Viewport aber NICHT verlieren.
      useTilesStore.getState().setSample({
        file: new File([new Uint8Array([0])], 'demo.png', { type: 'image/png' }),
        width: 2000,
        height: 1500,
        objectUrl: 'blob:fake',
      });
      expect(useTilesStore.getState().cropViewport).toEqual({ w: 800, h: 600 });
    });
  });

  describe('Wizard-Schritt (step)', () => {
    it('setStep schreibt den Schritt direkt', () => {
      useTilesStore.getState().setStep('grid');
      expect(useTilesStore.getState().step).toBe('grid');
      useTilesStore.getState().setStep('preview');
      expect(useTilesStore.getState().step).toBe('preview');
    });

    it('setSample resettet step auf crop', () => {
      useTilesStore.getState().setStep('grid');
      useTilesStore.getState().setSample(makeFakeSample());
      expect(useTilesStore.getState().step).toBe('crop');
    });

    it('clearSample resettet step auf crop', () => {
      useTilesStore.getState().setStep('preview');
      useTilesStore.getState().clearSample();
      expect(useTilesStore.getState().step).toBe('crop');
    });

    it('setComposeDone springt auf step=preview', () => {
      useTilesStore.getState().setStep('grid');
      useTilesStore.getState().setComposeDone(makeFakeComposition());
      expect(useTilesStore.getState().step).toBe('preview');
    });

    it('clearCurrentComposition setzt step zurueck auf crop', () => {
      useTilesStore.getState().setSample(makeFakeSample());
      useTilesStore.getState().setComposeDone(makeFakeComposition());
      expect(useTilesStore.getState().step).toBe('preview');
      useTilesStore.getState().clearCurrentComposition();
      expect(useTilesStore.getState().step).toBe('crop');
    });
  });

  describe('cellBakes', () => {
    const revokeSpy = vi.fn();
    let originalRevoke: typeof URL.revokeObjectURL;

    beforeEach(() => {
      originalRevoke = URL.revokeObjectURL;
      URL.revokeObjectURL = revokeSpy;
      revokeSpy.mockClear();
    });

    afterEach(() => {
      URL.revokeObjectURL = originalRevoke;
    });

    const bake = (cellId: string, url: string) => ({
      cellId,
      previewObjectUrl: url,
    });

    it('Default ist ein leeres Map', () => {
      expect(useTilesStore.getState().cellBakes).toEqual({});
    });

    it('setCellBake legt den Bake unter "row/col" ab', () => {
      useTilesStore.getState().setCellBake(1, 2, bake('id1', 'blob:b1'));
      expect(useTilesStore.getState().cellBakes['1/2']).toEqual(
        bake('id1', 'blob:b1'),
      );
    });

    it('setCellBake auf dieselbe Zelle revoked die alte URL', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id1', 'blob:old'));
      useTilesStore.getState().setCellBake(0, 0, bake('id2', 'blob:new'));
      expect(revokeSpy).toHaveBeenCalledWith('blob:old');
      expect(useTilesStore.getState().cellBakes['0/0']?.cellId).toBe('id2');
    });

    it('clearCellBake entfernt den Bake + revoke', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id1', 'blob:b1'));
      useTilesStore.getState().clearCellBake(0, 0);
      expect(useTilesStore.getState().cellBakes['0/0']).toBeUndefined();
      expect(revokeSpy).toHaveBeenCalledWith('blob:b1');
    });

    it('updateCell invalidiert (revoked) den Bake genau dieser Zelle', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id1', 'blob:b1'));
      useTilesStore.getState().updateCell(0, 0, { rot90: 1 });
      expect(useTilesStore.getState().cellBakes['0/0']).toBeUndefined();
      expect(revokeSpy).toHaveBeenCalledWith('blob:b1');
    });

    it('updateCell laesst Bakes anderer Zellen unberuehrt', () => {
      useTilesStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 0,
        flip_x: false,
        flip_y: false,
      });
      useTilesStore.getState().setCellBake(0, 0, bake('id0', 'blob:b0'));
      useTilesStore.getState().setCellBake(0, 1, bake('id1', 'blob:b1'));
      useTilesStore.getState().updateCell(0, 0, { zoom: 2 });
      expect(useTilesStore.getState().cellBakes['0/0']).toBeUndefined();
      expect(useTilesStore.getState().cellBakes['0/1']?.cellId).toBe('id1');
    });

    it('removeCell invalidiert den Bake der entfernten Zelle', () => {
      useTilesStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 0,
        flip_x: false,
        flip_y: false,
      });
      useTilesStore.getState().setCellBake(0, 1, bake('id1', 'blob:b1'));
      useTilesStore.getState().removeCell(0, 1);
      expect(useTilesStore.getState().cellBakes['0/1']).toBeUndefined();
      expect(revokeSpy).toHaveBeenCalledWith('blob:b1');
    });

    it('Crop-Aenderung (setCropPan) invalidiert ALLE Bakes', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id0', 'blob:b0'));
      useTilesStore.getState().setCropPan(10, 20);
      expect(useTilesStore.getState().cellBakes).toEqual({});
      expect(revokeSpy).toHaveBeenCalledWith('blob:b0');
    });

    it('setTileSize invalidiert ALLE Bakes', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id0', 'blob:b0'));
      useTilesStore.getState().setTileSize(256, 256);
      expect(useTilesStore.getState().cellBakes).toEqual({});
      expect(revokeSpy).toHaveBeenCalledWith('blob:b0');
    });

    it('setSeamWidthPx und setSoftEdge invalidieren NICHT (Naht ≠ Zell-Raster)', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id0', 'blob:b0'));
      useTilesStore.getState().setSeamWidthPx(40);
      useTilesStore.getState().setSoftEdge(true);
      expect(useTilesStore.getState().cellBakes['0/0']?.cellId).toBe('id0');
      expect(revokeSpy).not.toHaveBeenCalled();
    });

    it('setGrid und resetGrid droppen alle Bakes', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id0', 'blob:b0'));
      useTilesStore.getState().resetGrid();
      expect(useTilesStore.getState().cellBakes).toEqual({});
      expect(revokeSpy).toHaveBeenCalledWith('blob:b0');
    });

    it('setSample/clearSample/reset revoken alle Bake-URLs', () => {
      useTilesStore.getState().setCellBake(0, 0, bake('id0', 'blob:b0'));
      useTilesStore.getState().setSample(makeFakeSample());
      expect(useTilesStore.getState().cellBakes).toEqual({});
      expect(revokeSpy).toHaveBeenCalledWith('blob:b0');
    });
  });

  describe('reset', () => {
    it('stellt alle Defaults wieder her', () => {
      useTilesStore.getState().setSample(makeFakeSample());
      useTilesStore.getState().setCropZoomAndPan(5, 99, 99);
      useTilesStore.getState().addCell({
        row: 1,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: false,
      });
      useTilesStore.getState().setSeamWidthPx(40);
      useTilesStore.getState().setSoftEdge(true);
      useTilesStore.getState().setComposeRunning();

      useTilesStore.getState().reset();
      const s = useTilesStore.getState();
      expect(s.sample).toBeNull();
      expect(s.crop).toEqual(TILES_CROP_DEFAULTS);
      expect(s.grid).toEqual(TILES_GRID_DEFAULT);
      expect(s.seamWidthPx).toBe(24);
      expect(s.softEdge).toBe(false);
      expect(s.composeStatus).toEqual({ kind: 'idle' });
      expect(s.currentComposition).toBeNull();
      expect(s.step).toBe('crop');
    });
  });
});
