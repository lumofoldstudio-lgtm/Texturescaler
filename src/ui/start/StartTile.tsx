// Einheitliche Start-Kachel: große, einladende Fläche, die jeder
// Modul-Leerzustand rendert, solange noch keine Eingabe geladen ist.
//
// Ziel: der Nutzer sieht direkt nach dem Öffnen in JEDEM Modul dieselbe klare Aufforderung
// „Textur ziehen / Datei wählen" bzw. „Ordner wählen", statt einer leeren Fläche mit
// Mini-Hinweis. Sobald geladen ist, unmountet die Kachel und der bestehende Crop-Canvas / das Grid
// / die Vorschau übernimmt.
//
// Zwei Betriebsarten über dieselbe Optik:
//   * Datei-Modus  (``onFile`` gesetzt): Drag-and-Drop + Picker +
//     Format-Validierung (geteilt mit der DropZone). Genutzt von
//     Nahtlos-(KI)/Kacheln-(KI)/Kacheln-(Q)/Generieren.
//   * Generischer Modus (``children`` statt ``onFile``): die Kachel ist
//     nur Hülle, der Aufrufer steckt die Aktion hinein (z. B. der
//     Library-Ordner-Picker). Kein Drag-Drop, keine Datei-Validierung.
//
// Import-Regel: ``ui → lib, ui`` (kein State-/API-Import).

import { useRef, useState, type ReactNode } from 'react';

import {
  ACCEPTED_IMAGE_INPUT,
  validateImageFile,
} from '../../lib/image_file_validation';

import {
  ModePikto,
  type PiktoMode,
  type PiktoVariant,
} from '../pictograms/Pictograms';

import styles from './StartTile.module.css';

const DEFAULT_FILE_FOOTNOTE = 'PNG · JPG · TIFF · WebP · max. 100 MB';

export interface StartTileProps {
  /** Große Überschrift, z. B. „Textur hierher ziehen". */
  title: string;
  /** Erläuternde Zeile darunter. */
  subtitle: string;
  /** Icon-Glyph; Default ist das Stapel-Symbol. Wird ignoriert, wenn
   * ``pikto`` gesetzt ist. */
  icon?: string;
  /** Statt des statischen Glyphs ein animiertes Modul-Piktogramm
   * (gedimmt wie das Glyph). Hat Vorrang vor ``icon``. ``sizePx``
   * überschreibt die Default-Kantenlänge (187 px) der Pikto-Box. */
  pikto?: { mode: PiktoMode; variant?: PiktoVariant; sizePx?: number };
  /** Datei-Modus: wird mit einer validierten Datei aufgerufen. */
  onFile?: (file: File) => void;
  /** Fusszeile unter dem Aktionsbereich. Default im Datei-Modus:
   * die Liste der akzeptierten Formate. */
  footnote?: string;
  /** Generischer Modus: eigener Aktionsinhalt (z. B. Ordner-Picker). */
  children?: ReactNode;
  /** Sperrt Drop + Picker (z. B. während eines laufenden Jobs). */
  disabled?: boolean;
}

export function StartTile({
  title,
  subtitle,
  icon = '▤',
  pikto,
  onFile,
  footnote,
  children,
  disabled = false,
}: StartTileProps) {
  const [hover, setHover] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const inputRef = useRef<HTMLInputElement | null>(null);

  const isFileMode = onFile !== undefined;

  const accept = (file: File) => {
    const result = validateImageFile(file);
    if (!result.ok) {
      setError(result.error ?? 'Datei-Fehler.');
      return;
    }
    setError(null);
    onFile?.(file);
  };

  const handleDragOver = (event: React.DragEvent<HTMLDivElement>) => {
    if (disabled || !isFileMode) return;
    event.preventDefault();
    setHover(true);
  };

  const handleDragLeave = () => {
    if (disabled || !isFileMode) return;
    setHover(false);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    if (disabled || !isFileMode) return;
    event.preventDefault();
    setHover(false);
    const file = event.dataTransfer.files[0];
    if (file === undefined) return;
    accept(file);
  };

  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file === undefined) return;
    accept(file);
    // Erlaubt, dieselbe Datei ein zweites Mal auszuwählen.
    event.target.value = '';
  };

  const effectiveFootnote =
    footnote ?? (isFileMode ? DEFAULT_FILE_FOOTNOTE : undefined);

  return (
    <div
      className={`${styles.tile} ${hover ? styles.hover : ''} ${disabled ? styles.disabled : ''}`}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      {pikto !== undefined ? (
        <div
          className={styles.pikto}
          aria-hidden="true"
          style={
            pikto.sizePx !== undefined
              ? { width: pikto.sizePx, height: pikto.sizePx }
              : undefined
          }
        >
          <ModePikto mode={pikto.mode} variant={pikto.variant ?? 'a'} />
        </div>
      ) : (
        <div className={styles.icon} aria-hidden="true">
          {icon}
        </div>
      )}
      <p className={styles.title}>{title}</p>
      <p className={styles.subtitle}>{subtitle}</p>

      {isFileMode && (
        <>
          <button
            type="button"
            className={styles.button}
            onClick={() => inputRef.current?.click()}
            disabled={disabled}
          >
            Datei auswählen …
          </button>
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPTED_IMAGE_INPUT}
            className={styles.input}
            onChange={handleInputChange}
            disabled={disabled}
          />
        </>
      )}

      {children !== undefined && (
        <div className={styles.actionArea}>{children}</div>
      )}

      {effectiveFootnote !== undefined && (
        <p className={styles.formats}>{effectiveFootnote}</p>
      )}
      {error !== null && <p className={styles.error}>⚠ {error}</p>}
    </div>
  );
}
