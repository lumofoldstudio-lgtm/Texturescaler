// Toolbar für Schritt 1 (Zuschnitt) des Kacheln-(Q)-Wizards.
//
// Crop-Hälfte der früheren kombinierten ``TilesQToolbar``, 1:1-Spiegel von ``TilesCropToolbar``
// auf der KI-Seite. Bedien-Elemente:
//   1. Source-File-Picker.
//   2. Tile-W-Px + Tile-H-Px Number-Inputs (Default 512x512, Draft/Blur-
//      Commit — sonst clamped ein Zwischen-Tipp wie "5" sofort auf MIN).
//   3. Zoom-Controls (Slider + Buttons + Fit).
//   4. „Weiter zu Kacheln →"-Button (springt auf ``step='grid'``).
//
// Import-Regel: ``ui → api, state, styles, ui, lib``.

import { useEffect, useRef, useState, type ChangeEvent, type KeyboardEvent } from 'react';

import {
  TILES_Q_DEFAULT_TILE_PX,
  TILES_Q_MAX_TILE_PX,
  TILES_Q_MIN_TILE_PX,
} from '../../lib/tilesQTypes';
import {
  TILES_MAX_ZOOM_FACTOR,
  clampTilesCropPan,
  computeTilesFitZoom,
  computeTilesMinZoom,
} from '../../lib/tiles_crop_geometry';
import {
  useTilesQComposeStatus,
  useTilesQCrop,
  useTilesQSample,
  useTilesQSetStep,
  useTilesQStore,
} from '../../state/tilesQStore';

import {
  CROP_WHEEL_ZOOM_STEP,
  applyWheelDelta,
  sliderToZoom,
  zoomToSlider,
} from '../composer/composer_zoom';
import styles from './TilesQToolbar.module.css';

export interface TilesQCropToolbarProps {
  /** Viewport-Größe des ``TilesQCropCanvas`` aus :file:`TilesQPanel.tsx`.
   * Toolbar braucht das für Zoom-Controls. */
  viewport: { w: number; h: number };
}

/** Probe-Helper analog Composer (jsdom kennt ``createImageBitmap`` nicht,
 * deshalb ``HTMLImageElement``-Roundtrip). */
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

function clampTileInput(raw: number): number {
  if (!Number.isFinite(raw)) return TILES_Q_DEFAULT_TILE_PX;
  return Math.max(TILES_Q_MIN_TILE_PX, Math.min(TILES_Q_MAX_TILE_PX, Math.round(raw)));
}

export function TilesQCropToolbar({ viewport }: TilesQCropToolbarProps) {
  const sample = useTilesQSample();
  const crop = useTilesQCrop();
  const composeStatus = useTilesQComposeStatus();
  const setSample = useTilesQStore((s) => s.setSample);
  const setTileSize = useTilesQStore((s) => s.setTileSize);
  const setCropZoomAndPan = useTilesQStore((s) => s.setCropZoomAndPan);
  const setComposeError = useTilesQStore((s) => s.setComposeError);
  const setStep = useTilesQSetStep();
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Tile-Inputs: lokaler Draft, Commit erst auf Blur/Enter — sonst clamped
  // ein Zwischen-Tipp wie "5" (auf dem Weg zu "512") sofort auf MIN=16.
  const [tileWDraft, setTileWDraft] = useState(String(crop.tileWPx));
  const [tileHDraft, setTileHDraft] = useState(String(crop.tileHPx));
  const tileWFocused = useRef(false);
  const tileHFocused = useRef(false);
  useEffect(() => {
    if (!tileWFocused.current) setTileWDraft(String(crop.tileWPx));
  }, [crop.tileWPx]);
  useEffect(() => {
    if (!tileHFocused.current) setTileHDraft(String(crop.tileHPx));
  }, [crop.tileHPx]);

  const aspect = {
    tileWPx: crop.tileWPx,
    tileHPx: crop.tileHPx,
    frameHShare: crop.frameHShare ?? null,
  };
  const zoomControlsEnabled =
    sample !== null && viewport.w > 0 && viewport.h > 0;
  const minZoom = zoomControlsEnabled
    ? computeTilesMinZoom(sample, viewport, aspect)
    : 0.1;
  const maxZoom = TILES_MAX_ZOOM_FACTOR;
  const sliderValue = zoomControlsEnabled
    ? zoomToSlider(crop.zoom, minZoom, maxZoom)
    : 0;

  const applyZoom = (rawZoom: number) => {
    if (!zoomControlsEnabled) return;
    const clampedZoom = Math.max(minZoom, Math.min(maxZoom, rawZoom));
    if (clampedZoom === crop.zoom) return;
    const clampedPan = clampTilesCropPan(
      { x: crop.x, y: crop.y },
      clampedZoom,
      sample,
      viewport,
      aspect,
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
    applyZoom(computeTilesFitZoom(sample, viewport, aspect));
  };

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
      if (fileInputRef.current !== null) fileInputRef.current.value = '';
    }
  };

  const handleTileWChange = (event: ChangeEvent<HTMLInputElement>) => {
    setTileWDraft(event.target.value);
  };
  const handleTileHChange = (event: ChangeEvent<HTMLInputElement>) => {
    setTileHDraft(event.target.value);
  };
  const commitTileW = () => {
    tileWFocused.current = false;
    const clamped = clampTileInput(Number(tileWDraft));
    setTileSize(clamped, crop.tileHPx);
    setTileWDraft(String(clamped));
  };
  const commitTileH = () => {
    tileHFocused.current = false;
    const clamped = clampTileInput(Number(tileHDraft));
    setTileSize(crop.tileWPx, clamped);
    setTileHDraft(String(clamped));
  };
  const handleTileKeyDown = (event: KeyboardEvent<HTMLInputElement>) => {
    if (event.key === 'Enter') event.currentTarget.blur();
  };

  const handleNext = () => {
    setStep('grid');
  };

  return (
    <div className={styles.toolbar} role="toolbar" aria-label="Nahtlos-Q-Toolbar (Zuschnitt)">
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
          Kachel-Breite (px)
          <input
            type="number"
            min={TILES_Q_MIN_TILE_PX}
            max={TILES_Q_MAX_TILE_PX}
            step={1}
            value={tileWDraft}
            onChange={handleTileWChange}
            onFocus={() => {
              tileWFocused.current = true;
            }}
            onBlur={commitTileW}
            onKeyDown={handleTileKeyDown}
            className={styles.numberInput}
            aria-label="Kachel-Breite in Pixeln"
          />
        </label>
        <label className={styles.field}>
          Kachel-Höhe (px)
          <input
            type="number"
            min={TILES_Q_MIN_TILE_PX}
            max={TILES_Q_MAX_TILE_PX}
            step={1}
            value={tileHDraft}
            onChange={handleTileHChange}
            onFocus={() => {
              tileHFocused.current = true;
            }}
            onBlur={commitTileH}
            onKeyDown={handleTileKeyDown}
            className={styles.numberInput}
            aria-label="Kachel-Höhe in Pixeln"
          />
        </label>
      </div>
      <div className={styles.zoomGroup} role="group" aria-label="Zoom-Steuerung">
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
        <button
          type="button"
          className={styles.composeButton}
          disabled={sample === null}
          onClick={handleNext}
          title={
            sample === null
              ? 'Sample-Foto fehlt'
              : 'Weiter zu Schritt 2: Kacheln'
          }
        >
          Weiter zu Kacheln →
        </button>
        {composeStatus.kind === 'error' && (
          <span className={styles.errorText} role="alert">
            {composeStatus.message}
          </span>
        )}
      </div>
    </div>
  );
}
