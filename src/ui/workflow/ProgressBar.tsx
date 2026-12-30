// Fortschritts-Balken mit HTML5-``<progress>``. ``source``-Prop: dieselbe Komponente bedient
// sowohl den Haupt-Lifecycle (``pipeline``) als auch den Reroll-Sub-State (``reroll``). Beide
// Sub-Unions haben die gleichen Varianten-Präfixe (``starting``/``running``), nur ``cancelling``
// und ``done``/``cancelled``/``error``-Endzustaende unterscheiden sich.
//
// Liest die passende Discriminated Union direkt aus dem ``jobStore``.
// Drei Render-Pfade, je nach ``kind``:
//
//   starting   → indeterminate <progress> (kein value-Attribut),
//                 Text "Job wird gestartet …" bzw.
//                 "Reroll wird gestartet …"
//   running    → determinate <progress value={current} max={total}>,
//                 Text "Job {jobId.slice(0,8)} — {phase}: {current} / {total}"
//   cancelling → indeterminate <progress>, Text
//                 "Job {jobId.slice(0,8)} — Abbruch läuft …"
//                 (nur im Haupt-State — der Reroll-Sub-State hat
//                 keinen 'cancelling'-Zwischenschritt, der Cancel-
//                 Frame schwappt direkt auf rerollCancel → idle.)
//
// Alle anderen ``kind``-Werte liefern ``null``.
//
// A11y: ``<output role="status" aria-live="polite">`` lässt
// Screen-Reader Phase-Wechsel ankündigen.

import { useJobStore } from '../../state/jobStore';

import styles from './ProgressBar.module.css';

export type ProgressSource = 'main' | 'reroll';

export interface ProgressBarProps {
  /** Default ``'main'`` — alte Aufrufer müssen nichts ändern. */
  source?: ProgressSource;
}

export function ProgressBar({ source = 'main' }: ProgressBarProps = {}) {
  const status = useJobStore((s) => (source === 'main' ? s.pipeline : s.reroll));
  const startingLabel = source === 'main' ? 'Job wird gestartet …' : 'Würfeln wird gestartet …';

  if (status.kind === 'starting') {
    return (
      <div className={styles.bar}>
        <output role="status" aria-live="polite" className={styles.output}>
          {startingLabel}
        </output>
        <progress className={styles.progress} />
      </div>
    );
  }

  if (status.kind === 'running') {
    return (
      <div className={styles.bar}>
        <output role="status" aria-live="polite" className={styles.output}>
          Job <code>{status.jobId.slice(0, 8)}</code> — {status.phase}:{' '}
          {status.current} / {status.total}
        </output>
        <progress
          className={styles.progress}
          value={status.current}
          max={status.total}
        />
      </div>
    );
  }

  if (status.kind === 'cancelling') {
    return (
      <div className={styles.bar}>
        <output role="status" aria-live="polite" className={styles.output}>
          Job <code>{status.jobId.slice(0, 8)}</code> — Abbruch läuft …
        </output>
        <progress className={styles.progress} />
      </div>
    );
  }

  return null;
}
