// Builder für den ``POST /api/v1/compose``-Multipart-Body.
//
// Ersetzt die Variante, die den Composer-Roundtrip noch über ``POST /generate`` mit
// ``compose_mode=true`` lief. Die neue Funktion liefert ein ``params``-JSON + den
// Sample-Source-Blob als deklaratives Objekt; der Aufrufer setzt es in ein ``FormData`` ein.
// Begründung: pure-Funktion bleibt ohne ``FormData``-Side-Effect testbar (Vitest pinnt die
// ``params``-Shape).
//
// Import-Regel: ``lib → lib``. ``api/types`` wird in dieser Funktion NICHT als Quell-Typ genutzt —
// das generierte OpenAPI-Schema kennt ``ComposeRequest`` erst nach ``npm run gen:types``, und der
// Compose-Request ist ohnehin kein TS- optional-Hell-Shape: drei Felder, alle Pflicht. Sollte das
// Schema sich erweitern, sind die Erweiterungen im Backend-Pydantic-Modell
// (:mod:`backend.api.schemas.compose`) plus dieser Datei nachzuziehen.

import type { CropSlice, SampleSlice, SeamSlice } from './composerTypes';
import { computeCropRectInPhotoPx, type ViewportSize } from './crop_geometry';

/** Default-``seam_width_pct`` für den Compose-Pfad. Spiegelt
 * :data:`backend.core.seamless_offset.DEFAULT_SEAM_WIDTH_PCT`. Bleibt als
 * Fallback-Wert im Request-Body, falls der Composer-Toolbar-Pixel-Slider
 * mal nicht gesetzt ist (Migration / Tests). Der Backend-Endpoint nutzt
 * pct nur, wenn beide Pixel-Felder ``null`` sind. */
export const DEFAULT_COMPOSE_SEAM_WIDTH_PCT = 0.08;

/** Backend-``ComposeRequest``-Body als JSON-Shape.
 *
 * Bewusst manuell deklariert (nicht aus ``api/types`` generiert), weil
 * der Request als JSON-String im ``params``-Form-Feld geht und nicht
 * direkt vom openapi-fetch-Client geserialisiert wird. */
export interface ComposeParamsBody {
  crop: { x: number; y: number; size: number };
  master_cm: number;
  seed: number;
  seam_width_pct: number;
  /** Optionales Pixel-Paar pro Achse. Wenn beide gesetzt sind, überschreibt das Paar
   * ``seam_width_pct`` im Backend. */
  seam_width_px_x?: number;
  seam_width_px_y?: number;
}

/** Deklarativer Multipart-Body. Aufrufer baut daraus ein ``FormData``:
 *
 *   formData.append('source', request.sourceBlob, request.sourceFilename);
 *   formData.append('params', JSON.stringify(request.params));
 */
export interface ComposeMultipartRequest {
  params: ComposeParamsBody;
  sourceBlob: Blob;
  sourceFilename: string;
}

export interface BuildComposeRequestInput {
  sample: SampleSlice;
  crop: CropSlice;
  viewport: ViewportSize;
  seed?: number;
  seamWidthPct?: number;
  /** Aktueller Naht-Slice aus dem Composer-Store. Wenn gesetzt, werden ``seam_width_px_x``/``_y``
   * in den Body geschrieben — der Composer-Pfad nutzt diesen Weg, das pct-Feld bleibt als Fallback
   * für Tests/Compat. */
  seam?: SeamSlice;
}

/** Baut den ``POST /compose``-Body aus dem aktuellen Composer-Snapshot.
 *
 * Crop-Rect wird über ``computeCropRectInPhotoPx`` aus Pan/Zoom +
 * Viewport-Größe + Sample-Pixel-Maßen abgeleitet (siehe
 * ``crop_geometry.ts``); ``master_cm`` kommt direkt aus dem Slice.
 * ``seed``/``seam_width_pct`` defaulten auf 0 / ``DEFAULT_COMPOSE_SEAM_WIDTH_PCT``.
 *
 * Wenn ``seam`` übergeben wird, landet ``{seam_width_px_x, seam_width_px_y}``
 * im Body. Sonst nur ``seam_width_pct`` (Compat-Pfad für ältere Aufrufer
 * und das Testharness).
 *
 * Wirft :class:`Error` bei degenerierter Geometrie (Crop-Größe 0 in
 * Foto-Pixeln) — das schützt vor einem 400-Roundtrip mit
 * Hash-fragwuerdigem Body. Die Composer-UI muss den „Komponieren"-Button
 * vorher disabled lassen (``computeCropRectInPhotoPx().size > 0``).
 */
export function buildComposeRequest(
  input: BuildComposeRequestInput,
): ComposeMultipartRequest {
  const cropRect = computeCropRectInPhotoPx(input.crop, input.viewport, input.sample);
  if (cropRect.size <= 0) {
    throw new Error(
      'buildComposeRequest: Crop-Größe in Foto-Pixeln ist 0 — ' +
        'Viewport oder Sample noch nicht vermessen.',
    );
  }
  const params: ComposeParamsBody = {
    crop: cropRect,
    master_cm: input.crop.masterCm,
    seed: input.seed ?? 0,
    seam_width_pct: input.seamWidthPct ?? DEFAULT_COMPOSE_SEAM_WIDTH_PCT,
  };
  if (input.seam !== undefined) {
    params.seam_width_px_x = input.seam.pxX;
    params.seam_width_px_y = input.seam.pxY;
  }
  return {
    params,
    sourceBlob: input.sample.file,
    sourceFilename: input.sample.file.name || 'sample.png',
  };
}
