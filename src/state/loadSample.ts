// Direkt-Lade-Pfad: eine lokale Datei wird ohne Umweg über die
// Bibliothek als Sample in einen der Crop-Modi (Compose / Tiles /
// TilesQ) geladen.
//
// Hintergrund: bis hierher konnten Nahtlos-(KI)/Kacheln-(KI)/Kacheln-(Q)
// ihr Sample NUR per „Schicken nach …" aus der Bibliothek bekommen
// (siehe :file:`sendToHandlers.ts`). Die einheitliche Start-Kachel gibt
// jeden dieser Modi einen eigenen Datei-Einstieg — dieser Helfer macht
// den dafür nötigen Schritt: Bild-Dimensionen proben und das Sample in
// den Ziel-Store schreiben.
//
// Die Probe-Logik spiegelt ``probeImageDimensions`` aus
// :file:`sendToHandlers.ts`; dort hängt sie am Prep-Roundtrip, hier am
// Direkt-Pfad. Bewusst dupliziert (10 Zeilen DOM-Code) statt eine der
// beiden Schichten quer zu importieren.
//
// Import-Regel: ``state → api, state, lib``.

import { useComposerStore } from './composerStore';
import { useTilesQStore } from './tilesQStore';
import { useTilesStore } from './tilesStore';

export type SampleTarget = 'compose' | 'tiles' | 'tilesQ';

interface ProbedSample {
  width: number;
  height: number;
  objectUrl: string;
}

/** Probt ``naturalWidth`` / ``naturalHeight`` eines Files über ein
 * Off-DOM-``Image``. Die erzeugte Object-URL wird Teil des Samples und
 * vom Ziel-Store beim nächsten ``setSample``/``reset`` freigegeben. */
async function probeImageDimensions(file: File): Promise<ProbedSample> {
  const objectUrl = URL.createObjectURL(file);
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => {
      resolve({ width: img.naturalWidth, height: img.naturalHeight, objectUrl });
    };
    img.onerror = (err) => {
      try {
        URL.revokeObjectURL(objectUrl);
      } catch {
        /* nichts */
      }
      reject(err instanceof Error ? err : new Error('Bild konnte nicht geladen werden'));
    };
    img.src = objectUrl;
  });
}

/** Lädt ``file`` als Sample in den durch ``target`` bezeichneten Store.
 *
 * Der Aufrufer (``StartTile``) hat die Datei vorher per
 * :func:`validateImageFile` geprüft. */
export async function loadSampleFromFile(
  file: File,
  target: SampleTarget,
): Promise<void> {
  const dims = await probeImageDimensions(file);
  const sample = {
    file,
    width: dims.width,
    height: dims.height,
    objectUrl: dims.objectUrl,
  };
  switch (target) {
    case 'compose':
      useComposerStore.getState().setSample(sample);
      break;
    case 'tiles':
      useTilesStore.getState().setSample(sample);
      break;
    case 'tilesQ':
      useTilesQStore.getState().setSample(sample);
      break;
  }
}
