// Pipeline-Eingabe-State (Zustand-Store).
//
// Hält alle Felder, die in den ``POST /api/v1/generate``-Body fliessen,
// plus ein paar UI-Begleitfelder (``aspect_lock_target``,
// ``d4_augmentation``). Die Werte werden durch das Parameter-Panel
// gelesen + geschrieben; der Submit-Knopf reicht den State per
// ``buildGenerateRequest`` (``src/lib/buildRequest.ts``) an das Backend
// weiter.
//
// **Direct-Drop-Rückkehr:** Generieren akzeptiert rohe Source-Dateien direkt — der
// Composer-Adopt-Pfad ist entfernt. ``master_cm`` ist nach ``source_cm`` umbenannt und bleibt ein
// Tupel ``[width_cm, height_cm]``: Source-Fotos sind typischerweise nicht quadratisch
// (60×40-cm-Fliese, Brett-Scan). Bounds bleiben ``MIN_SOURCE_CM=1`` / ``MAX_SOURCE_CM=500``, 1:1
// aus :mod:`backend.api.schemas.compose`.
//
// Bewusst kein ``zustand/persist`` — Form-State lebt für die Session. Persistiert wird nur
// ``last_mode`` und ``d4_augmentation`` über die separate ``src/lib/persistence.ts`` und das
// Tauri-FS-Plugin.

import { create } from 'zustand';

/**
 * Form-State. ``source_file`` ist das HTML5-``File``-Objekt aus der
 * DropZone; ``source_path`` ist nur der Filename-Stem für den
 * Pattern-Chip.
 */
export interface InputState {
  source_path: string | null;
  source_file: File | null;
  target_cm: [number, number];
  source_cm: [number, number];
  seed: number;
  patch_cm: number;
  // Slider 0..100; buildRequest mappt auf tolerance + num_candidates. UI-Konzept, Backend bleibt
  // zwei getrennte Felder.
  variation: number;
  aspect_lock_target: boolean;
  // UI-only-Flag. ``buildRequest`` darf das nicht in den ``/generate``-Body schreiben — Lint-Test
  // sichert das ab.
  d4_augmentation: boolean;
}

export interface InputActions {
  setSourcePath: (v: string | null) => void;
  setSourceFile: (v: File | null) => void;
  /** Textur laden/wechseln: setzt Datei + Pfad und leert beide cm-Maß-Paare (``NaN`` == leeres
   *  Feld), damit der User die realen Maße selbst eingibt statt einen Default zu übernehmen. */
  loadSourceFile: (file: File) => void;
  setTargetCm: (v: [number, number]) => void;
  setSourceCm: (v: [number, number]) => void;
  setSeed: (v: number) => void;
  setPatchCm: (v: number) => void;
  setVariation: (v: number) => void;
  setAspectLockTarget: (v: boolean) => void;
  setD4Augmentation: (v: boolean) => void;
  setMany: (partial: Partial<InputState>) => void;
  reset: () => void;
}

export const INPUT_DEFAULTS: InputState = {
  source_path: null,
  source_file: null,
  // Maße starten leer (``NaN`` == leeres Feld); der User gibt die realen Quell- und Zielmaße
  // selbst ein (kein Default zum blinden Übernehmen). ``loadSourceFile`` leert sie beim Wechsel
  // erneut. NaN sperrt „Generieren" über die Validierung bis zur Eingabe.
  target_cm: [NaN, NaN],
  source_cm: [NaN, NaN],
  seed: 0,
  patch_cm: 6.0,
  variation: 50,
  aspect_lock_target: false,
  d4_augmentation: false,
};

export const useInputStore = create<InputState & InputActions>((set) => ({
  ...INPUT_DEFAULTS,
  setSourcePath: (v) => set({ source_path: v }),
  setSourceFile: (v) => set({ source_file: v }),
  loadSourceFile: (file) =>
    set({
      source_file: file,
      source_path: file.name,
      source_cm: [NaN, NaN],
      target_cm: [NaN, NaN],
    }),
  setTargetCm: (v) => set({ target_cm: v }),
  setSourceCm: (v) => set({ source_cm: v }),
  setSeed: (v) => set({ seed: v }),
  setPatchCm: (v) => set({ patch_cm: v }),
  setVariation: (v) => set({ variation: v }),
  setAspectLockTarget: (v) => set({ aspect_lock_target: v }),
  setD4Augmentation: (v) => set({ d4_augmentation: v }),
  setMany: (partial) => set(partial),
  reset: () => set(INPUT_DEFAULTS),
}));
