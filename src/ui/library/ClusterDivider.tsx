// Cluster-Bandtrenner im Duplikat-Sortier-Modus.
//
// Volle Grid-Breite, exakt ``ROW_HEIGHT`` px hoch — gleich wie eine
// Member-Reihe, damit ``computeVisibleWindow`` weiter mit konstanter
// Reihenhöhe rechnen kann. Inhalt: Header-Text aus dem
// ``flattenClustersToRows``-Adapter (``Cluster N: M Treffer`` oder
// ``Singletons: N``) plus dünne 1-px-Trennlinie oben.
//
// Pure Präsentations-Komponente.

import styles from './LibraryPanel.module.css';

interface ClusterDividerProps {
  label: string;
  /** ``-1`` markiert die Singleton-Sektion (Konvention aus ``flattenClustersToRows``). Wird via
   * ``data-cluster-id``-Attribut weitergegeben — für Tests und potenzielle Hover-Tooltips. */
  clusterId: number;
}

export function ClusterDivider({ label, clusterId }: ClusterDividerProps) {
  return (
    <div
      className={styles.clusterDivider}
      role="heading"
      aria-level={3}
      data-cluster-id={clusterId}
    >
      <span className={styles.clusterDividerLabel}>{label}</span>
    </div>
  );
}
