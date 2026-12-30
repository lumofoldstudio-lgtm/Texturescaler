// Subheader — schmale Leiste zwischen TopBar und Main mit animiertem
// Mode-Piktogramm + Titel + Kurzbeschreibung. Liest den aktiven Modus
// aus dem ``uiStore`` und mappt auf eine Pikto-Identität.
//
// "Du bist hier"-Anker für den User: das Pikto wechselt und animiert
// beim Modus-Wechsel, der Titel ist größer als der TopBar-Tab und
// die Beschreibung gibt dem User einen Zwei-Satz-Kontext, was dieser
// Modus tut.
//
// Import-Regel: ``ui → state, ui``.

import { useUiStore, type AppMode } from '../state/uiStore';

import { ModePikto, type PiktoMode, type PiktoVariant } from './pictograms/Pictograms';
import styles from './Subheader.module.css';

interface ModeMeta {
  label: string;
  desc: string;
  // Verarbeitungs-Modi rendern ein animiertes SVG über ``pikto`` +
  // ``variant``. ``library`` ist die Ausnahme: ein statischer Unicode-
  // Glyph (``glyph`` hat im Render Vorrang). Genau einer von beiden ist
  // gesetzt.
  pikto?: PiktoMode;
  variant?: PiktoVariant;
  glyph?: string;
}

// Die ``label``-Werte stehen auch in ``TopBar.tsx``.
const MODE_META: Record<AppMode, ModeMeta> = {
  // Das ``glyph``-Feld + der Render-Zweig bleiben erhalten (kein Modus nutzt ihn mehr, schadet
  // aber nicht).
  library:  {
    label: 'Bibliothek',
    desc:  'Lokale Texturen durchsuchen, vergleichen und an einen Modus übergeben',
    pikto: 'library',
    variant: 'a',
  },
  compose:  {
    label: 'Nahtlos (KI)',
    desc:  'Eine Master-Kachel nahtlos machen — Crop + LaMa-Filler',
    pikto: 'seamless',
    variant: 'c',
  },
  tiles:    {
    label: 'Kacheln (KI)',
    desc:  'Kachel-Raster mit LaMa-Naht-Inpainting komponieren',
    pikto: 'tile',
    variant: 'a',
  },
  generate: {
    label: 'Generieren (Q)',
    desc:  'Master-Kachel per Image-Quilting auf Zielmaße skalieren',
    pikto: 'quilting',
    variant: 'a',
  },
  tilesQ:   {
    label: 'Kacheln (Q)',
    desc:  'Kachel-Raster mit Quilting-Nahtschluss komponieren',
    pikto: 'tile',
    variant: 'a',
  },
};

export function Subheader() {
  const mode = useUiStore((s) => s.mode);
  const meta = MODE_META[mode];

  return (
    // ``role="status"`` + ``aria-live="polite"``: beim Modus-Wechsel
    // kündigt der Screenreader Titel + Beschreibung an, ohne den
    // User zu unterbrechen.
    <div className={styles.subheader} role="status" aria-live="polite">
      <span className={styles.pikto} aria-hidden="true">
        {meta.glyph !== undefined ? (
          <span className={styles.glyph}>{meta.glyph}</span>
        ) : (
          <ModePikto mode={meta.pikto!} variant={meta.variant!} />
        )}
      </span>
      <div className={styles.text}>
        <span className={styles.title}>{meta.label}</span>
        <span className={styles.desc}>{meta.desc}</span>
      </div>
    </div>
  );
}
