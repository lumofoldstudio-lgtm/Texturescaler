// Read-only Anzeige der geladenen Source-Kachel mit Achsen-
// Beschriftung ``a`` (oben) / ``b`` (links). Outline-Style spiegelt
// die Compose-``cropOutline`` (Accent-Farbe + dunkler Halo), damit die
// UI-Sprache zwischen Komponieren und Generieren konsistent ist.
//
// **Bild bleibt unverändert** — kein Stretchen, keine cm-abhaengige Skalierung. Das Bild wird in
// seiner natürlichen Aspect angezeigt, CSS-gecappt auf eine Vorschau-Box.
//
// **Keine Crop-Funktion** — kein Pan, kein Zoom, kein Drag. Der Composer-Pfad bleibt dafür
// zuständig.
//
// Sichtbarkeit: nur sichtbar, wenn ``source_file !== null``. Vor dem
// Datei-Laden rendert die Komponente ``null``.
//
// Import-Regel: ``ui → state, ui, styles``.

import { useEffect, useState } from 'react';

import { useInputStore } from '../../state/inputStore';

import styles from './SourcePreview.module.css';

export function SourcePreview() {
  const sourceFile = useInputStore((s) => s.source_file);
  const [thumbUrl, setThumbUrl] = useState<string | null>(null);

  // Eigene Blob-URL — die DropZone hat ihre eigene; eine zweite
  // ``createObjectURL`` auf dasselbe ``File`` ist billig (kein
  // Re-Decode), und das Cleanup bleibt lokal.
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

  if (sourceFile === null || thumbUrl === null) return null;

  return (
    <div className={styles.preview} aria-label="Quell-Textur Vorschau">
      <div className={styles.widthLabel} aria-hidden="true">a</div>
      <div className={styles.heightLabel} aria-hidden="true">b</div>
      <div className={styles.frame}>
        <img
          src={thumbUrl}
          alt="Quell-Textur"
          className={styles.image}
          draggable={false}
        />
        <div className={styles.outline} aria-hidden="true" />
      </div>
    </div>
  );
}
