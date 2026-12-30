// Ziel-Maße: zwei Number-Inputs + Aspect-Lock.
//
// Aspect-Lock-Toggle friert beim Aktivieren das aktuelle Verhältnis
// ein und zieht die zweite Achse bei Änderungen an der ersten
// proportional mit. Beim Deaktivieren bleiben die Werte stehen.

import { useRef } from 'react';

import { useInputStore } from '../../../state/inputStore';
import { useFormLocked } from '../../../state/jobStore';
import { validateTargetCm } from '../../../lib/validation';
import { HelpHint } from '../../help/HelpHint';
import styles from '../ParameterPanel.module.css';

export function TargetCmField() {
  const target_cm = useInputStore((s) => s.target_cm);
  const setTargetCm = useInputStore((s) => s.setTargetCm);
  const aspectLock = useInputStore((s) => s.aspect_lock_target);
  const setAspectLock = useInputStore((s) => s.setAspectLockTarget);
  const locked = useFormLocked();

  // Ratio wird beim Aktivieren festgehalten; ref statt useState,
  // damit das Einfrieren nicht selbst ein Re-Render auslöst.
  const ratioRef = useRef<number>(target_cm[1] === 0 ? 1 : target_cm[0] / target_cm[1]);

  const error = validateTargetCm(target_cm);
  const w = target_cm[0];
  const h = target_cm[1];
  // Frisch geladene Textur kommt mit leeren Maßen (NaN); dann neutraler Hinweis statt rotem Fehler
  // (s. SourceCmField).
  const isEmpty = !Number.isFinite(w) && !Number.isFinite(h);

  const handleWidthChange = (next: number) => {
    if (aspectLock && Number.isFinite(next) && next > 0) {
      const newH = next / ratioRef.current;
      setTargetCm([next, Number(newH.toFixed(2))]);
    } else {
      setTargetCm([next, h]);
    }
  };

  const handleHeightChange = (next: number) => {
    if (aspectLock && Number.isFinite(next) && next > 0) {
      const newW = next * ratioRef.current;
      setTargetCm([Number(newW.toFixed(2)), next]);
    } else {
      setTargetCm([w, next]);
    }
  };

  const handleLockToggle = (locked: boolean) => {
    if (locked && h !== 0) {
      ratioRef.current = w / h;
    }
    setAspectLock(locked);
  };

  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <label className={styles.label} htmlFor="target_cm_w">
          Ziel-Textur (cm)
        </label>
        <HelpHint title="Ziel-Textur (cm)">
          Legt die Abmessungen der fertigen Textur fest. Geben Sie
          Breite und Höhe in Zentimetern an. Das Schloss-Symbol
          koppelt die beiden Achsen: Ist es aktiv, wird die zweite
          Seite beim Anpassen der ersten proportional mitgeführt.
        </HelpHint>
      </div>
      <div className={styles.row}>
        {/* Achsen-Marker A (oben/Breite) / B (links/Hoehe), große Buchstaben, damit sie sich von
            den kleinen Quell-a/b abheben. Spiegelt SourceCmField; rendert an den
            Ergebnis-Vorschau-Kanten ebenso (PreviewPanel). */}
        <span className={styles.dimLabel} aria-hidden="true">A</span>
        <input
          id="target_cm_w"
          type="number"
          inputMode="decimal"
          min={0}
          step={1}
          value={Number.isFinite(w) ? w : ''}
          onChange={(e) => handleWidthChange(Number(e.target.value))}
          className={`${styles.numberInput}${error ? ` ${styles.invalid}` : ''}`}
          title="Seite A (cm) — Breite, oben in der Ergebnis-Vorschau beschriftet"
          aria-label="Seite A (cm)"
          disabled={locked}
        />
        <span className={styles.times}>×</span>
        <span className={styles.dimLabel} aria-hidden="true">B</span>
        <input
          type="number"
          inputMode="decimal"
          min={0}
          step={1}
          value={Number.isFinite(h) ? h : ''}
          onChange={(e) => handleHeightChange(Number(e.target.value))}
          className={`${styles.numberInput}${error ? ` ${styles.invalid}` : ''}`}
          title="Seite B (cm) — Höhe, links in der Ergebnis-Vorschau beschriftet"
          aria-label="Seite B (cm)"
          disabled={locked}
        />
        <label className={styles.aspectLock} title="Seitenverhältnis koppeln">
          <input
            type="checkbox"
            checked={aspectLock}
            onChange={(e) => handleLockToggle(e.target.checked)}
            disabled={locked}
          />
          🔒
        </label>
      </div>
      {isEmpty ? (
        <p className={styles.subHint}>
          Bitte die gewünschten Zielmaße eingeben (Breite&nbsp;×&nbsp;Höhe in
          cm).
        </p>
      ) : (
        error !== null && <p className={styles.errorText}>{error.message}</p>
      )}
    </div>
  );
}
