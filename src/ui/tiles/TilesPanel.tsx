// Container für den Kacheln-(KI)-Modus (UC-Tiles).
//
// 3-Schritt-Wizard:
//   - Schritt 1 (Crop)    : TilesCropToolbar + TilesCropCanvas vollflächig.
//   - Schritt 2 (Kacheln) : TilesGridToolbar + Sidebar links (CropThumbnail)
//                           + GridEditor rechts.
//   - Schritt 3 (Vorschau): CompositionPreview vollflächig (read-only).
//
// Header ist immer der TilesStepper — er erlaubt den Sprung zwischen
// Schritten ohne Datenverlust. ``setComposeDone`` (in :file:`TilesGridToolbar.tsx`)
// schaltet automatisch auf ``step='preview'``.
//
// Wie der Composer messen wir die Viewport-Größe des CropCanvas hier
// und reichen sie an die Toolbars + CropThumbnail weiter.

import { useEffect, useRef } from 'react';

import {
  useTilesCropViewport,
  useTilesSample,
  useTilesStep,
  useTilesStore,
} from '../../state/tilesStore';

import { CompositionPreview } from './CompositionPreview';
import { CropThumbnail } from './CropThumbnail';
import { GridEditor } from './GridEditor';
import { TilesCropCanvas } from './TilesCropCanvas';
import { TilesCropToolbar } from './TilesCropToolbar';
import { TilesGridToolbar } from './TilesGridToolbar';
import { TilesStepper } from './TilesStepper';
import styles from './TilesPanel.module.css';

export function TilesPanel() {
  const canvasHostRef = useRef<HTMLDivElement | null>(null);
  // Viewport-Pixelmasse liegen im Store statt im Panel-State, damit der
  // Wert einen Mode-Switch + Re-Mount in Schritt 'grid' überlebt — der
  // canvasHost-Div existiert nur in Schritt 'crop' im DOM, sonst kann der
  // ResizeObserver hier nichts messen und CropThumbnail/GridEditor würden
  // ohne Foto-Hintergrund rendern.
  const viewport = useTilesCropViewport();
  const setCropViewport = useTilesStore((s) => s.setCropViewport);
  const sample = useTilesSample();
  const step = useTilesStep();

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
      <TilesStepper />
      {step === 'crop' && (
        <>
          <TilesCropToolbar viewport={viewport} />
          <div ref={canvasHostRef} className={styles.canvasFull}>
            <TilesCropCanvas />
          </div>
        </>
      )}
      {step === 'grid' && (
        <>
          <TilesGridToolbar viewport={viewport} />
          <div className={styles.gridWorkspace}>
            <aside className={styles.gridSidebar}>
              <CropThumbnail viewport={viewport} />
            </aside>
            <div className={styles.gridMain}>
              <GridEditor disabled={sample === null} viewport={viewport} />
            </div>
          </div>
        </>
      )}
      {step === 'preview' && (
        <div className={styles.previewMain}>
          <CompositionPreview />
        </div>
      )}
      {/* Hidden mount of the crop canvas in non-crop steps would be the
       * only way to keep the viewport measurement warm; stattdessen lassen
       * wir den ResizeObserver beim Re-Mount in Schritt 1 neu messen. */}
    </div>
  );
}
