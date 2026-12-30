// Composer-Store-Tests, auf Single-Tile-Composer reduziert.
//
// Die Tile-Grid-Tests (addTile, placeTile, mirrorOutward, Undo/ Redo, blendedResult,
// computeBounds) sind mit dem Tile-Grid-Composer rausgeflogen. Was bleibt sind die Slices:
// ``sample``, ``crop``, ``currentMaster``, ``composeStatus``.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { useComposerStore } from '../composerStore';

describe('composerStore', () => {
  beforeEach(() => {
    useComposerStore.getState().reset();
  });

  describe('Defaults', () => {
    it('startet leer (sample=null, crop=CROP_DEFAULTS, currentMaster=null, idle)', () => {
      const s = useComposerStore.getState();
      expect(s.sample).toBeNull();
      expect(s.crop).toEqual({
        x: 0,
        y: 0,
        zoom: 1,
        masterCm: 60,
        frameSizePx: null,
        frameOffsetX: 0,
        frameOffsetY: 0,
      });
      expect(s.currentMaster).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
    });
  });

  describe('sample/crop/currentMaster Slices', () => {
    function makeFakeSample(
      overrides: Partial<{
        file: File;
        width: number;
        height: number;
        objectUrl: string;
      }> = {},
    ) {
      return {
        file: new File([new Uint8Array([0])], overrides.file?.name ?? 'demo.png', {
          type: 'image/png',
        }),
        width: overrides.width ?? 2000,
        height: overrides.height ?? 1500,
        objectUrl: overrides.objectUrl ?? 'blob:fake-sample',
      };
    }

    it('setSample legt das Sample und resettet Crop + currentMaster', () => {
      const fake = makeFakeSample();
      useComposerStore.getState().setSample(fake);
      const s = useComposerStore.getState();
      expect(s.sample).toEqual(fake);
      expect(s.crop).toEqual({
        x: 0,
        y: 0,
        zoom: 1,
        masterCm: 60,
        frameSizePx: null,
        frameOffsetX: 0,
        frameOffsetY: 0,
      });
      expect(s.currentMaster).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
    });

    it('setCropPan setzt nur x/y, laesst zoom und masterCm', () => {
      useComposerStore.getState().setMasterCm(80);
      useComposerStore.getState().setCropZoom(2.5);
      useComposerStore.getState().setCropPan(123, -45);
      const s = useComposerStore.getState();
      expect(s.crop).toMatchObject({
        x: 123,
        y: -45,
        zoom: 2.5,
        masterCm: 80,
      });
    });

    it('setCropZoom setzt nur den Zoom, laesst Pan und masterCm', () => {
      useComposerStore.getState().setCropPan(50, 50);
      useComposerStore.getState().setMasterCm(60);
      useComposerStore.getState().setCropZoom(0.5);
      const s = useComposerStore.getState();
      expect(s.crop).toMatchObject({
        x: 50,
        y: 50,
        zoom: 0.5,
        masterCm: 60,
      });
    });

    it('setFrameSizePx + setFrameOffset wirken atomar auf den Crop-Slice', () => {
      useComposerStore.getState().setCropPan(20, 30);
      useComposerStore.getState().setFrameSizePx(420);
      useComposerStore.getState().setFrameOffset(15, -8);
      const s = useComposerStore.getState();
      expect(s.crop.frameSizePx).toBe(420);
      expect(s.crop.frameOffsetX).toBe(15);
      expect(s.crop.frameOffsetY).toBe(-8);
      expect(s.crop.x).toBe(20);
      expect(s.crop.y).toBe(30);
    });

    it('setCropZoomAndPan ist atomar (ein set, drei Felder)', () => {
      useComposerStore.getState().setCropZoomAndPan(3, 10, 20);
      const s = useComposerStore.getState();
      expect(s.crop.zoom).toBe(3);
      expect(s.crop.x).toBe(10);
      expect(s.crop.y).toBe(20);
    });

    it('setMasterCm Aenderung wirkt direkt', () => {
      useComposerStore.getState().setMasterCm(120);
      expect(useComposerStore.getState().crop.masterCm).toBe(120);
    });

    it('resetCrop stellt CROP_DEFAULTS wieder her', () => {
      useComposerStore.getState().setCropZoomAndPan(5, 99, 99);
      useComposerStore.getState().setMasterCm(99);
      useComposerStore.getState().setFrameSizePx(500);
      useComposerStore.getState().setFrameOffset(42, 42);
      useComposerStore.getState().resetCrop();
      expect(useComposerStore.getState().crop).toEqual({
        x: 0,
        y: 0,
        zoom: 1,
        masterCm: 60,
        frameSizePx: null,
        frameOffsetX: 0,
        frameOffsetY: 0,
      });
    });

    it('setComposeRunning, setComposeError, setComposeIdle wechseln den Status', () => {
      useComposerStore.getState().setComposeRunning();
      expect(useComposerStore.getState().composeStatus).toEqual({ kind: 'running' });
      useComposerStore.getState().setComposeError('boom');
      expect(useComposerStore.getState().composeStatus).toEqual({
        kind: 'error',
        message: 'boom',
      });
      useComposerStore.getState().setComposeIdle();
      expect(useComposerStore.getState().composeStatus).toEqual({ kind: 'idle' });
    });

    it('setComposeDone schreibt composeStatus UND currentMaster atomar', () => {
      const master = {
        masterId: 'abc',
        url: '/api/v1/master/abc',
        metaUrl: '/api/v1/master/abc/meta',
        masterCm: 40,
        masterSizePx: 1024,
        cropRect: { x: 0, y: 0, size: 700 },
        sourceFilename: 'demo.png',
        seed: 0,
        seamWidthPct: 0.08,
        seamWidthPxX: 41,
        seamWidthPxY: 41,
        createdAt: '2026-05-18T00:00:00Z',
        previewObjectUrl: 'blob:fake-master',
      };
      useComposerStore.getState().setComposeDone(master);
      const s = useComposerStore.getState();
      expect(s.currentMaster).toEqual(master);
      expect(s.composeStatus).toEqual({ kind: 'done', master });
    });

    it('clearSample loescht Sample + currentMaster + composeStatus', () => {
      useComposerStore.getState().setSample(makeFakeSample());
      useComposerStore.getState().setComposeRunning();
      useComposerStore.getState().clearSample();
      const s = useComposerStore.getState();
      expect(s.sample).toBeNull();
      expect(s.currentMaster).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
    });

    it('clearCurrentMaster loescht nur den Master + setzt composeStatus auf idle', () => {
      useComposerStore.getState().setSample(makeFakeSample());
      const master = {
        masterId: 'abc',
        url: '/api/v1/master/abc',
        metaUrl: '/api/v1/master/abc/meta',
        masterCm: 40,
        masterSizePx: 1024,
        cropRect: { x: 0, y: 0, size: 700 },
        sourceFilename: 'demo.png',
        seed: 0,
        seamWidthPct: 0.08,
        seamWidthPxX: 41,
        seamWidthPxY: 41,
        createdAt: '2026-05-18T00:00:00Z',
        previewObjectUrl: 'blob:fake-master',
      };
      useComposerStore.getState().setComposeDone(master);
      useComposerStore.getState().clearCurrentMaster();
      const s = useComposerStore.getState();
      expect(s.currentMaster).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
      // Sample bleibt unangetastet — das war das ganze Versprechen.
      expect(s.sample).not.toBeNull();
    });

    it('seam-Defaults sind (41, 41)', () => {
      const s = useComposerStore.getState();
      expect(s.seam).toEqual({ pxX: 41, pxY: 41 });
    });

    it('setSeamWidthPxX und PxY setzen die Achsen unabhaengig', () => {
      useComposerStore.getState().setSeamWidthPxX(60);
      useComposerStore.getState().setSeamWidthPxY(90);
      expect(useComposerStore.getState().seam).toEqual({ pxX: 60, pxY: 90 });
    });

    it('reset stellt Defaults wieder her', () => {
      useComposerStore.getState().setSample(makeFakeSample());
      useComposerStore.getState().setCropZoomAndPan(3, 10, 20);
      useComposerStore.getState().setMasterCm(60);
      useComposerStore.getState().reset();
      const s = useComposerStore.getState();
      expect(s.sample).toBeNull();
      expect(s.crop).toEqual({
        x: 0,
        y: 0,
        zoom: 1,
        masterCm: 60,
        frameSizePx: null,
        frameOffsetX: 0,
        frameOffsetY: 0,
      });
      expect(s.currentMaster).toBeNull();
      expect(s.composeStatus).toEqual({ kind: 'idle' });
    });
  });

  // Regression: ``reset`` muss die ObjectURLs freigeben (sonst Leck bei
  // Remount mit lebendem Sample), analog ``clearSample``. jsdom hat
  // ``URL.revokeObjectURL`` als no-op — wir spionieren es.
  describe('ObjectURL-Cleanup (reset)', () => {
    const revokeSpy = vi.fn();
    let originalRevoke: typeof URL.revokeObjectURL;

    function makeMaster(previewObjectUrl: string) {
      return {
        masterId: 'abc',
        url: '/api/v1/master/abc',
        metaUrl: '/api/v1/master/abc/meta',
        masterCm: 40,
        masterSizePx: 1024,
        cropRect: { x: 0, y: 0, size: 700 },
        sourceFilename: 'demo.png',
        seed: 0,
        seamWidthPct: 0.08,
        seamWidthPxX: 41,
        seamWidthPxY: 41,
        createdAt: '2026-05-18T00:00:00Z',
        previewObjectUrl,
      };
    }

    beforeEach(() => {
      originalRevoke = URL.revokeObjectURL;
      URL.revokeObjectURL = revokeSpy;
      revokeSpy.mockClear();
    });

    afterEach(() => {
      URL.revokeObjectURL = originalRevoke;
    });

    it('reset revoked Sample-URL und Master-URL', () => {
      useComposerStore.getState().setSample({
        file: new File([new Uint8Array([0])], 'demo.png', { type: 'image/png' }),
        width: 2000,
        height: 1500,
        objectUrl: 'blob:a',
      });
      useComposerStore.getState().setComposeDone(makeMaster('blob:m1'));
      revokeSpy.mockClear();
      useComposerStore.getState().reset();
      expect(revokeSpy).toHaveBeenCalledWith('blob:a');
      expect(revokeSpy).toHaveBeenCalledWith('blob:m1');
    });
  });
});
