// Wizard-Stepper für den Kacheln-(KI)-Modus.
//
// Drei Schritte: Zuschnitt → Kacheln → Vorschau. Jeder Step ist ein Button;
// der aktive Step ist hervorgehoben, deaktivierte Steps sind ausgegraut
// (Schritt 3 ist nur erreichbar, sobald eine Komposition existiert).
//
// Import-Regel: ``ui → state, ui``.

import {
  useTilesCurrentComposition,
  useTilesSample,
  useTilesSetStep,
  useTilesStep,
  type TilesStep,
} from '../../state/tilesStore';

import styles from './TilesStepper.module.css';

interface StepSpec {
  id: TilesStep;
  index: number;
  label: string;
}

const STEPS: readonly StepSpec[] = [
  { id: 'crop', index: 1, label: 'Zuschnitt' },
  { id: 'grid', index: 2, label: 'Kacheln' },
  { id: 'preview', index: 3, label: 'Vorschau' },
];

export function TilesStepper() {
  const step = useTilesStep();
  const setStep = useTilesSetStep();
  const sample = useTilesSample();
  const composition = useTilesCurrentComposition();

  const isEnabled = (id: TilesStep): boolean => {
    if (id === 'crop') return true;
    if (id === 'grid') return sample !== null;
    return composition !== null;
  };

  return (
    <nav className={styles.stepper} aria-label="Kacheln-Wizard">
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
