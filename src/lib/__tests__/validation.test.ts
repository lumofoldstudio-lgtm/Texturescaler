// Tests für Form-Validierung.
//
// Pro Feld einen Happy-Path und mindestens einen Error-Path; dazu
// ein Aggregat-Test für ``validateForm`` + ``isFormValid``.

import { describe, expect, it } from 'vitest';

import {
  isFormValid,
  MAX_PATCH_CM,
  MAX_SOURCE_CM,
  MIN_PATCH_CM,
  MIN_SOURCE_CM,
  validateForm,
  validatePatchCm,
  validateSeed,
  validateSourceCm,
  validateTargetCm,
} from '../validation';

describe('validateTargetCm', () => {
  it('akzeptiert positive Werte', () => {
    expect(validateTargetCm([200, 200])).toBeNull();
  });

  it('lehnt 0 ab', () => {
    expect(validateTargetCm([0, 100])?.code).toBe('target_cm_nonpositive');
  });

  it('lehnt Werte über 5000 cm ab', () => {
    expect(validateTargetCm([5001, 100])?.code).toBe('target_cm_too_large');
  });

  it('lehnt NaN ab', () => {
    expect(validateTargetCm([Number.NaN, 100])?.code).toBe('target_cm_invalid');
  });
});

describe('validateSourceCm', () => {
  it('akzeptiert Default 30×30', () => {
    expect(validateSourceCm([30, 30])).toBeNull();
  });

  it('akzeptiert Rechteck-Werte', () => {
    expect(validateSourceCm([60, 40])).toBeNull();
  });

  it('akzeptiert den UI-Min-Wert', () => {
    expect(validateSourceCm([MIN_SOURCE_CM, MIN_SOURCE_CM])).toBeNull();
  });

  it('akzeptiert den UI-Max-Wert', () => {
    expect(validateSourceCm([MAX_SOURCE_CM, MAX_SOURCE_CM])).toBeNull();
  });

  it(`lehnt < ${MIN_SOURCE_CM} ab`, () => {
    expect(validateSourceCm([MIN_SOURCE_CM - 0.1, 30])?.code).toBe('source_cm_too_small');
  });

  it(`lehnt > ${MAX_SOURCE_CM} ab`, () => {
    expect(validateSourceCm([30, MAX_SOURCE_CM + 1])?.code).toBe('source_cm_too_large');
  });

  it('lehnt NaN ab', () => {
    expect(validateSourceCm([Number.NaN, 30])?.code).toBe('source_cm_invalid');
  });
});

describe('validateSeed', () => {
  it('akzeptiert 0', () => {
    expect(validateSeed(0)).toBeNull();
  });

  it('akzeptiert große Integer-Seeds', () => {
    expect(validateSeed(2_147_483_647)).toBeNull();
  });

  it('lehnt negative Werte ab', () => {
    expect(validateSeed(-1)?.code).toBe('seed_negative');
  });

  it('lehnt Float-Werte ab', () => {
    expect(validateSeed(3.14)?.code).toBe('seed_invalid');
  });
});

describe('validatePatchCm', () => {
  it('akzeptiert 6.0', () => {
    expect(validatePatchCm(6.0)).toBeNull();
  });

  it('akzeptiert Min- und Max-Wert', () => {
    expect(validatePatchCm(MIN_PATCH_CM)).toBeNull();
    expect(validatePatchCm(MAX_PATCH_CM)).toBeNull();
  });

  it('lehnt Werte unterhalb von MIN_PATCH_CM ab', () => {
    expect(validatePatchCm(MIN_PATCH_CM - 0.1)?.code).toBe('patch_cm_out_of_range');
  });

  it('lehnt Werte oberhalb von MAX_PATCH_CM ab', () => {
    expect(validatePatchCm(MAX_PATCH_CM + 0.1)?.code).toBe('patch_cm_out_of_range');
  });
});

describe('validateForm + isFormValid', () => {
  const validState = {
    target_cm: [200, 200] as [number, number],
    source_cm: [30, 30] as [number, number],
    seed: 0,
    patch_cm: 6.0,
  };

  it('liefert für einen sauberen State alle Errors = null', () => {
    const errors = validateForm(validState);
    expect(isFormValid(errors)).toBe(true);
  });

  it('isFormValid wird false sobald ein Feld einen Fehler hat', () => {
    const errors = validateForm({ ...validState, source_cm: [0, 30] });
    expect(isFormValid(errors)).toBe(false);
    expect(errors.source_cm).not.toBeNull();
    expect(errors.target_cm).toBeNull();
  });
});
