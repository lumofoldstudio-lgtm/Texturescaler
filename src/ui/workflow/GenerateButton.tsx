// Generieren-Knopf.
//
// 1:1-Übernahme der Disabled-Logik aus dem heutigen AppShell: drei Bedingungen können den Knopf
// sperren — kein Backend, ungültige Form, keine Source-Datei. Die Reihenfolge der
// Title-Tooltip-Branches matched die alte Implementierung, damit die UX im Smoke unverändert
// bleibt.

import { HelpHint } from '../help/HelpHint';
import styles from './GenerateButton.module.css';

export interface GenerateButtonProps {
  onClick: () => void;
  healthOk: boolean;
  formValid: boolean;
  sourceFile: File | null;
}

export function GenerateButton({
  onClick,
  healthOk,
  formValid,
  sourceFile,
}: GenerateButtonProps) {
  const disabled = !healthOk || !formValid || sourceFile === null;
  const title = !healthOk
    ? 'Backend ist nicht erreichbar.'
    : sourceFile === null
      ? 'Bitte zuerst eine Source-Datei hineinziehen.'
      : !formValid
        ? 'Bitte korrigiere die rot markierten Felder.'
        : 'Pipeline mit aktuellen Parametern starten';

  return (
    <span className={styles.row}>
      <button
        type="button"
        onClick={onClick}
        disabled={disabled}
        className={styles.button}
        title={title}
      >
        GENERIEREN
      </button>
      <HelpHint title="Generieren" placement="top">
        Startet die Verarbeitung mit der geladenen Quelldatei und den
        aktuellen Parametern. Während des laufenden Vorgangs sind die
        Parameter gesperrt. Nach Abschluss steht das Ergebnis als
        Vorschau zur Verfügung und kann heruntergeladen werden.
      </HelpHint>
    </span>
  );
}
