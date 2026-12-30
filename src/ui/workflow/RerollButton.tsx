// Reroll-Button.
//
// Erscheint im ``pipeline.kind === 'done'``-Zweig zusätzlich zu ``<ResetButton/>``. Klick erzeugt
// einen neuen Seed, startet einen neuen Job (Reroll-Sub-State), die alte Done-Preview bleibt
// sichtbar bis der neue Job ``done`` meldet.
//
// Disabled-Logik wird selbst aus dem ``jobStore`` gelesen — sobald
// ``reroll.kind !== 'idle'`` läuft schon ein Reroll, ein zweiter
// Klick würde den Sub-State durcheinanderbringen.

import { useJobStore } from '../../state/jobStore';

import { HelpHint } from '../help/HelpHint';
import styles from './RerollButton.module.css';

export interface RerollButtonProps {
  onClick: () => void;
}

export function RerollButton({ onClick }: RerollButtonProps) {
  const isRerolling = useJobStore((s) => s.reroll.kind !== 'idle');

  return (
    <span className={styles.row}>
      <button
        type="button"
        onClick={onClick}
        disabled={isRerolling}
        className={styles.button}
        title={
          isRerolling
            ? 'Würfeln läuft bereits …'
            : 'Neuer Seed, gleiche Parameter — laufendes Ergebnis bleibt bis zum nächsten Done sichtbar'
        }
      >
        Würfeln
      </button>
      <HelpHint title="Würfeln" placement="top">
        Startet einen neuen Durchlauf mit dem gleichen Quellbild und
        den gleichen Parametern, jedoch mit einem neu erzeugten Seed.
        Auf diese Weise erhalten Sie eine alternative Zufallsvariante.
        Das vorherige Ergebnis bleibt sichtbar, bis der neue Durchlauf
        abgeschlossen ist.
      </HelpHint>
    </span>
  );
}
