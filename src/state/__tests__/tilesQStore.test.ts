// Tests für den Tiles-Q-Store.
//
// Deckt die Setter-Semantik aus :mod:`tilesQStore.ts`: Sample/Crop/Grid-
// Slices, Quilting-Parameter (patchPx/tolerance/seed), Compose-Lifecycle,
// Defaults und Reset. ObjectURL-Cleanup wird über einen
// ``URL.revokeObjectURL``-Spy verifiziert (jsdom hat die API als no-op).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import {
  TILES_Q_CROP_DEFAULTS,
  TILES_Q_GRID_DEFAULT,
  useTilesQStore,
} from '../tilesQStore';
import type {
  CompositionQEntry,
  TilesQSampleSlice,
} from '../tilesQStore';

function makeFakeSample(
  overrides: Partial<TilesQSampleSlice> = {},
): TilesQSampleSlice {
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
  overrides: Partial<CompositionQEntry> = {},
): CompositionQEntry {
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
    patchPx: 128,
    tolerance: 0.1,
    sourceFilename: 'demo.png',
    seed: 0,
    createdAt: '2026-05-19T00:00:00Z',
    previewObjectUrl: 'blob:fake-composition',
    ...overrides,
  };
}

describe('tilesQStore', () => {
  beforeEach(() => {
    useTilesQStore.getState().reset();
  });

  describe('Defaults', () => {
    it('startet leer: sample=null, crop=Defaults, grid=1x1, idle, step=crop', () => {
      const s = useTilesQStore.getState();
      expect(s.sample).toBeNull();
      expect(s.crop).toEqual(TILES_Q_CROP_DEFAULTS);
      expect(s.grid).toEqual(TILES_Q_GRID_DEFAULT);
      expect(s.seamWidthPx).toBe(24);
      expect(s.patchPx).toBe(128);
      expect(s.tolerance).toBeCloseTo(0.1, 6);
      expect(s.seed).toBe(0);
      expect(s.composeStatus).toEqual({ kind: 'idle' });
      expect(s.currentComposition).toBeNull();
      expect(s.step).toBe('crop');
      expect(s.cropViewport).toEqual({ w: 0, h: 0 });
    });
  });

  describe('Sample/Crop/Grid', () => {
    it('setSample legt das Sample und resettet Crop + Grid + Composition', () => {
      const fake = makeFakeSample();
      useTilesQStore.getState().setCropZoomAndPan(3, 50, 60);
      useTilesQStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: false,
      });
      useTilesQStore.getState().setSample(fake);
      const s = useTilesQStore.getState();
      expect(s.sample).toEqual(fake);
      expect(s.crop).toEqual(TILES_Q_CROP_DEFAULTS);
      expect(s.grid).toEqual(TILES_Q_GRID_DEFAULT);
      expect(s.currentComposition).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
    });

    it('setSample laesst patchPx/tolerance/seed unberuehrt', () => {
      // Quilting-Parameter sind dem Sample agnostisch — der User soll
      // ein zweites Sample mit denselben Parametern probieren können.
      useTilesQStore.getState().setPatchPx(64);
      useTilesQStore.getState().setTolerance(0.5);
      useTilesQStore.getState().setSeed(42);
      useTilesQStore.getState().setSample(makeFakeSample());
      const s = useTilesQStore.getState();
      expect(s.patchPx).toBe(64);
      expect(s.tolerance).toBeCloseTo(0.5);
      expect(s.seed).toBe(42);
    });

    it('setCropPan setzt nur x/y', () => {
      useTilesQStore.getState().setCropZoom(2.5);
      useTilesQStore.getState().setTileSize(256, 128);
      useTilesQStore.getState().setCropPan(123, -45);
      const s = useTilesQStore.getState();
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
      useTilesQStore.getState().setCropPan(50, 60);
      useTilesQStore.getState().setFrameOffset(40, -20);
      const s = useTilesQStore.getState();
      expect(s.crop.frameOffsetX).toBe(40);
      expect(s.crop.frameOffsetY).toBe(-20);
      expect(s.crop.x).toBe(50);
      expect(s.crop.y).toBe(60);
    });
  });

  describe('Grid', () => {
    it('addCell mit existierender Position ersetzt die Zelle (Replace-Semantik)', () => {
      useTilesQStore.getState().addCell({
        row: 0,
        col: 0,
        rot90: 2,
        flip_x: true,
        flip_y: true,
      });
      const s = useTilesQStore.getState();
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
      useTilesQStore.getState().updateCell(0, 0, { rot90: 3, flip_x: true });
      const s = useTilesQStore.getState();
      expect(s.grid[0]).toEqual({
        row: 0,
        col: 0,
        rot90: 3,
        flip_x: true,
        flip_y: false,
      });
    });

    it('removeCell entfernt die Zelle', () => {
      useTilesQStore.getState().addCell({
        row: 0,
        col: 1,
        rot90: 0,
        flip_x: true,
        flip_y: false,
      });
      useTilesQStore.getState().removeCell(0, 0);
      const s = useTilesQStore.getState();
      expect(s.grid.length).toBe(1);
      expect(s.grid[0]?.col).toBe(1);
    });

    it('resetGrid setzt auf 1x1-Default zurueck', () => {
      useTilesQStore.getState().addCell({
        row: 1,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: true,
      });
      useTilesQStore.getState().resetGrid();
      expect(useTilesQStore.getState().grid).toEqual(TILES_Q_GRID_DEFAULT);
    });
  });

  describe('Quilting-Parameter', () => {
    it('setPatchPx/setTolerance/setSeed wirken direkt', () => {
      useTilesQStore.getState().setPatchPx(256);
      useTilesQStore.getState().setTolerance(0.3);
      useTilesQStore.getState().setSeed(9999);
      const s = useTilesQStore.getState();
      expect(s.patchPx).toBe(256);
      expect(s.tolerance).toBeCloseTo(0.3);
      expect(s.seed).toBe(9999);
    });

    it('setSeamWidthPx setzt nur seamWidthPx', () => {
      useTilesQStore.getState().setSeamWidthPx(40);
      expect(useTilesQStore.getState().seamWidthPx).toBe(40);
    });
  });

  describe('Compose-Lifecycle', () => {
    it('setComposeRunning/Error/Idle wechseln den Status', () => {
      useTilesQStore.getState().setComposeRunning();
      expect(useTilesQStore.getState().composeStatus).toEqual({
        kind: 'running',
      });
      useTilesQStore.getState().setComposeError('boom');
      expect(useTilesQStore.getState().composeStatus).toEqual({
        kind: 'error',
        message: 'boom',
      });
      useTilesQStore.getState().setComposeIdle();
      expect(useTilesQStore.getState().composeStatus).toEqual({
        kind: 'idle',
      });
    });

    it('setComposeDone schreibt composeStatus UND currentComposition atomar', () => {
      const comp = makeFakeComposition();
      useTilesQStore.getState().setComposeDone(comp);
      const s = useTilesQStore.getState();
      expect(s.currentComposition).toEqual(comp);
      expect(s.composeStatus).toEqual({ kind: 'done', composition: comp });
    });

    it('clearCurrentComposition leert nur die Komposition + setzt idle', () => {
      useTilesQStore.getState().setSample(makeFakeSample());
      useTilesQStore.getState().setComposeDone(makeFakeComposition());
      useTilesQStore.getState().clearCurrentComposition();
      const s = useTilesQStore.getState();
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
      useTilesQStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesQStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:b' }));
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
    });

    it('setSample revoked auch die ObjectURL einer alten Komposition', () => {
      useTilesQStore.getState().setSample(makeFakeSample());
      useTilesQStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      useTilesQStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:b' }));
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });

    it('clearSample revoked Sample-URL und Komposition-URL', () => {
      useTilesQStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesQStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      useTilesQStore.getState().clearSample();
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });

    it('reset revoked Sample-URL und Komposition-URL (kein Leck bei Remount)', () => {
      useTilesQStore.getState().setSample(makeFakeSample({ objectUrl: 'blob:a' }));
      useTilesQStore
        .getState()
        .setComposeDone(makeFakeComposition({ previewObjectUrl: 'blob:c1' }));
      useTilesQStore.getState().reset();
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
      expect(revokeSpy).toHaveBeenCalledWith('blob:c1');
    });
  });

  describe('cropViewport', () => {
    it('Default-Wert ist 0/0', () => {
      const s = useTilesQStore.getState();
      expect(s.cropViewport).toEqual({ w: 0, h: 0 });
    });

    it('setCropViewport schreibt die Pixelmasse', () => {
      useTilesQStore.getState().setCropViewport(800, 600);
      expect(useTilesQStore.getState().cropViewport).toEqual({ w: 800, h: 600 });
    });

    it('cropViewport ueberlebt einen step-Wechsel + Sample-Reset', () => {
      // Bug-Pfad: User misst Viewport in Schritt crop, wechselt step, lädt
      // neues Sample (→ step zurück). Der Viewport muss erhalten bleiben,
      // damit CropThumbnailQ + GridEditorQ weiter Foto rendern.
      useTilesQStore.getState().setCropViewport(800, 600);
      useTilesQStore.getState().setStep('grid');
      useTilesQStore.getState().setSample(makeFakeSample());
      expect(useTilesQStore.getState().cropViewport).toEqual({ w: 800, h: 600 });
    });
  });

  describe('Wizard-Schritt (step)', () => {
    it('setStep schreibt den Schritt direkt', () => {
      useTilesQStore.getState().setStep('grid');
      expect(useTilesQStore.getState().step).toBe('grid');
      useTilesQStore.getState().setStep('preview');
      expect(useTilesQStore.getState().step).toBe('preview');
    });

    it('setSample resettet step auf crop', () => {
      useTilesQStore.getState().setStep('grid');
      useTilesQStore.getState().setSample(makeFakeSample());
      expect(useTilesQStore.getState().step).toBe('crop');
    });

    it('clearSample resettet step auf crop', () => {
      useTilesQStore.getState().setStep('preview');
      useTilesQStore.getState().clearSample();
      expect(useTilesQStore.getState().step).toBe('crop');
    });

    it('setComposeDone springt auf step=preview (Auto-Advance, auch Reroll)', () => {
      useTilesQStore.getState().setStep('grid');
      useTilesQStore.getState().setComposeDone(makeFakeComposition());
      expect(useTilesQStore.getState().step).toBe('preview');
    });

    it('clearCurrentComposition setzt step zurueck auf crop', () => {
      useTilesQStore.getState().setSample(makeFakeSample());
      useTilesQStore.getState().setComposeDone(makeFakeComposition());
      expect(useTilesQStore.getState().step).toBe('preview');
      useTilesQStore.getState().clearCurrentComposition();
      expect(useTilesQStore.getState().step).toBe('crop');
    });
  });

  describe('reset', () => {
    it('stellt alle Defaults wieder her (inkl. Quilting-Parameter)', () => {
      useTilesQStore.getState().setSample(makeFakeSample());
      useTilesQStore.getState().setCropZoomAndPan(5, 99, 99);
      useTilesQStore.getState().addCell({
        row: 1,
        col: 1,
        rot90: 1,
        flip_x: true,
        flip_y: false,
      });
      useTilesQStore.getState().setSeamWidthPx(40);
      useTilesQStore.getState().setPatchPx(256);
      useTilesQStore.getState().setTolerance(0.5);
      useTilesQStore.getState().setSeed(42);
      useTilesQStore.getState().setComposeRunning();

      useTilesQStore.getState().reset();
      const s = useTilesQStore.getState();
      expect(s.sample).toBeNull();
      expect(s.crop).toEqual(TILES_Q_CROP_DEFAULTS);
      expect(s.grid).toEqual(TILES_Q_GRID_DEFAULT);
      expect(s.seamWidthPx).toBe(24);
      expect(s.patchPx).toBe(128);
      expect(s.tolerance).toBeCloseTo(0.1);
      expect(s.seed).toBe(0);
      expect(s.composeStatus).toEqual({ kind: 'idle' });
      expect(s.currentComposition).toBeNull();
      expect(s.step).toBe('crop');
    });
  });

  describe('cellBakes', () => {
    const BAKE = { cellId: 'a'.repeat(32), previewObjectUrl: 'blob:bake-1' };

    it('Default ist leer', () => {
      expect(useTilesQStore.getState().cellBakes).toEqual({});
    });

    it('setCellBake legt unter "row/col" ab', () => {
      useTilesQStore.getState().setCellBake(1, 2, BAKE);
      expect(useTilesQStore.getState().cellBakes['1/2']).toEqual(BAKE);
    });

    it('updateCell invalidiert den Bake genau dieser Zelle (+ revoke)', () => {
      const revokeSpy = vi.fn();
      const original = URL.revokeObjectURL;
      URL.revokeObjectURL = revokeSpy;
      try {
        useTilesQStore.getState().setCellBake(0, 0, BAKE);
        useTilesQStore.getState().updateCell(0, 0, { fine_angle_deg: 5 });
        expect(useTilesQStore.getState().cellBakes['0/0']).toBeUndefined();
        expect(revokeSpy).toHaveBeenCalledWith('blob:bake-1');
      } finally {
        URL.revokeObjectURL = original;
      }
    });

    it('Crop-Setter invalidieren ALLE Bakes', () => {
      useTilesQStore.getState().setCellBake(0, 0, BAKE);
      useTilesQStore.getState().setCellBake(0, 1, {
        cellId: 'b'.repeat(32),
        previewObjectUrl: 'blob:bake-2',
      });
      useTilesQStore.getState().setCropPan(10, 10);
      expect(useTilesQStore.getState().cellBakes).toEqual({});
    });

    it('setGrid (Shape-Wechsel) droppt alle Bakes', () => {
      useTilesQStore.getState().setCellBake(0, 0, BAKE);
      useTilesQStore.getState().setGrid([
        { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
        { row: 0, col: 1, rot90: 0, flip_x: true, flip_y: false },
      ]);
      expect(useTilesQStore.getState().cellBakes).toEqual({});
    });

    it('clearCellBake entfernt nur die eine Zelle', () => {
      useTilesQStore.getState().setCellBake(0, 0, BAKE);
      useTilesQStore.getState().setCellBake(1, 1, {
        cellId: 'c'.repeat(32),
        previewObjectUrl: 'blob:bake-3',
      });
      useTilesQStore.getState().clearCellBake(0, 0);
      const { cellBakes } = useTilesQStore.getState();
      expect(cellBakes['0/0']).toBeUndefined();
      expect(cellBakes['1/1']).toBeDefined();
    });
  });
});
