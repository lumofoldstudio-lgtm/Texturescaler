// Container für den Generieren-Workflow.
//
// Ersetzt die Inline-JSX-Branches aus dem heutigen AppShell. Liest
// ``pipeline.kind``/``message``/``jobId`` aus dem ``jobStore`` und mountet je nach Variante die
// passenden Sub-Komponenten:
//
//   idle → GenerateButton starting → ProgressBar (indeterminate) running → ProgressBar +
//   CancelButton cancelling → ProgressBar (Cancel disabled) done → ResetButton + RerollButton
//   (Pfad) cancelled → "Job ... abgebrochen" + ResetButton error → "Pipeline-Fehler" + message +
//   ResetButton
//
// Reroll-Sub-State: zusätzlich zum ``done``-Render blendet das Panel im Reroll-Lauf eine zweite
// ProgressBar (``source='reroll'``) und einen Reroll-Cancel-Button ein, ohne den Haupt-State zu
// verlassen. Reroll-Fehler bekommen einen eigenen Fehler-Text unter dem Done-Block.

import { useJobStore } from '../../state/jobStore';

import { CancelButton } from './CancelButton';
import { GenerateButton } from './GenerateButton';
import { ProgressBar } from './ProgressBar';
import { ResetButton } from './ResetButton';
import { RerollButton } from './RerollButton';
import styles from './WorkflowPanel.module.css';

export interface WorkflowPanelProps {
  onGenerate: () => void;
  onCancel: () => void;
  onReset: () => void;
  onReroll: () => void;
  onRerollCancel: () => void;
  healthOk: boolean;
  formValid: boolean;
  sourceFile: File | null;
  /** Sichtbarkeit des Reroll-Buttons. Default ``true`` (Generate-Modus). Im Compose-Modus übergibt
   * AppShell ``false`` (kein Reroll-Pfad im Composer-Workflow). */
  showReroll?: boolean;
}

export function WorkflowPanel({
  onGenerate,
  onCancel,
  onReset,
  onReroll,
  onRerollCancel,
  healthOk,
  formValid,
  sourceFile,
  showReroll = true,
}: WorkflowPanelProps) {
  const pipeline = useJobStore((s) => s.pipeline);
  const reroll = useJobStore((s) => s.reroll);

  if (pipeline.kind === 'idle') {
    return (
      <div className={styles.panel}>
        <GenerateButton
          onClick={onGenerate}
          healthOk={healthOk}
          formValid={formValid}
          sourceFile={sourceFile}
        />
      </div>
    );
  }

  if (pipeline.kind === 'starting') {
    return (
      <div className={styles.panel}>
        <ProgressBar />
      </div>
    );
  }

  if (pipeline.kind === 'running') {
    return (
      <div className={styles.panel}>
        <ProgressBar />
        <CancelButton onClick={onCancel} />
      </div>
    );
  }

  if (pipeline.kind === 'cancelling') {
    return (
      <div className={styles.panel}>
        <ProgressBar />
        <CancelButton onClick={onCancel} />
      </div>
    );
  }

  if (pipeline.kind === 'done') {
    const rerollActive = reroll.kind === 'starting' || reroll.kind === 'running';
    return (
      <div className={styles.panel}>
        <p className={styles.statusOk}>
          ✓ Job <code>{pipeline.jobId.slice(0, 8)}</code> fertig
        </p>
        <div className={styles.buttonRow}>
          <ResetButton onClick={onReset} />
          {showReroll && <RerollButton onClick={onReroll} />}
        </div>
        {showReroll && rerollActive && (
          <>
            <ProgressBar source="reroll" />
            <button
              type="button"
              onClick={onRerollCancel}
              className={styles.rerollCancelButton}
              title="Laufendes Würfeln abbrechen (alte Vorschau bleibt sichtbar)"
            >
              Würfeln abbrechen
            </button>
          </>
        )}
        {showReroll && reroll.kind === 'error' && (
          <p className={styles.message}>Fehler beim Würfeln: {reroll.message}</p>
        )}
      </div>
    );
  }

  if (pipeline.kind === 'cancelled') {
    return (
      <div className={styles.panel}>
        <p className={styles.statusError}>
          ⊗ Job <code>{pipeline.jobId.slice(0, 8)}</code> abgebrochen
        </p>
        <ResetButton onClick={onReset} />
      </div>
    );
  }

  // error
  return (
    <div className={styles.panel}>
      <p className={styles.statusError}>✗ Pipeline-Fehler</p>
      <p className={styles.message}>{pipeline.message}</p>
      {pipeline.jobId !== null && (
        <p className={styles.message}>
          Job: <code>{pipeline.jobId.slice(0, 8)}</code>
        </p>
      )}
      <ResetButton onClick={onReset} />
    </div>
  );
}
