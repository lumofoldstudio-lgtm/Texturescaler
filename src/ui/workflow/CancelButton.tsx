// Cancel-Button.
//
// Liest selbst aus dem ``jobStore``: im ``cancelling``-Zustand wird der Button disabled
// (Doppelklick verhindern). WorkflowPanel mountet die Komponente nur in
// ``running``/``cancelling``-Branches, das Disabled-Verhalten lebt aber lokal — damit der Button
// auch in Test-Renders korrekt reagiert.

import { useJobStore } from '../../state/jobStore';

import { HelpHint } from '../help/HelpHint';
import styles from './CancelButton.module.css';

export interface CancelButtonProps {
  onClick: () => void;
}

export function CancelButton({ onClick }: CancelButtonProps) {
  const isCancelling = useJobStore((s) => s.pipeline.kind === 'cancelling');

  return (
    <span className={styles.row}>
      <button
        type="button"
        onClick={onClick}
        disabled={isCancelling}
        className={styles.button}
        title={isCancelling ? 'Abbruch läuft bereits …' : 'Laufenden Job abbrechen'}
      >
        Abbrechen
      </button>
      <HelpHint title="Abbrechen" placement="top">
        Bricht den laufenden Vorgang ab. Das Zwischenergebnis wird
        verworfen. Anschließend können Sie neue Parameter festlegen
        und die Verarbeitung über „Generieren" erneut starten.
      </HelpHint>
    </span>
  );
}
