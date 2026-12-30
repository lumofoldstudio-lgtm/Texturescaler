// Prep-Zone: Rotations-Slider + Verwerfen. Eck-Modus nach Rotation. Der frühere
// Vier-Wege-Radio-Block ist Füll-Buttons gewichen. Der KI-/mirror-Füller ist aus der UI raus (zu
// langsam, milchig); es bleiben „Lücken füllen (Q)" (Quilting, deterministisch) + „Ohne Füllung".
// Grundzustand ohne aktiven Button = ``reflect``. ``lama``/``mirror`` sind als Backend-Pfade
// erhalten, aber nicht mehr per Knopf erreichbar.
//
// Bewusst minimalistisch: ein Slider (Range ±45°, 0.1°-Schritt) + numerisches Input + die beiden
// Füll-Buttons. Der frühere „Verwerfen"-Button ist raus; das Zurücksetzen aller Prep-Ops liegt
// jetzt im „Ergebnis verwerfen"-Button im DetailPane (wo auch das fertige KI/Q-Resultat hängt).
//
// Import-Regel: ``ui → state, lib, styles, ui``.

import { useEffect, useState } from 'react';

import {
  MAX_ROTATE_DEG,
  MIN_ROTATE_DEG,
  defaultCropRect,
  defaultPrepOps,
  prepOpsAreAutoClearable,
  type PrepOperations,
} from '../../lib/libraryTypes';
import {
  useLibraryCropActive,
  useLibraryPrepOpsFor,
  useLibrarySelectedPath,
  useLibraryStore,
} from '../../state/libraryStore';

import { ModePikto } from '../pictograms/Pictograms';

import styles from './LibraryPanel.module.css';

// Der Identity-/Auto-Clear-Test liegt jetzt in ``libraryTypes`` (``prepOpsAreAutoClearable``),
// geteilt mit der Store-Action ``commitPrepRotate`` (Canvas-Rotations-Overlay), damit
// Slider/Number und Overlay gleich committen.

// Nur noch die zwei per Button erreichbaren Füller plus der Grundzustand. ``lama`` (einseitig) ist
// aus der UI raus; ein evtl. aus Altdaten geladenes ``fill_voids='lama'`` fällt hier auf ``none``
// (reflect) zurück — kein hängender Knopf-Zustand.
type CornerMode = 'none' | 'mirror' | 'quilting';

function cornerModeOf(ops: PrepOperations | undefined): CornerMode {
  if (ops === undefined) return 'none';
  if (ops.fill_voids === 'mirror') return 'mirror';
  if (ops.fill_voids === 'quilting') return 'quilting';
  return 'none';
}

// Winkel-Gating für den KI-Füller (mirror). Bei flachem Winkel (−10°…10°) ist der Eck-Void schmal
// genug für sauberes Inpainting; jenseits davon wird der Void zu tief → nur Quilting (Q) bleibt.
const KI_FILL_MAX_DEG = 10;

/** KI-Füller (mirror) erlaubt? Nur bei echter, flacher Rotation. */
function kiFillAllowed(deg: number): boolean {
  return Math.abs(deg) > 0 && Math.abs(deg) <= KI_FILL_MAX_DEG;
}

// Der Füll-Button löst jetzt den (KI/Q-)Render aus. Der Render lebt im DetailPane;
// ``onRequestRender`` reicht den Ziel-Modus + Winkel **explizit** hinauf (Stale-Closure-Schutz:
// direkt nach ``setPrepOps`` ist der DetailPane-State noch nicht aktualisiert). ``reflect``
// rendert nicht. ``onApplyFlatten`` löst das destruktive Backen aus (der aktuelle Stand wird
// voll-auflösend in ein neues Arbeitsbild gerendert; Logik im DetailPane). Wie ``onRequestRender``
// nur eine Trigger-Brücke nach oben.
export interface PrepZoneProps {
  onRequestRender?: (req: {
    fillMode: 'mirror' | 'quilting';
    rotateDeg: number;
  }) => void;
  onApplyFlatten?: () => void;
}

