// Container für den Nahtlos-Q-Modus (UC-TilesQ).
//
// 3-Schritt-Wizard, 1:1-Spiegel von TilesPanel.tsx (KI-Seite), eigene Datei (kein Cross-Import
// zwischen Modus-UIs):
//   - Schritt 1 (Crop)    : TilesQCropToolbar + TilesQCropCanvas vollflächig.
//   - Schritt 2 (Kacheln) : TilesQGridToolbar + Sidebar links (CropThumbnailQ)
//                           + GridEditorQ rechts.
//   - Schritt 3 (Vorschau): CompositionPreviewQ vollflächig (read-only,
//                           außer Reroll).
//
// Header ist immer der TilesQStepper — er erlaubt den Sprung zwischen Schritten ohne Datenverlust.
// ``setComposeDone`` schaltet automatisch auf ``step='preview'``.
//
// Der Viewport des CropCanvas liegt im Store statt im Panel-State, damit der Wert den
// Schrittwechsel + Re-Mount in Schritt 'grid' überlebt — der canvasHost-Div existiert nur in
// Schritt 'crop' im DOM, sonst könnte der ResizeObserver nichts messen und CropThumbnailQ/
// GridEditorQ würden ohne Foto-Hintergrund rendern.
//
// Import-Regel: ``ui → state, ui, lib``.

import { useEffect, useRef } from 'react';

import {
  useTilesQCropViewport,
  useTilesQSample,
  useTilesQStep,
  useTilesQStore,
} from '../../state/tilesQStore';

import { CompositionPreviewQ } from './CompositionPreviewQ';
import { CropThumbnailQ } from './CropThumbnailQ';
import { GridEditorQ } from './GridEditorQ';
import { TilesQCropCanvas } from './TilesQCropCanvas';
import { TilesQCropToolbar } from './TilesQCropToolbar';
import { TilesQGridToolbar } from './TilesQGridToolbar';
import { TilesQStepper } from './TilesQStepper';
import styles from './TilesQPanel.module.css';

export function TilesQPanel() {
  const canvasHostRef = useRef<HTMLDivElement | null>(null);
  const viewport = useTilesQCropViewport();
  const setCropViewport = useTilesQStore((s) => s.setCropViewport);
  const sample = useTilesQSample();
  const step = useTilesQStep();

  useEffect(() => {
    const el = canvasHostRef.current;
    if (el === null) return;
    const update = () => {
      setCropViewport(el.clientWidth, el.clientHeight);
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, [step, setCropViewport]);

  return (
    <div className={styles.panel}>
      <TilesQStepper />
      {step === 'crop' && (
        <>
          <TilesQCropToolbar viewport={viewport} />
          <div ref={canvasHostRef} className={styles.canvasFull}>
            <TilesQCropCanvas />
          </div>
        </>
      )}
      {step === 'grid' && (
        <>
          <TilesQGridToolbar viewport={viewport} />
          <div className={styles.gridWorkspace}>
            <aside className={styles.gridSidebar}>
              <CropThumbnailQ viewport={viewport} />
            </aside>
            <div className={styles.gridMain}>
              <GridEditorQ disabled={sample === null} viewport={viewport} />
            </div>
          </div>
        </>
      )}
      {step === 'preview' && (
        <div className={styles.previewMain}>
          <CompositionPreviewQ viewport={viewport} />
        </div>
      )}
    </div>
  );
}
