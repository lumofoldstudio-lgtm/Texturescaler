// Smoke-Tests für den Input-Store. Bewusst klein: Defaults stimmen, Setter wirken, Reset stellt
// Defaults wieder her. Validierungs-Logik wird in ``src/lib/validation.ts`` getestet, nicht hier —
// der Store hält nur Werte.

import { beforeEach, describe, expect, it } from 'vitest';

import { INPUT_DEFAULTS, useInputStore } from '../inputStore';

describe('inputStore', () => {
  beforeEach(() => {
    // Tests teilen sich denselben Store-Singleton — vor jedem Test
    // sauber zurücksetzen, sonst leakt State zwischen Tests.
    useInputStore.getState().reset();
  });

  it('hat die GenerateRequest-Defaults beim Initialisieren', () => {
    const state = useInputStore.getState();
    // Maße starten leer (NaN), nicht mit 30/200; der User gibt sie selbst ein. NaN sperrt
    // „Generieren" bis zur Eingabe.
    expect(state.source_cm.every(Number.isNaN)).toBe(true);
    expect(state.target_cm.every(Number.isNaN)).toBe(true);
    expect(state.seed).toBe(0);
    expect(state.patch_cm).toBe(6.0);
    expect(state.variation).toBe(50);
    expect(state.aspect_lock_target).toBe(false);
    expect(state.d4_augmentation).toBe(false);
    expect(state.source_file).toBeNull();
    expect(state.source_path).toBeNull();
  });

  it('schreibt einzelne Felder via Setter', () => {
    const { setSourceCm, setSeed, setD4Augmentation } = useInputStore.getState();
    setSourceCm([60, 40]);
    setSeed(12345);
    setD4Augmentation(true);
    const updated = useInputStore.getState();
    expect(updated.source_cm).toEqual([60, 40]);
    expect(updated.seed).toBe(12345);
    expect(updated.d4_augmentation).toBe(true);
  });

  it('schreibt mehrere Felder via setMany', () => {
    useInputStore.getState().setMany({
      target_cm: [400, 300],
      patch_cm: 8.5,
      variation: 75,
    });
    const s = useInputStore.getState();
    expect(s.target_cm).toEqual([400, 300]);
    expect(s.patch_cm).toBe(8.5);
    expect(s.variation).toBe(75);
    // Nicht angetastete Felder bleiben Default.
    expect(s.source_cm).toEqual(INPUT_DEFAULTS.source_cm);
  });

  it('reset stellt alle Defaults wieder her', () => {
    useInputStore.getState().setMany({ source_cm: [99, 99], seed: 42, d4_augmentation: true });
    useInputStore.getState().reset();
    const s = useInputStore.getState();
    expect(s.source_cm).toEqual(INPUT_DEFAULTS.source_cm);
    expect(s.seed).toBe(INPUT_DEFAULTS.seed);
    expect(s.d4_augmentation).toBe(INPUT_DEFAULTS.d4_augmentation);
  });

  it('loadSourceFile setzt Datei + Pfad und leert beide cm-Maße', () => {
    // Vorher andere Werte setzen, um zu sehen, dass sie geleert werden.
    useInputStore.getState().setMany({ source_cm: [60, 40], target_cm: [300, 200] });
    const file = new File([new Uint8Array([1])], 'granit.png', {
      type: 'image/png',
    });
    useInputStore.getState().loadSourceFile(file);

    const s = useInputStore.getState();
    expect(s.source_file).toBe(file);
    expect(s.source_path).toBe('granit.png');
    // Leere Felder == NaN (rendern als '' im Input, Validierung sperrt).
    expect(s.source_cm.every(Number.isNaN)).toBe(true);
    expect(s.target_cm.every(Number.isNaN)).toBe(true);
  });

  it('Direct-Drop-Pfad: setMany schreibt Source-File + source_cm in einem Schritt', () => {
    const file = new File([new Uint8Array([0])], 'marmor.png', {
      type: 'image/png',
    });
    useInputStore.getState().setMany({
      source_file: file,
      source_path: 'marmor.png',
      source_cm: [60, 40],
    });
    const s = useInputStore.getState();
    expect(s.source_file).toBe(file);
    expect(s.source_path).toBe('marmor.png');
    expect(s.source_cm).toEqual([60, 40]);
  });
});
