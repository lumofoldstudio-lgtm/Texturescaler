// Score-Badge für Such-Treffer und Cluster-Mitglieder.
//
// Kleines Pill-Element oben rechts auf einer Kachel. Zwei Varianten via ``kind``: ``'search'``
// nutzt den Brand-Akzent (orange), ``'cluster'`` den Cluster-Akzent (magenta). Wenn auf einer
// Kachel beide gleichzeitig sichtbar sein sollen, rendert ``ThumbnailCell`` zwei Badges
// übereinander — die Stack-Logik liegt dort, nicht hier.
//
// Pure Präsentations-Komponente: keine Store-Reads, keine Effekte.

import styles from './LibraryPanel.module.css';

interface ScoreBadgeProps {
  /** Quelle: Search-Treffer (Brand-Akzent) oder Cluster-Mitglied (Cluster-Akzent). */
  kind: 'search' | 'cluster';
  /** Score in ``[0, 100]``. Wird auf eine Ganzzahl gerundet. */
  pct: number;
}

export function ScoreBadge({ kind, pct }: ScoreBadgeProps) {
  const className = [
    styles.scoreBadge,
    kind === 'search' ? styles.scoreBadgeSearch : styles.scoreBadgeCluster,
  ].join(' ');
  return (
    <div
      className={className}
      data-testid={`score-badge-${kind}`}
      aria-label={`${kind === 'search' ? 'Such-Treffer' : 'Cluster-Match'}: ${Math.round(pct)} Prozent`}
    >
      {Math.round(pct)} %
    </div>
  );
}
