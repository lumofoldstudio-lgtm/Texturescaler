// Seed-Anzeige + Würfel-Button.
//
// Bewusst kein Number-Input für den Seed — User soll
// Reproduzierbarkeit über "gleiches Bild + gleicher Würfelwurf"
// erleben, nicht über manuelles Tippen.

import { useInputStore } from '../../../state/inputStore';
import { useFormLocked } from '../../../state/jobStore';
import { validateSeed } from '../../../lib/validation';
import { HelpHint } from '../../help/HelpHint';
import styles from '../ParameterPanel.module.css';

const SEED_MAX = 2 ** 31; // exclusive — Math.random() liefert [0, 1).

export function SeedField() {
  const seed = useInputStore((s) => s.seed);
  const setSeed = useInputStore((s) => s.setSeed);
  const locked = useFormLocked();
  const error = validateSeed(seed);

  const handleRoll = () => {
    setSeed(Math.floor(Math.random() * SEED_MAX));
  };

  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <label className={styles.label}>Seed</label>
        <HelpHint title="Seed">
          Eine Zufallszahl, die für eine durchgängig deterministische
          Verarbeitung sorgt: Dieselbe Quelldatei mit identischem Seed
          und gleichen Parametern liefert ein bit-genau identisches
          Ergebnis. Über die nebenstehende Würfel-Schaltfläche
          erzeugen Sie einen neuen Seed und erhalten so eine
          alternative Variante.
        </HelpHint>
      </div>
      <div className={styles.row}>
        <span className={styles.readonlyValue} title="Aktueller Determinismus-Seed">
          {seed}
        </span>
        <button
          type="button"
          onClick={handleRoll}
          className={styles.diceButton}
          title="Neuen Seed würfeln"
          aria-label="Seed neu würfeln"
          disabled={locked}
        >
          🎲
        </button>
      </div>
      {error !== null && <p className={styles.errorText}>{error.message}</p>}
    </div>
  );
}
