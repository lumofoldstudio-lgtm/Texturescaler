// Kleine read-only Vorschau des aktuellen Sample-Crops (Q).
//
// 1:1-Spiegel von ``CropThumbnail`` (KI-Seite), nur auf die Q-Hooks
// umgehängt. Wird in Schritt 2 (Kacheln) als Erinnerung an die Crop-
// Konfiguration angezeigt — Klick springt zurück in Schritt 1. Die
// Crop-Geometrie liegt im geteilten Helfer ``tiles_crop_geometry`` (kein
// Q-spezifischer Crop-Math-Code).
//
// Implementiert per ``background-image`` analog GridEditorQ: das Sample
// wird als Hintergrund einer Aspekt-Box gerendert, ``backgroundSize`` +
// ``backgroundPosition`` schneiden den Crop-Bereich heraus. Kein Canvas-
// Repaint, keine Backend-Roundtrips.
//
// Import-Regel: ``ui → state, ui, lib``.

import { useMemo } from 'react';

import { computeTilesCropRectInPhotoPx } from '../../lib/tiles_crop_geometry';
import {
  useTilesQCrop,
  useTilesQSample,
  useTilesQSetStep,
} from '../../state/tilesQStore';

import styles from './CropThumbnailQ.module.css';

export interface CropThumbnailQProps {
  /** Letzter gemessener Viewport des ``TilesQCropCanvas`` aus Schritt 1.
   * Wird gebraucht, um ``crop.x/y/zoom`` in ein Foto-Pixel-Rect zu
   * konvertieren. */
  viewport: { w: number; h: number };
}

/** Maximale Pixelmasse der Thumbnail-Box. Passt in die ~160-px-Sidebar
 * im Grid-Workspace. Klein gehalten, damit der Grid-Editor den Hauptteil
 * der Workspace-Fläche bekommt. */
const THUMB_MAX = 120;

export function CropThumbnailQ({ viewport }: CropThumbnailQProps) {
  const sample = useTilesQSample();
  const crop = useTilesQCrop();
  const setStep = useTilesQSetStep();

  const cropRect = useMemo(() => {
    if (sample === null) return null;
    if (viewport.w <= 0 || viewport.h <= 0) return null;
    return computeTilesCropRectInPhotoPx(crop, viewport, sample);
  }, [sample, crop, viewport]);

  const handleClick = () => {
    setStep('crop');
  };

  if (sample === null) {
    return (
      <div className={styles.wrap}>
        <p className={styles.title}>Sample-Crop</p>
        <div className={styles.empty}>Kein Sample geladen</div>
      </div>
    );
  }

  // Thumbnail-Box mit dem Crop-Aspekt darin — bei rechteckigem Crop
  // bekommen wir Letterboxing.
  const aspect = crop.tileWPx / crop.tileHPx;
  let boxW = THUMB_MAX;
  let boxH = THUMB_MAX;
  if (aspect >= 1) {
    boxH = Math.round(THUMB_MAX / aspect);
  } else {
    boxW = Math.round(THUMB_MAX * aspect);
  }

  const bgStyle: React.CSSProperties = {};
  if (cropRect !== null && cropRect.w > 0 && cropRect.h > 0) {
    const sx = boxW / cropRect.w;
    const sy = boxH / cropRect.h;
    bgStyle.backgroundImage = `url(${sample.objectUrl})`;
    bgStyle.backgroundSize = `${sample.width * sx}px ${sample.height * sy}px`;
    bgStyle.backgroundPosition = `${-cropRect.x * sx}px ${-cropRect.y * sy}px`;
    bgStyle.backgroundRepeat = 'no-repeat';
  }

  return (
    <div className={styles.wrap}>
      <p className={styles.title}>Sample-Crop</p>
      <button
        type="button"
        className={styles.thumbBtn}
        onClick={handleClick}
        title="Zurück zu Schritt 1: Zuschnitt bearbeiten"
        aria-label="Zurück zum Zuschnitt-Schritt"
      >
        <div
          className={styles.thumb}
          style={{ width: boxW, height: boxH, ...bgStyle }}
          aria-hidden="true"
        />
        <span className={styles.meta}>
          {crop.tileWPx}×{crop.tileHPx} px
          {cropRect !== null && cropRect.w > 0 && (
            <>
              {' · Foto '}
              {cropRect.w}×{cropRect.h}
            </>
          )}
        </span>
      </button>
    </div>
  );
}
