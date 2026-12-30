// Container des Nahtlos-(KI)-Composer-Modus.
//
// 2-Schritt-Wizard (analog Kacheln-(KI)-Modus):
//   - Schritt 1 (Zuschnitt): ComposerToolbar + CropCanvas vollflächig.
//   - Schritt 2 (Vorschau): MasterPreview vollbreit — Einzel-Vorschau mit „Nahtlos prüfen"-Toggle
//                            + Download (Grid-Interface entfernt).
//
// Header ist immer der ComposerStepper — er erlaubt den Sprung zwischen
// Schritten ohne Datenverlust. ``setComposeDone`` (im composerStore)
// schaltet automatisch auf ``step='preview'``.
//
// Wie der TilesPanel messen wir die Viewport-Größe des CropCanvas hier
// und reichen sie an die Toolbar weiter (Schritt 1 braucht den Wert
// für ``computeCropRectInPhotoPx``).
//
// Import-Regel: ``ui → state, ui, lib``.

import { useEffect, useRef, useState } from 'react';

import { useComposerStep } from '../../state/composerStore';

import { CropCanvas } from './CropCanvas';
import { ComposerStepper } from './ComposerStepper';
import { ComposerToolbar } from './ComposerToolbar';
import { MasterPreview } from './MasterPreview';

import styles from './ComposerPanel.module.css';

interface ViewportSize {
  w: number;
  h: number;
}

export function ComposerPanel() {
  const canvasHostRef = useRef<HTMLDivElement | null>(null);
  const [viewport, setViewport] = useState<ViewportSize>({ w: 0, h: 0 });
  const step = useComposerStep();

  useEffect(() => {
    const el = canvasHostRef.current;
    if (el === null) return;
    const update = () => {
      setViewport({ w: el.clientWidth, h: el.clientHeight });
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, [step]);

  return (
    <div className={styles.panel}>
      <ComposerStepper />
      {step === 'crop' && (
        <>
          <ComposerToolbar viewport={viewport} />
          <div ref={canvasHostRef} className={styles.canvasFull}>
            <CropCanvas />
          </div>
        </>
      )}
      {step === 'preview' && (
        <div className={styles.previewPane}>
          <MasterPreview />
        </div>
      )}
    </div>
  );
}
