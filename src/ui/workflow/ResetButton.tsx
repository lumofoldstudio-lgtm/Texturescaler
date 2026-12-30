// Reset-Button ("Neu starten").
//
// Trivialer Wrapper — wird vom WorkflowPanel in den Final-States (``done``, ``cancelled``,
// ``error``) gerendert.

import { HelpHint } from '../help/HelpHint';
import styles from './ResetButton.module.css';

export interface ResetButtonProps {
  onClick: () => void;
}

export function ResetButton({ onClick }: ResetButtonProps) {
  return (
    <span className={styles.row}>
      <button
        type="button"
        onClick={onClick}
        className={styles.button}
        title="Pipeline-State zurücksetzen, neue Generierung vorbereiten"
      >
        Neu starten
      </button>
      <HelpHint title="Neu starten" placement="top">
        Setzt den Bearbeitungszustand zurück: Das letzte Ergebnis wird
        ausgeblendet und die Schaltfläche „Generieren" steht wieder
        zur Verfügung. Die geladene Quelldatei und Ihre Parameter
        bleiben unverändert erhalten.
      </HelpHint>
    </span>
  );
}
