// Vorschau-State (Zoom, Pan, View-/Tiling-Mode).
//
// Dritter Zustand-Store neben ``inputStore`` (Pipeline-Eingabe) und ``uiStore`` (Form-UI-Tabs).
// Trennung hält die Re-Render-Grenzen sauber.
//
// Persistenz: bewusst keine. Pan/Zoom sind echtes Pro-Job-State, sollen über App-Restarts hinweg
// nicht überleben.
//
// Import-Regel: ``state → api, state, lib``. Wir importieren ``ZoomMode`` aus
// ``lib/preview_transform`` (Source of Truth: dort lebt die Switch-Logik in ``zoomModeToFactor``).

import { create } from 'zustand';

import type { ZoomMode } from '../lib/preview_transform';

export type ViewMode = 'single' | 'side_by_side' | 'tiling';
export type TilingMinCount = 2 | 3 | 4;

export interface PreviewState {
  zoom_mode: ZoomMode;
  custom_zoom: number;
  pan_x: number;
  pan_y: number;
  view_mode: ViewMode;
  tiling_min_count: TilingMinCount;
}

export interface PreviewActions {
  setZoomMode: (v: ZoomMode) => void;
  setCustomZoom: (v: number) => void;
  setPan: (x: number, y: number) => void;
  setViewMode: (v: ViewMode) => void;
  setTilingMinCount: (v: TilingMinCount) => void;
  reset: () => void;
}

export const PREVIEW_DEFAULTS: PreviewState = {
  zoom_mode: 'fit',
  custom_zoom: 1.0,
  pan_x: 0,
  pan_y: 0,
  view_mode: 'single',
  tiling_min_count: 2,
};

export const usePreviewStore = create<PreviewState & PreviewActions>((set) => ({
  ...PREVIEW_DEFAULTS,
  // Wechsel auf 'fit' setzt Pan zurück (Fit zeigt das ganze Bild — sonst sieht der User
  // Leerraum). Andere Modi lassen Pan unangetastet.
  setZoomMode: (v) =>
    set(v === 'fit' ? { zoom_mode: v, pan_x: 0, pan_y: 0 } : { zoom_mode: v }),
  setCustomZoom: (v) => set({ custom_zoom: v }),
  setPan: (x, y) => set({ pan_x: x, pan_y: y }),
  setViewMode: (v) => set({ view_mode: v }),
  setTilingMinCount: (v) => set({ tiling_min_count: v }),
  reset: () => set(PREVIEW_DEFAULTS),
}));
