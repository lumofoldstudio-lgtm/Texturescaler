// Material-cm-Eingabe für die Source-Kachel.
//
// Mit der Direct-Drop-Rückkehr in Generieren gibt der User die Material-Maße der geladenen
// Source-Datei selbst ein. Tupel ``(w, h)`` — analog ``TargetCmField`` und der
// MasterCmField-Vorlage — weil Source-Fotos i. d. R. nicht quadratisch sind (60×40-cm-Fliese,
// Brett-Scan). Die Achsen-Beschriftungen ``a`` (oben) / ``b`` (links) spiegeln die
// SourcePreview-Markierung, damit der User die Inputs visuell zuordnen kann.
//
// Bounds 1:1 aus ``validation.ts`` (gespiegelt von
// ``backend/api/schemas/compose.MIN_SOURCE_CM/MAX_SOURCE_CM``).

import { useInputStore } from '../../../state/inputStore';
import { useFormLocked } from '../../../state/jobStore';
import { MAX_SOURCE_CM, MIN_SOURCE_CM, validateSourceCm } from '../../../lib/validation';
import { HelpHint } from '../../help/HelpHint';
import styles from '../ParameterPanel.module.css';

export function SourceCmField() {
  const source_cm = useInputStore((s) => s.source_cm);
  const setSourceCm = useInputStore((s) => s.setSourceCm);
  const locked = useFormLocked();
  const error = validateSourceCm(source_cm);
  const [w, h] = source_cm;
  // Frisch geladene Textur kommt mit leeren Maßen (NaN). Dann zeigen wir einen neutralen Hinweis
  // statt des roten „muss eine Zahl sein"-Fehlers; der greift erst, wenn der User wirklich
  // ungültig eingibt.
  const isEmpty = !Number.isFinite(w) && !Number.isFinite(h);

  return (
    <div className={styles.field}>
      <div className={styles.labelRow}>
        <label className={styles.label} htmlFor="source_cm_w">
          Quell-Textur (cm)
        </label>
        <HelpHint title="Quell-Textur (cm)">
          Geben Sie hier an, wie groß das reale Material in Ihrer
          Quelldatei ist — beispielsweise „60 × 40" für den Scan eines
          60 × 40&nbsp;cm großen Brettes. Anhand dieses Maßstabs
          ermittelt die Anwendung, in welchem Verhältnis das Muster
          skaliert werden muss, um die gewünschte Zielgröße zu
          erreichen.
        </HelpHint>
      </div>
      <div className={styles.row}>
        <span className={styles.dimLabel} aria-hidden="true">a</span>
        <input
          id="source_cm_w"
          type="number"
          inputMode="decimal"
          min={MIN_SOURCE_CM}
          max={MAX_SOURCE_CM}
          step={0.5}
          value={Number.isFinite(w) ? w : ''}
          onChange={(e) => setSourceCm([Number(e.target.value), h])}
          className={`${styles.numberInput}${error ? ` ${styles.invalid}` : ''}`}
          title="Seite a (cm) — Breite der Quell-Textur, oben in der Vorschau beschriftet"
          aria-label="Seite a (cm)"
          disabled={locked}
        />
        <span className={styles.times}>×</span>
        <span className={styles.dimLabel} aria-hidden="true">b</span>
        <input
          type="number"
          inputMode="decimal"
          min={MIN_SOURCE_CM}
          max={MAX_SOURCE_CM}
          step={0.5}
          value={Number.isFinite(h) ? h : ''}
          onChange={(e) => setSourceCm([w, Number(e.target.value)])}
          className={`${styles.numberInput}${error ? ` ${styles.invalid}` : ''}`}
          title="Seite b (cm) — Höhe der Quell-Textur, links in der Vorschau beschriftet"
          aria-label="Seite b (cm)"
          disabled={locked}
        />
      </div>
      {isEmpty ? (
        <p className={styles.subHint}>
          Bitte die realen Maße deiner Quell-Textur eingeben (z.&nbsp;B.
          60&nbsp;×&nbsp;40).
        </p>
      ) : (
        error !== null && <p className={styles.errorText}>{error.message}</p>
      )}
    </div>
  );
}
