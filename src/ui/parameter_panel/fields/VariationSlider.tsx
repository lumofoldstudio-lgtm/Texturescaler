// Variation-Slider mit lokalem State.
//
// Range-Slider feuert pro Pixel ein onChange. Würden wir das
// direkt in den Store schreiben, re-rendert jedes Komponenten-Frame
// alle Slider-Selector-Subscriber (inkl. VariationSlider selbst und
// dem Hint daneben). Lösung: lokaler State während des Ziehens,
// Store-Schreibung erst auf ``onMouseUp``/``onTouchEnd``/Blur.

import { useEffect, useState } from 'react';

import { useInputStore } from '../../../state/inputStore';
import { useFormLocked } from '../../../state/jobStore';
import { variationToParams } from '../../../lib/quality_mapping';
import { HelpHint } from '../../help/HelpHint';
import styles from '../ParameterPanel.module.css';

export function VariationSlider() {
  const storeValue = useInputStore((s) => s.variation);
  const setStoreValue = useInputStore((s) => s.setVariation);
  const locked = useFormLocked();
  const [localValue, setLocalValue] = useState(storeValue);

  // Synchronisiere lokal nach Store-Änderungen aus anderen Quellen
  // (z.B. Reset-Button). Solange der User selbst zieht, ist
  // storeValue == localValue, also kein Konflikt.
  useEffect(() => {
    setLocalValue(storeValue);
  }, [storeValue]);

  const { tolerance, num_candidates } = variationToParams(localValue);

  const commit = () => {
    if (localValue !== storeValue) setStoreValue(localValue);
  };

  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <label className={styles.label} htmlFor="variation">
          Variation: <span style={{ fontVariantNumeric: 'tabular-nums' }}>{localValue}</span>
        </label>
        <HelpHint title="Variation">
          Steuert, wie streng die Musterstücke ausgewählt werden. Bei
          niedrigen Werten (0–20) werden vorrangig sehr ähnliche
          Stücke verwendet — das Ergebnis wirkt gleichmäßig und
          geordnet. Bei hohen Werten (80–100) steht eine größere
          Auswahl je Stück zur Verfügung — das Ergebnis wirkt
          abwechslungsreicher, kann jedoch unruhiger erscheinen.
        </HelpHint>
      </div>
      <input
        id="variation"
        type="range"
        min={0}
        max={100}
        step={1}
        value={localValue}
        onChange={(e) => setLocalValue(Number(e.target.value))}
        onMouseUp={commit}
        onTouchEnd={commit}
        onBlur={commit}
        className={styles.slider}
        title="0 = streng, 100 = maximal vielfältig"
        disabled={locked}
      />
      <p className={styles.helper}>
        Patch-Toleranz {tolerance.toFixed(2)} · {num_candidates} Kandidaten
      </p>
    </div>
  );
}
