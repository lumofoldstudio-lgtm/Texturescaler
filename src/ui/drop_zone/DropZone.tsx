// DropZone-Komponente.
//
// **Rückbau:** Die DropZone ist im Generieren-Modus nicht mehr gemountet (Direct-Drop-Pfad
// entfernt).
//
// Validierung: PNG/JPG/TIFF/WebP, ≤ 100 MB. Bei Fehler bleibt ``inputStore.source_file``
// unverändert + rote Hint-Zeile.

import { useEffect, useRef, useState } from 'react';

import { validateImageFile } from '../../lib/image_file_validation';
import { useInputStore } from '../../state/inputStore';
import { useFormLocked } from '../../state/jobStore';

import { HelpHint } from '../help/HelpHint';
import styles from './DropZone.module.css';

export function DropZone() {
  const sourceFile = useInputStore((s) => s.source_file);
  const setSourceFile = useInputStore((s) => s.setSourceFile);
  const setSourcePath = useInputStore((s) => s.setSourcePath);
  // Laden/Wechseln leert die cm-Maße (User gibt sie selbst ein).
  const loadSourceFile = useInputStore((s) => s.loadSourceFile);
  // Form-Lock: während einer laufenden Generierung sind Drag-Drop, File-Picker und der
  // "Wechseln"-Button gesperrt, damit der User nicht mitten im Job die Source-Datei tauscht.
  const locked = useFormLocked();

  const [hover, setHover] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  // Thumbnail-Blob-URL spiegeln. Alte URL beim Datei-Wechsel /
  // Unmount freigeben — sonst wachsen WebView2-interne Blob-Refs.
  useEffect(() => {
    if (sourceFile === null) {
      setThumbUrl(null);
      return;
    }
    const url = URL.createObjectURL(sourceFile);
    setThumbUrl(url);
    return () => {
      URL.revokeObjectURL(url);
    };
  }, [sourceFile]);

  const acceptFile = (file: File) => {
    const result = validateImageFile(file);
    if (!result.ok) {
      setError(result.error ?? 'Datei-Fehler.');
      return;
    }
    setError(null);
    loadSourceFile(file);
  };

  const handleDragOver = (event: React.DragEvent<HTMLDivElement>) => {
    if (locked) return;
    event.preventDefault();
    setHover(true);
  };

  const handleDragLeave = () => {
    if (locked) return;
    setHover(false);
  };

  const handleDrop = (event: React.DragEvent<HTMLDivElement>) => {
    if (locked) return;
    event.preventDefault();
    setHover(false);
    const file = event.dataTransfer.files[0];
    if (file === undefined) return;
    acceptFile(file);
  };

  const handleInputChange = (event: React.ChangeEvent<HTMLInputElement>) => {
    const file = event.target.files?.[0];
    if (file === undefined) return;
    acceptFile(file);
    // Damit dasselbe File ein zweites Mal ausgewählt werden kann
    // (Wechsel-Use-Case unten).
    event.target.value = '';
  };

  const handleReset = () => {
    setSourceFile(null);
    setSourcePath(null);
    setError(null);
  };

  // Filled-Variante: kompakte Status-Zeile mit Thumbnail + "wechseln".
  if (sourceFile !== null) {
    return (
      <div className={`${styles.zoneFilled} ${locked ? styles.locked : ''}`}>
        {thumbUrl !== null && (
          <img src={thumbUrl} alt="Vorschau" className={styles.thumb} />
        )}
        <div className={styles.fileInfo}>
          <span className={styles.filename}>{sourceFile.name}</span>
          <span className={styles.filemeta}>
            {(sourceFile.size / (1024 * 1024)).toFixed(2)} MB
          </span>
        </div>
        <button
          type="button"
          className={styles.button}
          onClick={() => fileInputRef.current?.click()}
          disabled={locked}
        >
          Wechseln …
        </button>
        <button
          type="button"
          className={styles.linkButton}
          onClick={handleReset}
          disabled={locked}
        >
          Entfernen
        </button>
        <input
          ref={fileInputRef}
          type="file"
          accept="image/png,image/jpeg,image/tiff,image/webp"
          className={styles.fileInput}
          onChange={handleInputChange}
          disabled={locked}
        />
      </div>
    );
  }

  // Idle-Variante: gestrichelte DropZone mit Datei-Browser-Fallback.
  return (
    <div
      className={`${styles.zone} ${hover ? styles.zoneHover : ''} ${locked ? styles.locked : ''}`}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={handleDrop}
    >
      <p className={styles.title}>
        Master-Kachel hierher ziehen
        <HelpHint title="Master-Kachel laden">
          Ziehen Sie eine Bilddatei Ihrer Quell-Textur in dieses Feld
          oder wählen Sie diese über die Schaltfläche aus. Unterstützt
          werden die Formate PNG, JPG, TIFF und WebP bis zu einer
          Größe von 100&nbsp;MB. Hinweis: Das Ausgangsbild sollte
          bereits nahtlos vorliegen. Andernfalls empfehlen wir, es
          zuvor im Modus „Nahtlos (KI)" entsprechend aufzubereiten.
        </HelpHint>
      </p>
      <p className={styles.hint}>
        Aus „Komponieren" übernehmen — oder Master-Datei ziehen (PNG/JPG/
        TIFF/WebP, max. 100 MB)
      </p>
      <button
        type="button"
        className={styles.button}
        onClick={() => fileInputRef.current?.click()}
        disabled={locked}
      >
        Datei auswählen …
      </button>
      <input
        ref={fileInputRef}
        type="file"
        accept="image/png,image/jpeg,image/tiff,image/webp"
        className={styles.fileInput}
        onChange={handleInputChange}
        disabled={locked}
      />
      {error !== null && <p className={styles.error}>⚠ {error}</p>}
    </div>
  );
}
