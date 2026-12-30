// Wizard-Stepper für den Kacheln-(Q)-Modus.
//
// 1:1-Spiegel von ``TilesStepper`` (KI-Seite), nur auf die Q-Hooks umgehängt und mit eigenem
// Aria-Label. Drei Schritte: Zuschnitt → Kacheln → Vorschau. Jeder Step ist ein Button; der aktive
// Step ist hervorgehoben, deaktivierte Steps sind ausgegraut (Schritt 2 ist erst erreichbar,
// sobald ein Sample existiert, Schritt 3 erst, sobald eine Komposition existiert).
//
// Import-Regel: ``ui → state, ui``.

import {
  useTilesQCurrentComposition,
  useTilesQSample,
  useTilesQSetStep,
  useTilesQStep,
  type TilesQStep,
} from '../../state/tilesQStore';

import styles from './TilesQStepper.module.css';

interface StepSpec {
  id: TilesQStep;
  index: number;
  label: string;
}

const STEPS: readonly StepSpec[] = [
  { id: 'crop', index: 1, label: 'Zuschnitt' },
  { id: 'grid', index: 2, label: 'Kacheln' },
  { id: 'preview', index: 3, label: 'Vorschau' },
];

export function TilesQStepper() {
  const step = useTilesQStep();
  const setStep = useTilesQSetStep();
  const sample = useTilesQSample();
  const composition = useTilesQCurrentComposition();

  const isEnabled = (id: TilesQStep): boolean => {
    if (id === 'crop') return true;
    if (id === 'grid') return sample !== null;
    return composition !== null;
  };

  return (
    <nav className={styles.stepper} aria-label="Kacheln-Q-Wizard">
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
                  : spec.id === 'grid'
                    ? 'Sample-Foto fehlt'
                    : 'Noch kein Komposit erstellt'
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
