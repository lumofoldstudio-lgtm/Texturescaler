// Parameter-Panel-Container.
//
// Ordnet die Sub-Komponenten an. Form-Validierung lebt in den
// Sub-Komponenten (jedes Feld zeigt seinen eigenen Inline-Fehler),
// der Aggregat-Status für den Submit-Knopf wird über den Hook
// ``useFormValid`` (unten) aus dem inputStore abgeleitet.
//
// **** ``SourceCmField`` ist zurück — die Material-Maße werden wieder direkt im Generieren-Modus
// eingegeben (Direct-Drop-Pfad). Der kurzzeitige Read-Only-``MasterCmHint`` entfällt gemeinsam
// mit dem Composer-Adopt-Pfad.

import { useInputStore } from '../../state/inputStore';
import { isFormValid, validateForm } from '../../lib/validation';

import { D4ToggleField } from './fields/D4ToggleField';
import { PatchCmSlider } from './fields/PatchCmSlider';
import { SeedField } from './fields/SeedField';
import { SourceCmField } from './fields/SourceCmField';
import { TargetCmField } from './fields/TargetCmField';
import { VariationSlider } from './fields/VariationSlider';
import styles from './ParameterPanel.module.css';

/** Aggregierter Form-Valid-Status. AppShell liest den Wert für
 * den ``disabled``-Zustand des Submit-Knopfes.
 *
 * Pro Feld ein einzelner Selector — sonst würde der Hook ein neues
 * Objekt pro Render zurückliefern und Zustand triggert auf
 * Object.is-Vergleich einen Re-Render bei jedem Store-Tick. */
export function useFormValid(): boolean {
  const target_cm = useInputStore((s) => s.target_cm);
  const source_cm = useInputStore((s) => s.source_cm);
  const seed = useInputStore((s) => s.seed);
  const patch_cm = useInputStore((s) => s.patch_cm);
  return isFormValid(
    validateForm({ target_cm, source_cm, seed, patch_cm }),
  );
}

export function ParameterPanel() {
  return (
    <div className={styles.panel}>
      <SourceCmField />
      <TargetCmField />
      <VariationSlider />
      <PatchCmSlider />
      <SeedField />
      <D4ToggleField />
    </div>
  );
}
