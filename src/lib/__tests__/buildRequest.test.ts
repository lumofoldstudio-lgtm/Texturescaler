// Tests für den Submit-Body-Builder + D4-Lint-Test.
//
// Wichtigster Test: ``d4_augmentation`` (oder irgendeine andere D4-Variante) darf nicht im Output
// landen, selbst wenn der Aufrufer es im State setzt.
//
// **** Der Body schickt die sechs Felder, die :class:`GenerateRequest` definiert (``target_cm``,
// ``source_cm``, ``seed``, ``patch_cm``, ``num_candidates``, ``tolerance``).
// ``master_cm``/``dpi``/``seam_width_pct``/``master_px`` sind raus.

import { describe, expect, it } from 'vitest';

import { buildGenerateRequest, type GenerateRequestInput } from '../buildRequest';

const baseState: GenerateRequestInput = {
  target_cm: [200, 200],
  source_cm: [30, 30],
  seed: 0,
  patch_cm: 6.0,
  variation: 50,
};

describe('buildGenerateRequest', () => {
  it('mappt variation=50 auf (tolerance, num_candidates)', () => {
    const body = buildGenerateRequest({ ...baseState, variation: 50 });
    expect(body.tolerance).toBeCloseTo(0.2, 10);
    expect(body.num_candidates).toBe(105);
  });

  it('mappt variation=0 auf strenge Patch-Auswahl', () => {
    const body = buildGenerateRequest({ ...baseState, variation: 0 });
    expect(body.tolerance).toBe(0);
    expect(body.num_candidates).toBe(10);
  });

  it('mappt variation=100 auf maximale Vielfalt', () => {
    const body = buildGenerateRequest({ ...baseState, variation: 100 });
    expect(body.tolerance).toBeCloseTo(0.4, 10);
    expect(body.num_candidates).toBe(200);
  });

  it('reicht die direkten Schema-Felder durch', () => {
    const body = buildGenerateRequest(baseState);
    expect(body.target_cm).toEqual([200, 200]);
    expect(body.source_cm).toEqual([30, 30]);
    expect(body.seed).toBe(0);
    expect(body.patch_cm).toBe(6.0);
  });

  it('liefert genau die sechs Backend-Felder, nichts mehr', () => {
    const body = buildGenerateRequest(baseState);
    const expected = new Set([
      'target_cm',
      'source_cm',
      'seed',
      'patch_cm',
      'num_candidates',
      'tolerance',
    ]);
    const actual = new Set(Object.keys(body));
    expect(actual).toEqual(expected);
  });
});

describe('buildGenerateRequest — Eingabeprüfung', () => {
  // ``d4_augmentation`` lebt als UI-Flag im inputStore. Daher: per Cast den State mit Extra-Feld
  // zwingen und prüfen, dass der Builder die Felder still wegwirft.

  it('verwirft d4_augmentation aus dem State', () => {
    const stateWithD4 = { ...baseState, d4_augmentation: true } as GenerateRequestInput & {
      d4_augmentation: boolean;
    };
    const body = buildGenerateRequest(stateWithD4);
    expect(body).not.toHaveProperty('d4_augmentation');
    expect(body).not.toHaveProperty('d4');
  });

  it('verwirft jegliches d4-praefigierte Feld', () => {
    const body = buildGenerateRequest(baseState);
    const d4Keys = Object.keys(body).filter((k) => k.toLowerCase().startsWith('d4'));
    expect(d4Keys).toEqual([]);
  });

  it('verwirft variation, aspect_lock_*, source_file, alte Schema-Felder', () => {
    const polluted = {
      ...baseState,
      aspect_lock_target: true,
      source_file: null,
      source_path: 'C:/foo.png',
      dpi: 300,
      master_cm: 30,
      seam_width_pct: 0.08,
      master_px: 512,
    } as GenerateRequestInput & Record<string, unknown>;
    const body = buildGenerateRequest(polluted);
    expect(body).not.toHaveProperty('variation');
    expect(body).not.toHaveProperty('aspect_lock_target');
    expect(body).not.toHaveProperty('source_file');
    expect(body).not.toHaveProperty('source_path');
    expect(body).not.toHaveProperty('dpi');
    expect(body).not.toHaveProperty('master_cm');
    expect(body).not.toHaveProperty('seam_width_pct');
    expect(body).not.toHaveProperty('master_px');
  });
});
