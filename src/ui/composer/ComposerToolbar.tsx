// Toolbar für den Single-Tile-Composer.
//
// Drei Bedienelemente:
//   1. Sample-Datei-Auswahl.
//   2. ``master_cm``-Number-Input (1..500, Default 60).
//   3. „Komponieren"-Button, der ``POST /api/v1/compose`` triggert.
//
// Der Compose-Roundtrip lebt **bewusst** in dieser Komponente (nicht
// im AppShell-Handler), weil:
//   - Compose ist synchron (kein WebSocket, kein Cancel-Token), passt
//     nicht zum AppShell-Pipeline-Lifecycle.
//   - Composer-State (Sample + Crop) ist genau hier verfügbar; ein
//     Detour über AppShell wäre reine Indirektion ohne State-Vorteil.
//
// Import-Regel: ``ui → api, state, styles, ui, lib``.

import { useRef, type ChangeEvent } from 'react';

import { api, resolveServerUrl } from '../../api/client';
import type { components } from '../../api/types';
import { buildComposeRequest } from '../../lib/buildComposeRequest';
import {
  CROP_SIZE_MIN_PX,
  MAX_ZOOM_FACTOR,
  clampCropPan,
  computeCropRectInPhotoPx,
  computeFitZoom,
  computeMinZoom,
} from '../../lib/crop_geometry';
import {
  MAX_MASTER_CM,
  MAX_SEAM_WIDTH_PX,
  MIN_MASTER_CM,
  MIN_SEAM_WIDTH_PX,
  useComposerComposeStatus,
  useComposerCrop,
  useComposerSample,
  useComposerSeam,
  useComposerStore,
  type MasterEntry,
} from '../../state/composerStore';


import { HelpHint } from '../help/HelpHint';

import {
  CROP_WHEEL_ZOOM_STEP,
  applyWheelDelta,
  sliderToZoom,
  zoomToSlider,
} from './composer_zoom';
import styles from './ComposerToolbar.module.css';

type ComposeResponse = components['schemas']['ComposeResponse'];

export interface ComposerToolbarProps {
  /** Wird aus ``ComposerPanel`` injiziert (Viewport-Größe des
   * ``CropCanvas``). Brauchen wir hier für ``computeCropRectInPhotoPx``
   * — sonst könnte der „Komponieren"-Button nicht entscheiden, ob das
   * Crop-Rect valide ist. */
  viewport: { w: number; h: number };
}

/** Liest die nativen Pixel-Maße einer Bild-Datei (HTMLImageElement-
 * Workaround, weil ``createImageBitmap`` in jsdom/Test fehlt). Wird
 * vom Sample-Picker gerufen. */
async function probeImageDimensions(
  file: File,
): Promise<{ width: number; height: number; objectUrl: string }> {
  const objectUrl = URL.createObjectURL(file);
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      resolve({ width: img.naturalWidth, height: img.naturalHeight, objectUrl });
    };
    img.onerror = (err) => {
      try {
        URL.revokeObjectURL(objectUrl);
      } catch {
        /* nothing */
      }
      reject(err instanceof Error ? err : new Error('Bild konnte nicht geladen werden'));
    };
    img.src = objectUrl;
  });
}

/** Schickt einen ``POST /api/v1/compose``-Multipart-Request raus.
 *
 * openapi-fetch kennt den ``/api/v1/compose``-Pfad nach
 * ``npm run gen:types`` automatisch. Da der Body Multipart-Form ist,
 * geben wir wie in :func:`startGenerate` (``AppShell.tsx``) das
 * ``FormData`` über ``bodySerializer`` durch und casten ``body`` auf
 * die generierten String-Felder. */
