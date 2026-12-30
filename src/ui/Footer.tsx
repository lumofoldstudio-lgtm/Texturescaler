// Footer mit Backend-Health-Indikator.
//
// Reine Anzeige-Komponente: AppShell besitzt den Health-State. Footer rendert nur die Status-Pille
// rechts unten; der linke Slot ist Platzhalter für den Job-Fortschritt.

import styles from './Footer.module.css';

export type HealthStatus =
  | { kind: 'loading' }
  | { kind: 'ok'; version: string }
  | {
      kind: 'error';
      stage: 'tauri-detect' | 'invoke-port' | 'fetch' | 'parse';
      message: string;
      tauri: boolean;
      port?: number;
      url?: string;
    };

interface FooterProps {
  health: HealthStatus;
}

export function Footer({ health }: FooterProps) {
  return (
    <footer className={styles.bar}>
      <div className={styles.left}>
      </div>
      <div className={styles.right}>
        {health.kind === 'loading' && (
          <span className={`${styles.pill} ${styles.loading}`} title="Verbinde mit Backend …">
            <span className={styles.dot} aria-hidden /> Verbinde …
          </span>
        )}
        {health.kind === 'ok' && (
          <span
            className={`${styles.pill} ${styles.ok}`}
            title={`Backend bereit (v${health.version})`}
          >
            <span className={styles.dot} aria-hidden /> Backend v{health.version}
          </span>
        )}
        {health.kind === 'error' && (
          <span
            className={`${styles.pill} ${styles.error}`}
            title={`Backend-Fehler (${health.stage}): ${health.message}`}
          >
            <span className={styles.dot} aria-hidden /> Backend offline ({health.stage})
          </span>
        )}
      </div>
    </footer>
  );
}
