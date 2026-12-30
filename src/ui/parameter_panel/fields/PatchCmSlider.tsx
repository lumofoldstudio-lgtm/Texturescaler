// Quilting-Patch-Kantenlänge.
//
// Bereich 3.0–12.0 cm, Schritt 0.5. Lokaler State während des Ziehens (gleiche Begründung wie
// VariationSlider).

import { useEffect, useState } from 'react';

import { useInputStore } from '../../../state/inputStore';
import { useFormLocked } from '../../../state/jobStore';
import { MAX_PATCH_CM, MIN_PATCH_CM, validatePatchCm } from '../../../lib/validation';
import { HelpHint } from '../../help/HelpHint';
import styles from '../ParameterPanel.module.css';

export function PatchCmSlider() {
  const storeValue = useInputStore((s) => s.patch_cm);
  const setStoreValue = useInputStore((s) => s.setPatchCm);
  const locked = useFormLocked();
  const [localValue, setLocalValue] = useState(storeValue);

  useEffect(() => {
    setLocalValue(storeValue);
  }, [storeValue]);

  const error = validatePatchCm(localValue);

  const commit = () => {
    if (localValue !== storeValue) setStoreValue(localValue);
  };

  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <label className={styles.label} htmlFor="patch_cm">
          Patch-Größe (cm):{' '}
          <span style={{ fontVariantNumeric: 'tabular-nums' }}>{localValue.toFixed(1)}</span>
        </label>
        <HelpHint title="Patch-Größe (cm)">
          Bestimmt die Größe der Bausteine, aus denen die neue Textur
          zusammengesetzt wird — gemessen in der tatsächlichen
          Materialgröße. Kleinere Patches (3–5&nbsp;cm) erzeugen
          feinere und lebendigere Übergänge, während größere Patches
          (8–12&nbsp;cm) markante Muster wie Astlöcher oder größere
          Steine zuverlässiger bewahren.
        </HelpHint>
      </div>
      <input
        id="patch_cm"
        type="range"
        min={MIN_PATCH_CM}
        max={MAX_PATCH_CM}
        step={0.5}
        value={localValue}
        onChange={(e) => setLocalValue(Number(e.target.value))}
        onMouseUp={commit}
        onTouchEnd={commit}
        onBlur={commit}
        className={styles.slider}
        title={`Kantenlänge eines Quilt-Patches in cm (${MIN_PATCH_CM}–${MAX_PATCH_CM})`}
        disabled={locked}
      />
      {error !== null && <p className={styles.errorText}>{error.message}</p>}
    </div>
  );
}
