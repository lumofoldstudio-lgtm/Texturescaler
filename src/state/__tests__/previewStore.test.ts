// Tests für den Preview-Store. Pattern aus ``inputStore.test.ts`` / ``uiStore.test.ts``:
// ``beforeEach``-Reset, Defaults prüfen, Setter wirken, ``reset()`` stellt Defaults wieder her.
// Zusatz: ``setZoomMode('fit')`` resettet pan_x/pan_y.

import { beforeEach, describe, expect, it } from 'vitest';

import { PREVIEW_DEFAULTS, usePreviewStore } from '../previewStore';

describe('previewStore', () => {
  beforeEach(() => {
    usePreviewStore.getState().reset();
  });

  it('startet mit den Defaults aus B1', () => {
    const s = usePreviewStore.getState();
    expect(s.zoom_mode).toBe('fit');
    expect(s.custom_zoom).toBe(1.0);
    expect(s.pan_x).toBe(0);
    expect(s.pan_y).toBe(0);
    expect(s.view_mode).toBe('single');
    expect(s.tiling_min_count).toBe(2);
  });

  it('setZoomMode("fit") resettet pan_x/pan_y', () => {
    usePreviewStore.getState().setPan(120, -45);
    usePreviewStore.getState().setZoomMode('fit');
    const s = usePreviewStore.getState();
    expect(s.zoom_mode).toBe('fit');
    expect(s.pan_x).toBe(0);
    expect(s.pan_y).toBe(0);
  });

  it('setZoomMode("100") laesst pan unangetastet', () => {
    usePreviewStore.getState().setPan(120, -45);
    usePreviewStore.getState().setZoomMode('100');
    const s = usePreviewStore.getState();
    expect(s.zoom_mode).toBe('100');
    expect(s.pan_x).toBe(120);
    expect(s.pan_y).toBe(-45);
  });

  it('setZoomMode("custom") + setCustomZoom: Werte landen im Store', () => {
    usePreviewStore.getState().setZoomMode('custom');
    usePreviewStore.getState().setCustomZoom(2.5);
    const s = usePreviewStore.getState();
    expect(s.zoom_mode).toBe('custom');
    expect(s.custom_zoom).toBe(2.5);
  });

  it('setViewMode wirkt, ohne andere Felder anzufassen', () => {
    usePreviewStore.getState().setPan(50, 50);
    usePreviewStore.getState().setViewMode('tiling');
    const s = usePreviewStore.getState();
    expect(s.view_mode).toBe('tiling');
    expect(s.pan_x).toBe(50);
    expect(s.pan_y).toBe(50);
  });

  it('setTilingMinCount wirkt', () => {
    usePreviewStore.getState().setTilingMinCount(4);
    expect(usePreviewStore.getState().tiling_min_count).toBe(4);
  });

  it('reset stellt alle Defaults wieder her', () => {
    usePreviewStore.getState().setZoomMode('100');
    usePreviewStore.getState().setCustomZoom(3);
    usePreviewStore.getState().setPan(10, 20);
    usePreviewStore.getState().setViewMode('side_by_side');
    usePreviewStore.getState().setTilingMinCount(3);
    usePreviewStore.getState().reset();
    expect(usePreviewStore.getState()).toMatchObject(PREVIEW_DEFAULTS);
  });
});