async function postCompose(formData: FormData): Promise<ComposeResponse> {
  const client = await api();
  const { data, error, response } = await client.POST('/api/v1/compose', {
    body: {
      source: '' as unknown as string,
      params: '' as unknown as string,
    },
    bodySerializer: () => formData,
  });
  if (error !== undefined || data === undefined) {
    // RFC-7807-``detail`` aus dem Error-Body extrahieren, damit der User
    // den Backend-Grund (Crop außerhalb des Bildes, Schema-Verletzung,
    // OffsetError, …) sieht — sonst nur ein nackter HTTP-Code.
    let detail: string | undefined;
    try {
      const body = (error ?? {}) as { detail?: unknown };
      if (typeof body.detail === 'string') {
        detail = body.detail;
      }
    } catch {
      /* error war kein Objekt — Status bleibt die einzige Info. */
    }
    const suffix = detail !== undefined ? ` — ${detail}` : '';
    throw new Error(`POST /compose fehlgeschlagen (HTTP ${response.status})${suffix}`);
  }
  return data;
}

/** Holt das Master-PNG als Blob + lokale ObjectURL für die
 * ``<img src>``-Anzeige in ``MasterPreview``. */
async function downloadMasterPreview(masterUrl: string): Promise<string> {
  const absUrl = await resolveServerUrl(masterUrl);
  const resp = await fetch(absUrl);
  if (!resp.ok) {
    throw new Error(`GET ${masterUrl} fehlgeschlagen (HTTP ${resp.status})`);
  }
  const blob = await resp.blob();
  return URL.createObjectURL(blob);
}

