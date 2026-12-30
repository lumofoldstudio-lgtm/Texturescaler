// TopBar mit Modus-Umschalter.
//
// Tab-Reihe ``Komponieren / Generieren`` für den Mode-Switch. Liest/schreibt ``uiStore.mode``.
//
// ``Kacheln`` ist nun aktiv als dritter Modus. ``Nahtlos Q`` ist als vierter Modus aktiv
// (Quilting-Naht-Variante zu ``Kacheln``). ``Suche`` und ``Batch`` bleiben als disabled
// Placeholder. ``uiStore.active_tab`` bleibt im Code erhalten (Persistence), wird in dieser
// UI-Version aber nicht visualisiert.

import { useUiStore, type AppMode } from '../state/uiStore';

import { HelpHint } from './help/HelpHint';
import styles from './TopBar.module.css';

interface ModeSpec {
  id: AppMode;
  label: string;
  help: string;
}

const MODES: readonly ModeSpec[] = [
  {
    id: 'library',
    label: 'Bibliothek',
    help:
      'Lokale Texturen durchsuchen, vergleichen und an einen Verarbeitungs-Modus übergeben. Quick-Tiling-Vorschau per Hover zeigt, ob ein Sample schon nahtlos kachelt. Prep-Zone begradigt schiefe Holzmaserungen vor dem Senden.',
  },
  // Reihenfolge bewusst ``Kacheln (KI)`` VOR ``Nahtlos (KI)``: Kacheln ist der häufigere
  // Einstieg. ``Kacheln (Q)`` steht bewusst VOR ``Kacheln (KI)``. Beides kein Versehen —
  // nicht ohne Rücksprache zurückdrehen.
  {
    id: 'tilesQ',
    label: 'Kacheln (Q)',
    help:
      'Komponiert ein Kachel-Raster und verschmilzt die Übergänge mittels Quilting anstelle eines KI-Modells. Schneller als „Kacheln (KI)", jedoch weniger geeignet für stark unregelmäßige Muster.',
  },
  {
    id: 'tiles',
    label: 'Kacheln (KI)',
    help:
      'Komponiert ein Raster aus mehreren Quell-Kacheln und schließt die Übergänge zwischen den Kacheln mit dem KI-Modell LaMa. Besonders geeignet für leicht variantenreiche Muster wie Stein oder Putz.',
  },
  {
    id: 'compose',
    label: 'Nahtlos (KI)',
    help:
      'Bereitet eine einzelne Master-Kachel nahtlos auf: Sie wählen den gewünschten Ausschnitt, und das KI-Modell LaMa rekonstruiert die Übergangsränder so, dass sich die Kachel ohne sichtbare Stöße wiederholt. Das Ergebnis ist eine kachelfähige Master-Datei.',
  },
  {
    id: 'generate',
    label: 'Generieren (Q)',
    help:
      'Vergrößert eine Master-Kachel mittels Image-Quilting auf ein frei wählbares Zielmaß (z. B. 240 × 120 cm). Schnell, deterministisch und ohne KI — besonders geeignet für streng repetitive Muster.',
  },
];

interface PlaceholderSpec {
  key: string;
  label: string;
  hint: string;
}

// ``search``-Placeholder wandert in den Library-Modus als Toggle. ``batch`` bleibt als
// TopBar-Placeholder.
const PLACEHOLDERS: readonly PlaceholderSpec[] = [
  { key: 'batch', label: 'Batch', hint: 'Kommt in einer späteren Version' },
];

export function TopBar() {
  const mode = useUiStore((s) => s.mode);
  const setMode = useUiStore((s) => s.setMode);

  return (
    <nav className={styles.bar} aria-label="Modus-Umschalter">
      <span className={styles.brand}>
        <span className={styles.brandTexture}>Texture</span>
        <span className={styles.brandScaler}>Scaler</span>
      </span>
      <ul className={styles.tabs} aria-label="Workflow-Modus">
        {MODES.map((m, idx) => {
          const isActive = m.id === mode;
          // 1-px-Trennstrich zwischen der Library-Säule und den Verarbeitungs-Säulen. Library
          // ist die erste Säule (idx === 0); ab idx === 1 sitzt der Divider links der Säule.
          const showDivider = idx === 1;
          return (
            <li key={m.id} className={styles.tabItem}>
              {showDivider && <span className={styles.divider} aria-hidden="true" />}
              <button
                type="button"
                aria-current={isActive ? 'page' : undefined}
                className={`${styles.tab} ${isActive ? styles.tabActive : ''}`}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
              <HelpHint title={m.label} ariaLabel={`Hilfe zu ${m.label}`} compact>
                {m.help}
              </HelpHint>
            </li>
          );
        })}
      </ul>
      <ul className={styles.tabs} aria-label="Geplante Modi">
        {PLACEHOLDERS.map((p) => (
          <li key={p.key}>
            <button
              type="button"
              disabled
              title={p.hint}
              className={styles.tab}
            >
              {p.label}
            </button>
          </li>
        ))}
      </ul>
    </nav>
  );
}
