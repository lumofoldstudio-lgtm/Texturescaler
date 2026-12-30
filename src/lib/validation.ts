// Form-Validierung pro Feld.
//
// Reine Funktionen, kein Lib-Framework. Jede Funktion gibt entweder
// ``null`` (Wert ist okay) oder ein ``FieldError``-Objekt mit
// stabilem ``code`` und deutscher ``message``.
//
// **** ``/generate`` trägt ``source_cm`` (Tupel ``[w, h]``) — der früher kurz lebende
// ``master_cm``-Skalar ist mit der Direct-Drop-Rückkehr wieder weg. Bounds spiegeln
// ``MIN_SOURCE_CM=1`` / ``MAX_SOURCE_CM=500`` aus :mod:`backend.api.schemas.compose`; pro Achse
// identisch.

export interface FieldError {
  code: string;
  message: string;
}

// ``source_cm`` — Material-Kantenlänge der Source-Kachel in cm.
// Bounds 1:1 aus ``backend.api.schemas.compose``. Bei Backend-Drift
// schlägt die Pytest-Assertion in ``test_api_generate.py`` an.
export const MIN_SOURCE_CM = 1;
export const MAX_SOURCE_CM = 500;

// Schema sagt nur gt=0, UI lässt nur sinnvolle Werte zu.
export const MIN_PATCH_CM = 3.0;
export const MAX_PATCH_CM = 12.0;

// cm-Maße: Schema sagt nur tuple[float, float] (kein Constraint),
// UI lässt > 0 zu und kappt bei 50 m (Stein-/Putz-Wand-Maximum).
export const MAX_CM_PER_AXIS = 5000;

export function validateTargetCm(v: [number, number]): FieldError | null {
  if (!Number.isFinite(v[0]) || !Number.isFinite(v[1])) {
    return { code: 'target_cm_invalid', message: 'Beide Ziel-Maße müssen Zahlen sein.' };
  }
  if (v[0] <= 0 || v[1] <= 0) {
    return { code: 'target_cm_nonpositive', message: 'Beide Ziel-Maße müssen > 0 cm sein.' };
  }
  if (v[0] > MAX_CM_PER_AXIS || v[1] > MAX_CM_PER_AXIS) {
    return {
      code: 'target_cm_too_large',
      message: `Ziel-Maße über ${MAX_CM_PER_AXIS / 100} m sind nicht sinnvoll.`,
    };
  }
  return null;
}

export function validateSourceCm(v: [number, number]): FieldError | null {
  if (!Number.isFinite(v[0]) || !Number.isFinite(v[1])) {
    return {
      code: 'source_cm_invalid',
      message: 'Beide Material-Maße müssen Zahlen sein.',
    };
  }
  if (v[0] < MIN_SOURCE_CM || v[1] < MIN_SOURCE_CM) {
    return {
      code: 'source_cm_too_small',
      message: `Beide Material-Maße müssen ≥ ${MIN_SOURCE_CM} cm sein.`,
    };
  }
  if (v[0] > MAX_SOURCE_CM || v[1] > MAX_SOURCE_CM) {
    return {
      code: 'source_cm_too_large',
      message: `Beide Material-Maße müssen ≤ ${MAX_SOURCE_CM} cm sein.`,
    };
  }
  return null;
}

export function validateSeed(v: number): FieldError | null {
  if (!Number.isFinite(v) || !Number.isInteger(v)) {
    return { code: 'seed_invalid', message: 'Seed muss eine ganze Zahl sein.' };
  }
  if (v < 0) {
    return { code: 'seed_negative', message: 'Seed darf nicht negativ sein.' };
  }
  return null;
}

export function validatePatchCm(v: number): FieldError | null {
  if (!Number.isFinite(v)) {
    return { code: 'patch_cm_invalid', message: 'Patch-Größe muss eine Zahl sein.' };
  }
  if (v < MIN_PATCH_CM || v > MAX_PATCH_CM) {
    return {
      code: 'patch_cm_out_of_range',
      message: `Patch-Größe muss zwischen ${MIN_PATCH_CM} und ${MAX_PATCH_CM} cm liegen.`,
    };
  }
  return null;
}

// Aggregator für den Submit-Knopf.
export interface FormErrors {
  target_cm: FieldError | null;
  source_cm: FieldError | null;
  seed: FieldError | null;
  patch_cm: FieldError | null;
}

export interface ValidatableForm {
  target_cm: [number, number];
  source_cm: [number, number];
  seed: number;
  patch_cm: number;
}

export function validateForm(state: ValidatableForm): FormErrors {
  return {
    target_cm: validateTargetCm(state.target_cm),
    source_cm: validateSourceCm(state.source_cm),
    seed: validateSeed(state.seed),
    patch_cm: validatePatchCm(state.patch_cm),
  };
}

export function isFormValid(errors: FormErrors): boolean {
  return Object.values(errors).every((e) => e === null);
}