export function ComposerToolbar({ viewport }: ComposerToolbarProps) {
  const sample = useComposerSample();
  const crop = useComposerCrop();
  const seam = useComposerSeam();
  const composeStatus = useComposerComposeStatus();
  const setSample = useComposerStore((s) => s.setSample);
  const setMasterCm = useComposerStore((s) => s.setMasterCm);
  const setCropZoomAndPan = useComposerStore((s) => s.setCropZoomAndPan);
  const setSeamWidthPxX = useComposerStore((s) => s.setSeamWidthPxX);
  const setSeamWidthPxY = useComposerStore((s) => s.setSeamWidthPxY);
  const setComposeRunning = useComposerStore((s) => s.setComposeRunning);
  const setComposeDone = useComposerStore((s) => s.setComposeDone);
  const setComposeError = useComposerStore((s) => s.setComposeError);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Zoom-Steuerung. Schreibt Zoom + clamped Pan in einem atomaren Setter, weil Pan sonst beim
  // Reinzoomen über den Foto-Rand rutscht. Der Wheel-Handler in ``CropCanvas`` macht das bereits
  // selbst (siehe Why dort) — die Toolbar-Controls brauchen denselben Vertrag.
  const zoomControlsEnabled =
    sample !== null && viewport.w > 0 && viewport.h > 0;
  const minZoom = zoomControlsEnabled
    ? computeMinZoom(sample, viewport)
    : 0.1;
  const maxZoom = MAX_ZOOM_FACTOR;
  const sliderValue = zoomControlsEnabled
    ? zoomToSlider(crop.zoom, minZoom, maxZoom)
    : 0;

  const applyZoom = (rawZoom: number) => {
    if (!zoomControlsEnabled) return;
    const clampedZoom = Math.max(minZoom, Math.min(maxZoom, rawZoom));
    if (clampedZoom === crop.zoom) return;
    const clampedPan = clampCropPan(
      { x: crop.x, y: crop.y },
      clampedZoom,
      sample,
      viewport,
    );
    setCropZoomAndPan(clampedZoom, clampedPan.x, clampedPan.y);
  };

  const handleZoomIn = () => {
    applyZoom(applyWheelDelta(crop.zoom, -100, CROP_WHEEL_ZOOM_STEP));
  };
  const handleZoomOut = () => {
    applyZoom(applyWheelDelta(crop.zoom, 100, CROP_WHEEL_ZOOM_STEP));
  };
  const handleZoomSlider = (event: ChangeEvent<HTMLInputElement>) => {
    const slider = Number(event.target.value) / 1000;
    if (!Number.isFinite(slider)) return;
    applyZoom(sliderToZoom(slider, minZoom, maxZoom));
  };
  const handleFitZoom = () => {
    if (!zoomControlsEnabled) return;
    applyZoom(computeFitZoom(sample, viewport));
  };

  const cropRectPhoto =
    sample !== null && viewport.w > 0 && viewport.h > 0
      ? computeCropRectInPhotoPx(crop, viewport, sample)
      : { x: 0, y: 0, size: 0 };

  const composeBlocked =
    sample === null ||
    cropRectPhoto.size < CROP_SIZE_MIN_PX ||
    composeStatus.kind === 'running' ||
    !Number.isFinite(crop.masterCm) ||
    crop.masterCm < MIN_MASTER_CM ||
    crop.masterCm > MAX_MASTER_CM;

  const handleFileChange = async (event: ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file === undefined) return;
    try {
      const dims = await probeImageDimensions(file);
      setSample({
        file,
        width: dims.width,
        height: dims.height,
        objectUrl: dims.objectUrl,
      });
    } catch (err) {
      setComposeError(
        err instanceof Error
          ? `Sample konnte nicht geladen werden: ${err.message}`
          : 'Sample konnte nicht geladen werden.',
      );
    } finally {
      // Input-Wert reset, damit derselbe File-Name erneut wählbar ist.
      if (fileInputRef.current !== null) fileInputRef.current.value = '';
    }
  };

  const handleMasterCmChange = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setMasterCm(raw);
  };

  const handleSeamXChange = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setSeamWidthPxX(raw);
  };

  const handleSeamYChange = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setSeamWidthPxY(raw);
  };

  const handleCompose = async () => {
    if (sample === null) return;
    // Jeder Lauf hat sein eigenes Status-Objekt; ``setSample``/``reset``
    // ersetzen es. So erkennt der Lauf, dass er überholt ist.
    let run: unknown = null;
    const isCurrent = () => useComposerStore.getState().composeStatus === run;
    try {
      const request = buildComposeRequest({
        sample,
        crop,
        viewport,
        seam,
      });
      const formData = new FormData();
      formData.append('source', request.sourceBlob, request.sourceFilename);
      formData.append('params', JSON.stringify(request.params));

      setComposeRunning();
      run = useComposerStore.getState().composeStatus;
      const response = await postCompose(formData);
      const previewObjectUrl = await downloadMasterPreview(response.master_url);
      const master: MasterEntry = {
        masterId: response.master_id,
        url: response.master_url,
        metaUrl: response.master_meta_url,
        masterCm: response.master_cm,
        masterSizePx: response.master_size_px,
        cropRect: response.crop_rect,
        sourceFilename: response.source_filename,
        seed: response.seed,
        seamWidthPct: response.seam_width_pct,
        seamWidthPxX: response.seam_width_px_x,
        seamWidthPxY: response.seam_width_px_y,
        createdAt: response.created_at,
        previewObjectUrl,
      };
      if (!isCurrent()) {
        // Quelle gewechselt oder zurückgesetzt: Antwort gehört zum alten Stand.
        URL.revokeObjectURL(previewObjectUrl);
        return;
      }
      setComposeDone(master);
    } catch (err) {
      if (run !== null && !isCurrent()) return;
      setComposeError(
        err instanceof Error ? err.message : 'Compose-Roundtrip fehlgeschlagen',
      );
    }
  };

  return (
    <div className={styles.toolbar} role="toolbar" aria-label="Composer-Toolbar">
      <div className={styles.group}>
        <label className={styles.fileLabel}>
          Sample-Foto
          <input
            ref={fileInputRef}
            type="file"
            accept="image/*"
            className={styles.fileInput}
            onChange={(event) => {
              void handleFileChange(event);
            }}
          />
        </label>
        {sample !== null && (
          <span className={styles.sampleName} title={sample.file.name}>
            {sample.file.name} ({sample.width}×{sample.height} px)
          </span>
        )}
      </div>
      <div className={styles.group}>
        <label className={styles.field}>
          <span className={styles.fieldLabel}>
            Material-Kantenlänge (cm)
            <HelpHint title="Material-Kantenlänge (cm)" compact>
              Wie groß ist das echte Material auf deinem Sample-Foto —
              gemessen an der Seite, die du gleich croppst? Daraus
              berechnet die App, wie viel Material-Rand für die
              Nahtbildung übrig bleibt. Wichtig für realistische cm-zu-
              Pixel-Verhältnisse im späteren Generieren-Modus.
            </HelpHint>
          </span>
          <input
            type="number"
            min={MIN_MASTER_CM}
            max={MAX_MASTER_CM}
            step={0.5}
            value={Number.isFinite(crop.masterCm) ? crop.masterCm : ''}
            onChange={handleMasterCmChange}
            className={styles.numberInput}
            aria-label="Material-Kantenlänge in cm"
          />
        </label>
      </div>
      <div
        className={styles.seamGroup}
        role="group"
        aria-label="Naht-Breite (Pixel pro Achse)"
      >
        <span className={styles.fieldLabel}>
          Naht-Breite (px)
          <HelpHint title="Naht-Breite (px)" compact>
            Wie viele Pixel der 512-Master-Kachel verbraucht das KI-
            Modell für die Nahtbildung — getrennt pro Achse. Die X-
            Achse betrifft den senkrechten Naht-Streifen (links/rechts),
            die Y-Achse den waagerechten (oben/unten). Bei
            richtungs-betonten Mustern (Holzmaserung, Fugen) hilft
            unterschiedliche Breite pro Achse. Standard 41 px ≅ 8 %.
          </HelpHint>
        </span>
        <label className={styles.seamSliderLabel}>
          <span>X ({seam.pxX} px)</span>
          <input
            type="range"
            min={MIN_SEAM_WIDTH_PX}
            max={MAX_SEAM_WIDTH_PX}
            step={1}
            value={seam.pxX}
            onChange={handleSeamXChange}
            className={styles.seamSlider}
            aria-label="Naht-Breite X-Achse in Pixeln"
          />
        </label>
        <label className={styles.seamSliderLabel}>
          <span>Y ({seam.pxY} px)</span>
          <input
            type="range"
            min={MIN_SEAM_WIDTH_PX}
            max={MAX_SEAM_WIDTH_PX}
            step={1}
            value={seam.pxY}
            onChange={handleSeamYChange}
            className={styles.seamSlider}
            aria-label="Naht-Breite Y-Achse in Pixeln"
          />
        </label>
      </div>
      <div
        className={styles.zoomGroup}
        role="group"
        aria-label="Zoom-Steuerung"
      >
        <span className={styles.zoomLabel}>Zoom</span>
        <button
          type="button"
          className={styles.zoomButton}
          onClick={handleZoomOut}
          disabled={!zoomControlsEnabled}
          aria-label="Zoom verringern"
          title="Zoom verringern"
        >
          −
        </button>
        <input
          type="range"
          min={0}
          max={1000}
          step={1}
          value={Math.round(sliderValue * 1000)}
          onChange={handleZoomSlider}
          disabled={!zoomControlsEnabled}
          className={styles.zoomSlider}
          aria-label="Zoom-Slider"
        />
        <button
          type="button"
          className={styles.zoomButton}
          onClick={handleZoomIn}
          disabled={!zoomControlsEnabled}
          aria-label="Zoom erhöhen"
          title="Zoom erhöhen"
        >
          +
        </button>
        <button
          type="button"
          className={styles.zoomButton}
          onClick={handleFitZoom}
          disabled={!zoomControlsEnabled}
          title="Foto in Viewport einpassen"
        >
          Fit
        </button>
        <span className={styles.zoomReadout} aria-live="polite">
          {zoomControlsEnabled ? `${Math.round(crop.zoom * 100)} %` : '—'}
        </span>
      </div>
      <div className={styles.group}>
        <span className={styles.actionRow}>
          <button
            type="button"
            className={styles.composeButton}
            disabled={composeBlocked}
            onClick={() => {
              void handleCompose();
            }}
          >
            {composeStatus.kind === 'running' ? 'NAHTLOS MACHEN …' : 'NAHTLOS MACHEN'}
          </button>
          <HelpHint title="Nahtlos machen" placement="top">
            Schickt den gecroppten Ausschnitt ans KI-Modell LaMa. Das
            Modell füllt die Übergangsränder so, dass sich die Kachel
            sauber wiederholt — du bekommst eine fertige Master-Datei,
            die du danach im Generieren-Modus vergrößern kannst.
          </HelpHint>
        </span>
        {composeStatus.kind === 'error' && (
          <span className={styles.errorText} role="alert">
            {composeStatus.message}
          </span>
        )}
      </div>
    </div>
  );
}
