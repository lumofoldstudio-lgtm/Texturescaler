// Prep-HTTP-Helfer: ``POST /api/v1/prep`` (Render-Roundtrip) und
// ``POST /api/v1/prep-save`` (voll-aufloesendes Schreiben an einen
// Client-Pfad).
//
// **Historie:** Dieses Modul hielt ursprünglich die „Weiterverarbeiten"-
// (Send-To-)Pipeline, die einen Library-Eintrag in einen der vier
// Verarbeitungs-Modi schob. Diese Funktion wurde entfernt; die beiden
// HTTP-Helfer bleiben hier, weil die Prep-Vorschau und das Speichern im
// ``DetailPane`` sie direkt nutzen (Dateiname aus Konsistenz unverändert).
//
// Layer: das Modul liegt in :mod:`src/state/`, weil die zulässige
// Import-Richtung ``state → api, state, lib`` ist (eslint.config.js) und
// es ``serverFetch`` aus ``api/client`` braucht.

import { serverFetch } from '../api/client';
import type { PrepOperations } from '../lib/libraryTypes';

/** Ruft ``POST /api/v1/prep`` mit Source + Ops, gibt PNG-Blob zurück.
 *
 * Zwei Quell-Varianten:
 *
 * * **``sourcePath`` gesetzt**: das Backend lädt die Originaldatei in voller Auflösung von der
 *   Platte (Library-Wurzel- validiert). Der ``sourceBlob`` wird dann **nicht** hochgeladen — kein
 *   Multi-MB-Upload. Aufrufer darf ``null`` als Blob übergeben.
 * * **``sourcePath`` undefined**: der ``sourceBlob`` wird wie bisher als Multipart-``source``
 *   hochgeladen.
 *
 * Exportiert, damit die KI-Vorschau im DetailPane denselben Roundtrip nutzen kann (ohne
 * Ziel-Store-Schreiben). */
export async function postPrep(
  sourceBlob: Blob | null,
  sourceFilename: string,
  ops: PrepOperations,
  signal?: AbortSignal,
  sourcePath?: string,
): Promise<Blob> {
  const formData = new FormData();
  if (sourcePath !== undefined) {
    // Voll-Auflösungs-Pfad: nur den Pfad schicken, der Server liest das Original von der Platte.
    formData.append('source_path', sourcePath);
  } else {
    if (sourceBlob === null) {
      throw new Error('postPrep: sourceBlob oder sourcePath muss gesetzt sein.');
    }
    formData.append('source', sourceBlob, sourceFilename);
  }
  formData.append(
    'params',
    JSON.stringify({
      rotate_deg: ops.rotate_deg,
      // Additiv. Backend-Default ist 'reflect', sodass ältere Aufrufer (ops ohne fill_voids-Feld)
      // bit-identisch zum Pfad bleiben. Das Frontend setzt das Feld immer, damit der
      // Round-Trip-Vertrag explizit ist.
      fill_voids: ops.fill_voids ?? 'reflect',
      // Verlustfreie Ausricht-Ops mitsenden, damit /prep-Render (KI/Q) das gedrehte/gespiegelte
      // Resultat liefert, das die Vorschau zeigt. Backend-Defaults (0/false) decken Alt-Aufrufer
      // ab.
      rotate_quarter: ops.rotate_quarter ?? 0,
      flip_h: ops.flip_h ?? false,
      flip_v: ops.flip_v ?? false,
      // Crop mitsenden (Backend schneidet als letzten Schritt auf der voll-aufloesenden,
      // transformierten Leinwand). ``null`` = kein Crop; Alt-Aufrufer ohne das Feld decken den
      // Backend-Default ab.
      crop: ops.crop ?? null,
    }),
  );
  // openapi-fetch unterstützt Multipart noch nicht stabil — wir
  // verwenden hier ``serverFetch`` (aus ``api/client``) für den Body, analog ``buildComposeRequest``-Aufrufer in
  // ``ComposerToolbar``. Der generierte Client würde ``params`` als JSON
  // serialisieren und das Multipart-Encoding zerschreddern.
  const init: RequestInit = { method: 'POST', body: formData };
  if (signal !== undefined) {
    init.signal = signal;
  }
  const response = await serverFetch('/api/v1/prep', init);
  if (!response.ok) {
    const detail = await safeReadDetail(response);
    throw new Error(`POST /prep: HTTP ${response.status} — ${detail}`);
  }
  return await response.blob();
}

/** Resultat von ``POST /prep-save``. Spiegelt
 * :class:`backend.api.schemas.library.PrepSaveResponse`. */
export interface PrepSaveResult {
  /** Absoluter Pfad, an den geschrieben wurde. */
  saved_path: string;
  /** Größe der geschriebenen Datei in Bytes. */
  bytes: number;
}

/** Ruft ``POST /api/v1/prep-save``: das Backend rendert das Prep-Resultat voll-aufloesend (oder
 * übernimmt einen bereits gerenderten Blob) und **schreibt** es an ``savePath``.
 *
 * Zwei Schreib-Quellen:
 *
 * * **``renderedBlob`` gesetzt** (Optimierung): die schon voll- auflösend gerenderte
 *   KI/Quilting-Vorschau wird als Multipart hochgeladen und nur durchgeschrieben (in die
 *   Ziel-Endung umkodiert) — kein 1–2-min-Re-Render. ``params``/``sourcePath`` entfallen dann.
 * * **sonst**: das Backend rendert aus ``ops`` + ``sourcePath`` (Original
 *   voll-aufloesend von der Platte, Library-Wurzel-validiert).
 *
 * Das Ziel-Format folgt der ``savePath``-Endung (Backend ``image_io``):
 * „Speichern" behält das Original-Format, „Speichern unter…" die frei
 * gewählte Endung. */
export async function postPrepSave(
  savePath: string,
  ops: PrepOperations,
  sourcePath: string,
  renderedBlob: Blob | null,
  signal?: AbortSignal,
): Promise<PrepSaveResult> {
  const formData = new FormData();
  formData.append('save_path', savePath);
  if (renderedBlob !== null) {
    formData.append('rendered', renderedBlob, 'rendered.png');
  } else {
    formData.append('source_path', sourcePath);
    formData.append(
      'params',
      JSON.stringify({
        rotate_deg: ops.rotate_deg,
        fill_voids: ops.fill_voids ?? 'reflect',
        rotate_quarter: ops.rotate_quarter ?? 0,
        flip_h: ops.flip_h ?? false,
        flip_v: ops.flip_v ?? false,
        crop: ops.crop ?? null,
      }),
    );
  }
  const init: RequestInit = { method: 'POST', body: formData };
  if (signal !== undefined) {
    init.signal = signal;
  }
  const response = await serverFetch('/api/v1/prep-save', init);
  if (!response.ok) {
    const detail = await safeReadDetail(response);
    throw new Error(`POST /prep-save: HTTP ${response.status} — ${detail}`);
  }
  return (await response.json()) as PrepSaveResult;
}

async function safeReadDetail(response: Response): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    return body.detail ?? response.statusText;
  } catch {
    return response.statusText;
  }
}
