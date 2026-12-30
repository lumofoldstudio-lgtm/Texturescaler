// Wizard-Stepper für den Nahtlos-(KI)-Composer-Modus.
//
// Zwei Schritte: Zuschnitt → Vorschau. Jeder Step ist ein Button; der
// aktive Step ist hervorgehoben, ``'preview'`` ist deaktiviert solange
// noch kein Master generiert wurde (analog Kacheln-(KI)-Stepper).
//
// Import-Regel: ``ui → state, ui``.

import {
  useComposerCurrentMaster,
  useComposerSetStep,
  useComposerStep,
  type ComposerStep,
} from '../../state/composerStore';

import styles from './ComposerStepper.module.css';

interface StepSpec {
  id: ComposerStep;
  index: number;
  label: string;
}

const STEPS: readonly StepSpec[] = [
  { id: 'crop', index: 1, label: 'Zuschnitt' },
  { id: 'preview', index: 2, label: 'Vorschau' },
];

export function ComposerStepper() {
  const step = useComposerStep();
  const setStep = useComposerSetStep();
  const master = useComposerCurrentMaster();

  const isEnabled = (id: ComposerStep): boolean => {
    if (id === 'crop') return true;
    return master !== null;
  };

  return (
    <nav className={styles.stepper} aria-label="Nahtlos-Wizard">
      {STEPS.map((spec, idx) => {
        const active = step === spec.id;
        const enabled = isEnabled(spec.id);
        const className = [
          styles.step,
          active ? styles.stepActive : '',
          !enabled ? styles.stepDisabled : '',
        ]
          .filter(Boolean)
          .join(' ');
        return (
          <div key={spec.id} className={styles.row}>
            <button
              type="button"
              className={className}
              onClick={() => {
                if (enabled) setStep(spec.id);
              }}
              disabled={!enabled}
              aria-current={active ? 'step' : undefined}
              title={
                enabled
                  ? `Zu Schritt ${spec.index}: ${spec.label}`
                  : 'Noch keine Master-Kachel komponiert'
              }
            >
              <span className={styles.idx}>{spec.index}</span>
              <span className={styles.label}>{spec.label}</span>
            </button>
            {idx < STEPS.length - 1 && (
              <span className={styles.arrow} aria-hidden="true">
                →
              </span>
            )}
          </div>
        );
      })}
    </nav>
  );
}