export function PrepZone({ onRequestRender, onApplyFlatten }: PrepZoneProps = {}) {
  const selectedPath = useLibrarySelectedPath();
  const ops = useLibraryPrepOpsFor(selectedPath);
  const setPrepOps = useLibraryStore((s) => s.setPrepOps);
  const clearPrepOps = useLibraryStore((s) => s.clearPrepOps);
  // Live-Draft für die DetailPane-CSS-Vorschau. Wird vom Slider bei jedem Tick geschrieben;
  // ``prepOps`` selbst erst beim Commit (MouseUp/Blur), damit der Identity-Auto-Clear nicht bei
  // jedem Tipp feuert.
  const setPrepRotateDraft = useLibraryStore((s) => s.setPrepRotateDraft);
  // Crop-Tool: Toggle-State + Live-Draft (geteilt mit dem DetailPane-Overlay über den Store).
  const cropActive = useLibraryCropActive();
  const setCropActive = useLibraryStore((s) => s.setCropActive);
  const setPrepCropDraft = useLibraryStore((s) => s.setPrepCropDraft);

  // Local-State für den Slider/Input — Commit beim Drop/Blur, sonst
  // schreibt jeder Tipp einen prepOps-Eintrag und der Drift-Schutz
  // (Identity-Auto-Clear) feuert dauernd.
  const [rotateDraft, setRotateDraft] = useState<number>(ops?.rotate_deg ?? 0);

  useEffect(() => {
    setRotateDraft(ops?.rotate_deg ?? 0);
  }, [ops?.rotate_deg, selectedPath]);

  // KI-Gating-Fallback: Der KI-Füller (mirror) gilt nur im Fenster −10°…10°. Zieht der Slider
  // darüber (oder zurück auf 0°), während KI aktiv war, fällt der Eck-Modus sauber auf ``reflect``
  // zurück — sonst bliebe ein ungültiges ``fill_voids='mirror'`` bei großem Winkel hängen.
  // Quilting (Q) bleibt unberührt (gilt über ±45°). Nur stabile Store-Actions in den Deps
  // (exhaustive-deps-konform).
  useEffect(() => {
    if (selectedPath === null || ops === undefined) return;
    if (ops.fill_voids === 'mirror' && !kiFillAllowed(rotateDraft)) {
      const next: PrepOperations = {
        ...ops,
        rotate_deg: rotateDraft,
        fill_voids: 'reflect',
      };
      if (prepOpsAreAutoClearable(next)) {
        clearPrepOps(selectedPath);
      } else {
        setPrepOps(selectedPath, next);
      }
    }
  }, [ops, rotateDraft, selectedPath, setPrepOps, clearPrepOps]);

  if (selectedPath === null) {
    return (
      <div className={styles.prepZone}>
        <span className={styles.prepHint}>Kein Eintrag selektiert.</span>
      </div>
    );
  }

  const commitOps = (next: PrepOperations): void => {
    if (prepOpsAreAutoClearable(next)) {
      clearPrepOps(selectedPath);
    } else {
      setPrepOps(selectedPath, next);
    }
  };

  const handleRotateChange = (raw: number): void => {
    if (!Number.isFinite(raw)) return;
    const clamped = Math.max(MIN_ROTATE_DEG, Math.min(MAX_ROTATE_DEG, raw));
    setRotateDraft(clamped);
    // Live in den Store, damit das DetailPane die CSS-Rotation synchron mit dem Slider zeigt.
    // ``prepOps`` selbst kommt erst im Commit-Pfad (handleRotateCommit), wie bisher.
    setPrepRotateDraft(clamped);
  };

  const handleRotateCommit = (): void => {
    const current = ops ?? defaultPrepOps();
    commitOps({ ...current, rotate_deg: rotateDraft });
  };

  // Die Eck-Modus-Handler ändern nur ``fill_voids`` und ``rotate_deg``; die verlustfreien
  // Ausricht-Ops (rotate_quarter/flip_*) müssen erhalten bleiben, sonst kippt ein Modus-Wechsel
  // die Drehung/ Spiegelung still zurück. Darum über den aktuellen Stand spreaden.
  const commitFill = (fill: PrepOperations['fill_voids']): void => {
    const current = ops ?? defaultPrepOps();
    commitOps({ ...current, rotate_deg: rotateDraft, fill_voids: fill });
  };

  const handleReflectFill = (): void => {
    // Default-Modus: BORDER_REFLECT_101 — die gespiegelten Ecken bleiben
    // in der Leinwand, kein KI-Roundtrip.
    commitFill('reflect');
  };

  const handleQuiltingFill = (): void => {
    // Quilting-Füller: fill_voids='quilting' (echte Adern per Image-Quilting, ohne LaMa). Füllt +
    // rendert in einem Schritt: setzt den Modus UND löst den Render aus (Modus + Winkel explizit,
    // da ``commitFill`` den DetailPane-State erst im nächsten Render aktualisiert). Re-Klick auf
    // den aktiven Button rendert neu.
    commitFill('quilting');
    onRequestRender?.({ fillMode: 'quilting', rotateDeg: rotateDraft });
  };

  // Verlustfreie Ausricht-Ops. Committen **sofort** (kein Zwischen-Draft nötig — np.rot90/np.flip
  // sind exakt): ``delta`` ±1 dreht 90° im/gegen den Uhrzeigersinn, modulo 4. ``rotate_deg`` zieht
  // den Live-Slider-Draft mit (analog ``commitFill``), damit eine uncommittete Slider-Stellung
  // beim Button-Klick nicht verloren geht.
  const handleRotateQuarter = (delta: number): void => {
    const current = ops ?? defaultPrepOps();
    const q = current.rotate_quarter ?? 0;
    const next = (((q + delta) % 4) + 4) % 4;
    commitOps({ ...current, rotate_deg: rotateDraft, rotate_quarter: next });
  };

  const handleToggleFlipH = (): void => {
    const current = ops ?? defaultPrepOps();
    commitOps({
      ...current,
      rotate_deg: rotateDraft,
      flip_h: !(current.flip_h ?? false),
    });
  };

  const handleToggleFlipV = (): void => {
    const current = ops ?? defaultPrepOps();
    commitOps({
      ...current,
      rotate_deg: rotateDraft,
      flip_v: !(current.flip_v ?? false),
    });
  };

  // „Zuschneiden"-Toggle. AN: Tool aktivieren und den Rahmen sofort „scharf stellen"
  // (gespeichertes ``crop`` oder zentrierter 80%- Rahmen) — was man sieht, wird auch geschnitten
  // (WYSIWYG). AUS: Crop wieder entfernen (der Identity-Auto-Clear in ``commitOps`` greift, wenn
  // sonst nichts gesetzt ist). Immer verfügbar, unabhängig von Rotation.
  const handleToggleCrop = (): void => {
    const current = ops ?? defaultPrepOps();
    if (cropActive) {
      setCropActive(false);
      setPrepCropDraft(null);
      commitOps({ ...current, rotate_deg: rotateDraft, crop: null });
    } else {
      const initial = current.crop ?? defaultCropRect();
      setCropActive(true);
      setPrepCropDraft(initial);
      commitOps({ ...current, rotate_deg: rotateDraft, crop: initial });
    }
  };

  const hasNonIdentityOps = ops !== undefined && !prepOpsAreAutoClearable(ops);
  const currentCornerMode = cornerModeOf(ops);
  // Aktivierungs-Gating des Q-Füll-Buttons am Live-Slider-Draft: aktiv, sobald überhaupt gedreht
  // (über den ganzen ±45°-Bereich); bei 0° aus (keine Voids zu füllen).
  const qFillAllowed = rotateDraft !== 0;
  // Aktiver Ausricht-Stand für die Button-Hervorhebung.
  const flipHActive = ops?.flip_h ?? false;
  const flipVActive = ops?.flip_v ?? false;

  return (
    <div className={styles.prepZone}>
      <div className={styles.prepHeader}>
        <span className={styles.prepTitle}>Prep-Zone</span>
        {hasNonIdentityOps && (
          <span
            className={styles.prepUnsavedBadge}
            title="Wird beim Ordner-Wechsel verworfen."
          >
            Ungespeichert
          </span>
        )}
      </div>

      {/* Verlustfreie Ausricht-Reihe (90°-Schritte + Spiegeln), getrennt vom
          Fein-Rotations-Slider. Committen sofort. Schritt-Nummern entfernt: die Werkzeuge
          erklären sich selbst. */}
      <div className={`${styles.prepRow} ${styles.prepRowSpread}`}>
        <span className={styles.prepLabel}>Ausrichten</span>
        <div className={styles.prepAlignGroup}>
          <button
            type="button"
            className={styles.prepAlignButton}
            onClick={() => handleRotateQuarter(-1)}
            aria-label="90° nach links drehen"
            title="90° gegen den Uhrzeigersinn drehen (verlustfrei, kein Qualitätsverlust)"
          >
            ⟲ 90°
          </button>
          <button
            type="button"
            className={styles.prepAlignButton}
            onClick={() => handleRotateQuarter(1)}
            aria-label="90° nach rechts drehen"
            title="90° im Uhrzeigersinn drehen (verlustfrei, kein Qualitätsverlust)"
          >
            ⟳ 90°
          </button>
          <button
            type="button"
            className={[
              styles.prepAlignButton,
              flipHActive ? styles.prepAlignButtonActive : '',
            ]
              .filter(Boolean)
              .join(' ')}
            onClick={handleToggleFlipH}
            aria-label="Horizontal spiegeln"
            aria-pressed={flipHActive}
            title="Horizontal spiegeln (links↔rechts, verlustfrei)"
          >
            ⇋
          </button>
          <button
            type="button"
            className={[
              styles.prepAlignButton,
              flipVActive ? styles.prepAlignButtonActive : '',
            ]
              .filter(Boolean)
              .join(' ')}
            onClick={handleToggleFlipV}
            aria-label="Vertikal spiegeln"
            aria-pressed={flipVActive}
            title="Vertikal spiegeln (oben↔unten, verlustfrei)"
          >
            ⇅
          </button>
        </div>
        {/* Rotation + Zuschneiden in dieselbe obere Reihe gezogen: die Kopfzeile bündelt
            Ausrichten + Rotation + Zuschneiden. Der Range-Slider lebt als Gradskala-Overlay im
            Vorschau-Canvas; hier bleibt der Number-Input als exakte Eingabe (commit onBlur). */}
        <div className={styles.prepRotateGroup}>
          <label htmlFor="prep-rotate" className={styles.prepInlineLabel}>
            Rotation
          </label>
          <input
            id="prep-rotate"
            type="number"
            min={MIN_ROTATE_DEG}
            max={MAX_ROTATE_DEG}
            step={0.1}
            value={rotateDraft}
            onChange={(e) => handleRotateChange(Number(e.target.value))}
            onBlur={handleRotateCommit}
            className={styles.prepNumberInput}
            aria-label="Rotation in Grad"
          />
          <span className={styles.prepUnit}>°</span>
        </div>
        {/* Zuschneiden-Toggle (rechts in der gleichmäßig verteilten oberen Reihe). Immer
            verfügbar, auch ohne Drehung. */}
        <button
          type="button"
          className={[
            styles.prepAlignButton,
            cropActive ? styles.prepAlignButtonActive : '',
          ]
            .filter(Boolean)
            .join(' ')}
          onClick={handleToggleCrop}
          aria-pressed={cropActive}
          title="Ausschnitt-Rahmen über der Vorschau ziehen — immer verfügbar (auch ohne Drehung)."
        >
          <svg
            viewBox="0 0 24 24"
            width="16"
            height="16"
            fill="none"
            stroke="currentColor"
            strokeWidth="2"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            <path d="M7 2 V17 a1 1 0 0 0 1 1 H22" />
            <path d="M2 7 H16 a1 1 0 0 1 1 1 V22" />
          </svg>{' '}
          {cropActive ? 'Zuschneiden aktiv' : 'Zuschneiden'}
        </button>
      </div>
      {cropActive && (
        <div className={styles.prepHint}>
          Rahmen über der Vorschau ziehen — Ecken/Kanten zum Anpassen.
        </div>
      )}

      {/* Zwei Füll-Buttons (Q/KI) plus,, ein explizites „Ohne Füllung". Q/KI füllen **und**
          rendern in einem Schritt (kein separater Render-Button mehr); Re-Klick auf den aktiven
          Füller rendert neu (kein Toggle-off). Der Weg zurück auf ``reflect`` (Rand spiegeln, kein
          Render) liegt jetzt im eigenen „Ohne Füllung"-Button, statt im früheren Re-Klick-Toggle.
          Winkel-Gating: Q über ±45° (sobald gedreht), KI nur −10°…10°, bei 0° beide aus. */}
      {/* Linkes „Lücken füllen"-Label entfernt; die Füll-Buttons erklären sich selbst und nutzen
          die volle Breite. */}
      <div className={styles.prepRow}>
        <div className={styles.prepFillGroup}>
          <button
            type="button"
            className={[
              styles.prepFillButton,
              currentCornerMode === 'quilting' ? styles.prepAlignButtonActive : '',
            ]
              .filter(Boolean)
              .join(' ')}
            onClick={handleQuiltingFill}
            disabled={!qFillAllowed}
            aria-pressed={currentCornerMode === 'quilting'}
            title={
              qFillAllowed
                ? 'Image-Quilting: füllt die Eck-Dreiecke mit echten Patches aus dem scharfen Original — die Maserung läuft real durch, kein milchiger Block. Ohne KI-Modell, kein Ladewarten. Klick rendert die Vorschau; erneuter Klick rendert neu.'
                : 'Erst drehen — ohne Rotation gibt es keine Eck-Lücken zu füllen.'
            }
          >
            <span className={styles.fillButtonIcon} aria-hidden="true">
              <ModePikto mode="fill" variant="a" />
            </span>
            Lücken füllen (Q)
          </button>
          {/* „Lücken füllen (KI)" (mirror/LaMa) entfernt: zu langsam (~30 s Erstaufruf), milchiges
              Resultat. Der Quilting-Füller (Q) deckt alle Winkel ab. Backend
              ``fill_voids='mirror'`` bleibt als API-Pfad erhalten, ist aber nicht mehr per Knopf
              erreichbar. */}
          {/* „Ohne Füllung": expliziter Weg zurück auf ``reflect`` (Rand spiegeln, kein Render),
              ersetzt das frühere Re-Klick-Toggle-off. Aktiv = ``none`` (kein Q/KI-Füller). Setzt
              nur ``fill_voids``, nukt NICHT alle Ops (das tut „Ergebnis verwerfen"). Immer wählbar
              — bei ``rotate_deg == 0`` ohnehin der Grundzustand. */}
          <button
            type="button"
            className={[
              styles.prepFillButton,
              currentCornerMode === 'none' ? styles.prepAlignButtonActive : '',
            ]
              .filter(Boolean)
              .join(' ')}
            onClick={handleReflectFill}
            aria-pressed={currentCornerMode === 'none'}
            title="Keine Eck-Füllung: die Ränder werden nur gespiegelt (BORDER_REFLECT_101). Kein KI/Quilting-Render — zurück zum Grundzustand."
          >
            Ohne Füllung
          </button>
        </div>
      </div>

      {/* „Anwenden (einbacken)": bäckt den aktuellen Stand (Ausrichtung + Füllung + Zuschnitt)
          destruktiv in ein neues Voll-Auflösungs-Basisbild im Speicher, passt es neu ein und setzt
          die Regler zurück. Danach lassen sich Drehen/Ausrichten/Füllen/ Zuschneiden beliebig oft
          und in jeder Reihenfolge wiederholen (die Ops werden unabhängig). Sichtbar nur bei
          nicht-identischen Ops; schreibt NICHT auf Platte — das tut erst „Speichern". */}
      {hasNonIdentityOps && (
        <div className={styles.prepRow}>
          <button
            type="button"
            className={styles.prepButton}
            onClick={() => onApplyFlatten?.()}
            title='Bäckt Ausrichtung/Füllung/Zuschnitt in ein neues Bild und passt es neu ein; danach beliebig weiter bearbeiten (jede Reihenfolge). Schreibt NICHT auf Platte — das tut erst „Speichern".'
          >
            Anwenden (einbacken)
          </button>
        </div>
      )}
    </div>
  );
}
