// UI-State, der **nicht** in den Pipeline-Call fließt.
//
// Trennung von ``inputStore``: UI-Tweaks wie Tab-Wechsel oder Panel-Kollaps sollen keine
// Pipeline-Selektoren re-rendern lassen.
//
// Felder:
// - ``active_tab``: aktiver TopBar-Modus. Ist nur ``'generate'`` aktiv;
//   ``upscale``/``search``/``batch`` werden freigeschaltet. Wert wird persistiert
//   (last_paths.json).
// - ``parameter_panel_collapsed``: Future-proof Slot; default ``false``, kein UI-Toggle dafür.
// - ``mode``: ``'generate' | 'compose' | 'tiles' | 'tilesQ'`` — TopBar-Modus-Switch zwischen
//   Generieren, Composer, dem Kacheln-Modus (LaMa-Naht) und dem Nahtlos-Q-Modus (Quilting-Naht).
//   Der jeweils andere Modus bleibt im Hintergrund "frozen" (alle vier Stores leben modul-global
//   und werden vom Mode-Switch nicht angefasst).
//
// **Schnitt:** ``source_cm_input_mode`` ist raus. Das SourceCm-Tab-System gehörte zum
// Generate-Form, das mit dem Pipeline-Split entfallen war.

import { create } from 'zustand';

import type { ActiveTab } from '../lib/persistence';

// ``'library'`` ist die erste Säule (Bibliothek), abgesetzt per 1-px-Trennstrich von den vier
//   Verarbeitungs-Säulen. Der Default (``UI_DEFAULTS.mode``) ist jetzt bewusst ``'library'``: die
//   App startet direkt in der Bibliothek als Einstiegs-Hub.
export type AppMode = 'library' | 'generate' | 'compose' | 'tiles' | 'tilesQ';

export interface UiState {
  active_tab: ActiveTab;
  parameter_panel_collapsed: boolean;
  mode: AppMode;
}

export interface UiActions {
  setActiveTab: (v: ActiveTab) => void;
  setParameterPanelCollapsed: (v: boolean) => void;
  setMode: (v: AppMode) => void;
  setMany: (partial: Partial<UiState>) => void;
  reset: () => void;
}

export const UI_DEFAULTS: UiState = {
  active_tab: 'generate',
  parameter_panel_collapsed: false,
  mode: 'library',
};

export const useUiStore = create<UiState & UiActions>((set) => ({
  ...UI_DEFAULTS,
  setActiveTab: (v) => set({ active_tab: v }),
  setParameterPanelCollapsed: (v) => set({ parameter_panel_collapsed: v }),
  setMode: (v) => set({ mode: v }),
  setMany: (partial) => set(partial),
  reset: () => set(UI_DEFAULTS),
}));
