// Submit-Body-Builder.
//
// Liest aus dem ``inputStore`` und baut den JSON-Body, der als ``params``-Form-Field (Multipart)
// an ``POST /generate`` gesendet wird. Das Backend parst das per
// ``GenerateRequest.model_validate_json`` (``backend/api/schemas/generate.py``).
//
// **** ``/generate`` ist die reine Source → Quilt → Output-Pipeline. Der Body schickt sechs
// Felder, die :class:`GenerateRequest` definiert (``target_cm``, ``source_cm``, ``seed``,
// ``patch_cm``, ``num_candidates``, ``tolerance``). ``master_cm`` ist mit der
// Direct-Drop-Rückkehr nach ``source_cm`` umbenannt; ``dpi``/ ``seam_width_pct``/``master_px``
// bleiben weiterhin nicht im Vertrag.
//
// **Diese Funktion ist die einzige Stelle, die UI-State auf den
// API-Vertrag mappt.** Drei Konsequenzen:
//
// 1. ``variation`` (UI-Slider) wird hier in ``tolerance`` + ``num_candidates`` aufgelöst und das
//    ``variation``-Feld selbst nicht gesendet.
// 2. ``d4_augmentation`` (UI-only-Flag) darf **nicht** im Output landen. Der Vitest-Lint-Test
//    sichert das ab.
// 3. ``source_path``, ``source_file``, ``aspect_lock_*`` sind reine
//    UI-Begleitfelder und gehören ebenfalls nicht in den Body.
//
// Das Backend-Schema lebt in
// ``backend/api/schemas/generate.py`` — bei Drift sollte die TS-
// Definition hier und der Pytest-Constraint-Lock in
// ``test_api_generate.py`` gemeinsam reissen.

import { variationToParams } from './quality_mapping';

/** Form-State-Slice, den der Submit-Knopf braucht. Bewusst kein
 * direkter Import aus ``../state/inputStore`` — ``lib`` darf nach
 * den eslint-boundaries-Regeln nur sich selbst importieren. */
export interface GenerateRequestInput {
  target_cm: [number, number];
  source_cm: [number, number];
  seed: number;
  patch_cm: number;
  variation: number;
}

/** Shape des JSON-Bodys, das das Backend in ``GenerateRequest`` parst. Tupel werden als JSON-Arrays
 * serialisiert, FastAPI/Pydantic akzeptieren das. ``source_cm`` ersetzt ``master_cm`` —
 * Direct-Drop-Pfad ist zurück. */
export interface GenerateRequestBody {
  target_cm: [number, number];
  source_cm: [number, number];
  seed: number;
  patch_cm: number;
  num_candidates: number;
  tolerance: number;
}

export function buildGenerateRequest(state: GenerateRequestInput): GenerateRequestBody {
  const { tolerance, num_candidates } = variationToParams(state.variation);
  return {
    target_cm: state.target_cm,
    source_cm: state.source_cm,
    seed: state.seed,
    patch_cm: state.patch_cm,
    num_candidates,
    tolerance,
  };
}
