// Toolbar für Schritt 2 (Kacheln) des Kacheln-(Q)-Wizards.
//
// Grid-Hälfte der früheren kombinierten ``TilesQToolbar``. Bedien-Elemente:
//   1. Naht-Breite-Slider (8–64 px).
//   3. „Kachel verbinden"-Button (``POST /api/v1/tiles-q-compose``).
//
// Seed-Feld/Wuerfel und „Reroll" gehören bewusst NUR in die Schritt-3-
// Vorschau (``CompositionPreviewQ``): der Seed wirkt erst beim Komponieren,
// nicht auf die Live-Grid-Grafik in Schritt 2 — dort wären die Bedienelemente
// wirkungslos und verwirrend. Der Seed wird intern verwaltet (Store-Default),
// in Schritt 3 angezeigt und per „Reroll" gewürfelt.
//
// Der Compose-Worker + die Gating-Ableitungen (composeBlocked, Patch-Range, Komposit-Limit) leben
// im geteilten Hook ``useTilesQCompose`` — denselben nutzt der Reroll-Button in der Vorschau,
// damit es keinen duplizierten Multipart-/Blob-Pfad gibt. Bei Erfolg setzt ``setComposeDone`` den
// Wizard automatisch auf Schritt 3.
//
// Import-Regel: ``ui → api, state, styles, ui, lib``.

import { useEffect, type ChangeEvent } from 'react';

import {
  TILES_Q_MAX_COMPOSITE_PX,
  TILES_Q_MAX_SEAM_WIDTH_PX,
  TILES_Q_MIN_PATCH_PX,
  TILES_Q_MIN_SEAM_WIDTH_PX,
} from '../../lib/tilesQTypes';
import {
  useTilesQComposeStatus,
  useTilesQPatchPx,
  useTilesQSeamWidthPx,
  useTilesQStore,
} from '../../state/tilesQStore';
import { useTilesQCompose } from '../../state/useTilesQCompose';

import { HelpHint } from '../help/HelpHint';

import styles from './TilesQToolbar.module.css';

export interface TilesQGridToolbarProps {
  /** Viewport-Größe des ``TilesQCropCanvas`` aus :file:`TilesQPanel.tsx`.
   * Geht an ``useTilesQCompose`` (Crop-Rect in Foto-Pixeln). */
  viewport: { w: number; h: number };
}

export function TilesQGridToolbar({ viewport }: TilesQGridToolbarProps) {
  const seamWidthPx = useTilesQSeamWidthPx();
  const patchPx = useTilesQPatchPx();
  const composeStatus = useTilesQComposeStatus();
  const setSeamWidthPx = useTilesQStore((s) => s.setSeamWidthPx);
  const setPatchPx = useTilesQStore((s) => s.setPatchPx);

  const {
    runCompose,
    composeBlocked,
    dynamicMaxPatch,
    limitExceeded,
    compositeW,
    compositeH,
  } = useTilesQCompose(viewport);

  useEffect(() => {
    if (patchPx > dynamicMaxPatch) {
      setPatchPx(dynamicMaxPatch);
    }
  }, [patchPx, dynamicMaxPatch, setPatchPx]);

  const handleSeamSlider = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setSeamWidthPx(
      Math.max(
        TILES_Q_MIN_SEAM_WIDTH_PX,
        Math.min(TILES_Q_MAX_SEAM_WIDTH_PX, Math.round(raw)),
      ),
    );
  };

  const handlePatchSlider = (event: ChangeEvent<HTMLInputElement>) => {
    const raw = Number(event.target.value);
    if (!Number.isFinite(raw)) return;
    setPatchPx(
      Math.max(TILES_Q_MIN_PATCH_PX, Math.min(dynamicMaxPatch, Math.round(raw))),
    );
  };

  const handleCompose = () => {
    void runCompose(null);
  };

  return (
    <div className={styles.toolbar} role="toolbar" aria-label="Nahtlos-Q-Toolbar (Grid)">
      <div className={styles.group}>
        <label className={styles.field}>
          <span className={styles.fieldLabel}>
            Naht-Breite ({seamWidthPx} px)
            <HelpHint title="Naht-Breite (px)" compact>
              Wie breit ist der Streifen, in dem Quilting die Übergänge
              zwischen benachbarten Kacheln zusammennäht. Schmal
              (8–16&nbsp;px): kaum sichtbare Naht, aber harte Muster-
              Sprünge bleiben eher. Breit (32–64&nbsp;px): weicherer
              Übergang, Strukturen können verwaschen werden.
            </HelpHint>
          </span>
          <input
            type="range"
            min={TILES_Q_MIN_SEAM_WIDTH_PX}
            max={TILES_Q_MAX_SEAM_WIDTH_PX}
            step={1}
            value={seamWidthPx}
            onChange={handleSeamSlider}
            className={styles.seamSlider}
            aria-label="Naht-Breite in Pixeln"
          />
        </label>
      </div>
      <div className={styles.group}>
        <label className={styles.field}>
          <span className={styles.fieldLabel}>
            Patch ({patchPx} px, max {dynamicMaxPatch})
            <HelpHint title="Patch-Größe (px)" compact>
              Größe der Muster-Bausteine, die das Quilting für die
              Nahtbildung wählt — in Pixeln innerhalb der Kachel.
              Klein: feine, lebendige Übergänge; groß: markante
              Strukturen bleiben besser erhalten. Maximum wird
              automatisch auf die halbe kleinere Kachel-Seite begrenzt.
            </HelpHint>
          </span>
          <input
            type="range"
            min={TILES_Q_MIN_PATCH_PX}
            max={dynamicMaxPatch}
            step={1}
            value={Math.min(patchPx, dynamicMaxPatch)}
            onChange={handlePatchSlider}
            className={styles.patchSlider}
            aria-label="Quilting-Patch-Kantenlänge in Pixeln"
          />
        </label>
      </div>
      <div className={styles.group}>
        <span className={styles.actionRow}>
          <button
            type="button"
            className={styles.composeButton}
            disabled={composeBlocked}
            onClick={handleCompose}
          >
            {composeStatus.kind === 'running' ? 'KACHEL VERBINDEN …' : 'KACHEL VERBINDEN'}
          </button>
          <HelpHint title="Kachel verbinden" placement="top">
            Schickt das Kachel-Raster ans Backend und lässt Quilting die
            Nähte zwischen den Kacheln zusammennähen — ohne KI, dafür
            schnell und deterministisch. Das Komposit erscheint danach
            als Vorschau und kann heruntergeladen werden.
          </HelpHint>
        </span>
        {composeStatus.kind === 'error' && (
          <span className={styles.errorText} role="alert">
            {composeStatus.message}
          </span>
        )}
        {limitExceeded && (
          <span className={styles.warnText} role="alert">
            Komposit {compositeW}×{compositeH} px überschreitet {TILES_Q_MAX_COMPOSITE_PX}-px-Limit.
          </span>
        )}
      </div>
    </div>
  );
}
