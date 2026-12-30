// D4-Augmentation-Toggle.
//
// **UI-only-Flag:** Wert wird im inputStore gehalten und persistiert, fließt aber NICHT in den
// ``POST /generate``-Body (siehe ``buildRequest.ts`` + Lint-Test).

import { useInputStore } from '../../../state/inputStore';
import { useFormLocked } from '../../../state/jobStore';
import { HelpHint } from '../../help/HelpHint';
import styles from '../ParameterPanel.module.css';

export function D4ToggleField() {
  const value = useInputStore((s) => s.d4_augmentation);
  const setValue = useInputStore((s) => s.setD4Augmentation);
  const locked = useFormLocked();

  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <label
          className={styles.toggle}
          title="Patch-Kandidaten dürfen rotiert/gespiegelt werden (gut für Stein/Putz, schlecht für Holz/Stoff)"
        >
          <input
            type="checkbox"
            checked={value}
            onChange={(e) => setValue(e.target.checked)}
            disabled={locked}
          />
          <span className={styles.label}>D4-Augmentation (rotieren/spiegeln)</span>
        </label>
        <HelpHint title="D4-Augmentation" placement="top">
          Erlaubt es der Verarbeitung, Musterstücke vor dem
          Zusammensetzen zusätzlich zu drehen und zu spiegeln.
          Empfohlen für richtungslose Muster wie Stein, Putz oder
          Sand. Bei klar gerichteten Mustern wie Holzmaserung oder
          Stoff sollte diese Option deaktiviert bleiben.
        </HelpHint>
      </div>
      <p className={styles.subHint}>
        Diese Option hat noch keine Wirkung. Sie ist für eine spätere Version vorgesehen.
      </p>
    </div>
  );
}
