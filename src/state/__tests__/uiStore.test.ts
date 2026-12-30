// Smoke-Tests für den UI-Store.

import { beforeEach, describe, expect, it } from 'vitest';

import { UI_DEFAULTS, useUiStore } from '../uiStore';

describe('uiStore', () => {
  beforeEach(() => {
    useUiStore.getState().reset();
  });

  it('hat die Defaults beim Initialisieren', () => {
    const s = useUiStore.getState();
    expect(s.active_tab).toBe('generate');
    expect(s.parameter_panel_collapsed).toBe(false);
    // Start-Modus ist jetzt die Bibliothek.
    expect(s.mode).toBe('library');
  });

  it('schreibt active_tab via Setter', () => {
    useUiStore.getState().setActiveTab('upscale');
    expect(useUiStore.getState().active_tab).toBe('upscale');
  });

  it('schreibt mode via Setter', () => {
    useUiStore.getState().setMode('compose');
    expect(useUiStore.getState().mode).toBe('compose');
  });

  it('akzeptiert den Kacheln-Modus', () => {
    useUiStore.getState().setMode('tiles');
    expect(useUiStore.getState().mode).toBe('tiles');
  });

  it('setMany ueberschreibt mehrere Felder, laesst andere intakt', () => {
    useUiStore.getState().setMany({
      active_tab: 'search',
      parameter_panel_collapsed: true,
    });
    const s = useUiStore.getState();
    expect(s.active_tab).toBe('search');
    expect(s.parameter_panel_collapsed).toBe(true);
    expect(s.mode).toBe(UI_DEFAULTS.mode);
  });

  it('reset stellt alle Defaults wieder her', () => {
    useUiStore.getState().setActiveTab('batch');
    useUiStore.getState().setMode('compose');
    useUiStore.getState().reset();
    const s = useUiStore.getState();
    expect(s.active_tab).toBe(UI_DEFAULTS.active_tab);
    expect(s.mode).toBe(UI_DEFAULTS.mode);
    // Reset() landet wieder im Bibliothek-Start-Modus.
    expect(s.mode).toBe('library');
  });
});
