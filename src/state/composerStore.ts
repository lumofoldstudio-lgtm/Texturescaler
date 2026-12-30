// Composer-State, auf Single-Tile-Composer reduziert.
//
// Slice-Begründung:
// - ``sample``  — die geladene Sample-Datei + ihre native Pixel-Größe.
//   Ohne Sample ist der Composer leer; ``null`` ist die Default-Anzeige
//   (User soll erst eine Datei droppen/picken).
// - ``crop`` — Pan/Zoom des Sample-Foto-Layers unter dem festen bildschirmfesten Crop-Rahmen plus
//   ``masterCm``. ``x/y`` ist der Bildschirm-Pixel-Offset des Sample-Top-Left relativ zum
//   Viewport-Top-Left, ``zoom`` ist die Skalierung des Sample-Layers (1.0 = native Pixel).
//   Crop-Rect in Foto-Pixeln wird per Pure-Funktion ``computeCropRectInPhotoPx`` aus diesen Werten
//   + Viewport-Größe + Crop-Frame-Größe abgeleitet (lebt in ``lib/crop_geometry.ts``).
// - ``currentMaster``  — die zuletzt vom ``/compose``-Endpoint persistierte
//   Master-Kachel. ``null`` solange kein Compose-Roundtrip lief.
// - ``composeStatus`` — Lifecycle-Anzeige für den ``/compose``-POST. Eigene
//   Discriminated Union analog ``jobStore.pipeline``, weil Compose
//   synchron ist (kein WebSocket, keine Cancel-Token) — daher reicht
//   ``idle``/``running``/``done``/``error`` ohne ``cancelling``-Variante.
//
// **Persistenz: keine.** Master-Daten werden auf der Backend-Disk
// gehalten; im Frontend leben sie nur im Session-State. App-Restart
// startet auf ``sample=null``/``currentMaster=null``.
//
// Import-Regel: ``state → api, state, lib``. Die Composer-Typen leben in
// ``src/lib/composerTypes.ts``, damit pure Helfer (Lib-Schicht) sie ohne Schicht-Verstoss
// importieren können.

import { create } from 'zustand';

import type {
  CropSlice,
  MasterEntry,
  SampleSlice,
  SeamSlice,
} from '../lib/composerTypes';

export type { CropSlice, MasterEntry, SampleSlice, SeamSlice };

/** Lifecycle-Status des ``POST /compose``-Roundtrips. */
export type ComposeStatus =
  | { kind: 'idle' }
  | { kind: 'running' }
  | { kind: 'done'; master: MasterEntry }
  | { kind: 'error'; message: string };

/** Aktiver Schritt im 2-Schritt-Wizard (analog Kacheln-(KI)-Modus).
 *
 * - ``'crop'``    — Sample auswählen, Pan+Zoom, ``master_cm`` setzen,
 *                   „Komponieren" drücken.
 * - ``'preview'`` — fertiges Master-Tile mit Tiling-Grid-Vorschau
 *                   (Preset-Buttons + Frei-Modus) + Download-Link.
 *
 * Die Step-Wahl ist reine UI-Angelegenheit; ``crop`` (Sample/Pan/Zoom)
 * und ``currentMaster`` leben unabhängig davon weiter, sodass der User
 * frei zwischen Schritten hin- und herwechseln kann (kein Datenverlust). */
export type ComposerStep = 'crop' | 'preview';

/** Default ``masterCm``-Wert (UI-Default; Backend hat keinen Default —
 * der Frontend sendet ``master_cm`` immer explizit). Bounds gespiegelt
 * von :data:`backend.api.schemas.compose.MIN_MASTER_CM` /
 * :data:`MAX_MASTER_CM`. */
export const DEFAULT_MASTER_CM = 60;
export const MIN_MASTER_CM = 1;
export const MAX_MASTER_CM = 500;

/** Composer-Naht-Breite-Bounds (V2). Spiegel von
 * :data:`backend.core.seamless_offset.MIN_SEAM_WIDTH_PX` / :data:`MAX_SEAM_WIDTH_PX` /
 * :data:`DEFAULT_SEAM_WIDTH_PX`. */
export const MIN_SEAM_WIDTH_PX = 8;
export const MAX_SEAM_WIDTH_PX = 128;
export const DEFAULT_SEAM_WIDTH_PX = 41;

export const CROP_DEFAULTS: CropSlice = {
  x: 0,
  y: 0,
  zoom: 1.0,
  masterCm: DEFAULT_MASTER_CM,
  frameSizePx: null,
  frameOffsetX: 0,
  frameOffsetY: 0,
};

export const SEAM_DEFAULTS: SeamSlice = {
  pxX: DEFAULT_SEAM_WIDTH_PX,
  pxY: DEFAULT_SEAM_WIDTH_PX,
};

export interface ComposerStateShape {
  /** Geladenes Sample-Foto (File + Pixel-Maße + Object-URL). */
  sample: SampleSlice | null;
  /** Pan/Zoom des Sample-Layers + ``masterCm`` (User-Eingabe). */
  crop: CropSlice;
  /** Naht-Breite pro Achse + Link-Toggle (V2). */
  seam: SeamSlice;
  /** Letzte vom ``/compose``-Endpoint persistierte Master-Kachel. */
  currentMaster: MasterEntry | null;
  /** Lifecycle des ``/compose``-POST. */
  composeStatus: ComposeStatus;
  /** Aktiver Schritt im 2-Schritt-Wizard (Zuschnitt → Vorschau).
   * ``setSample``/``clearSample`` zählen als Edit-Intent → ``'crop'``;
   * ``setComposeDone`` schaltet automatisch auf ``'preview'``. */
  step: ComposerStep;
}

export interface ComposerActions {
  /** Schreibt das Sample und revoke't einen evtl. vorhandenen alten
   * ObjectURL, damit der Browser den alten Blob freigeben kann. Setzt
   * gleichzeitig ``crop`` auf die Defaults zurück — neues Foto, neue
   * Pan/Zoom-Initialposition — und leert ``currentMaster``
   * (alter Master gehört nicht zu diesem Sample). */
  setSample: (sample: SampleSlice) => void;
  /** Entfernt das aktuelle Sample (revoked den ObjectURL) und setzt
   * Crop/Master/Status auf Defaults zurück. */
  clearSample: () => void;
  /** Atomarer Pan-Setter. Wird vom Drag-Handler über rAF aufgerufen. */
  setCropPan: (x: number, y: number) => void;
  /** Atomarer Zoom-Setter. Der Wheel-Handler ruft sowohl ``setCropZoom``
   * als auch ``setCropPan``, beides in einer einzigen ``set(...)``-
   * Operation; daher der zusätzliche kombinierte Setter unten. */
  setCropZoom: (zoom: number) => void;
  /** Kombinierter Setter für das Wheel-Zoom-am-Mauszeiger-Pattern. Genau ein ``set(...)``, damit
   * Subscriber den Zwischenzustand (alte Pan + neuer Zoom) nie sehen. */
  setCropZoomAndPan: (zoom: number, x: number, y: number) => void;
  /** ``masterCm``-Slider/Input-Setter. */
  setMasterCm: (cm: number) => void;
  /** Override für die quadratische Frame-Kantenlänge in CSS-Pixeln.
   * Vom asymmetrischen Edge-Drag im Crop-Canvas gesetzt; die Geometrie
   * klemmt auf ``[CROP_FRAME_MIN_PX, CROP_FRAME_MAX_SHARE * min(vw,vh)]``.
   * ``null`` = Default-Share-Geometrie. */
  setFrameSizePx: (size: number | null) => void;
  /** Verschiebt den Frame-Mittelpunkt vom Viewport-Mittelpunkt in CSS-Pixeln.
   * Vom asymmetrischen Edge-Drag gesetzt; Geometrie klemmt auf
   * Viewport-Grenzen. */
  setFrameOffset: (x: number, y: number) => void;
  /** Crop komplett zurücksetzen. */
  resetCrop: () => void;
  /** Naht-Breite-X-Setter. Wert wird **nicht** intern geklemmt — der Slider
   * in der Toolbar limitiert den Bereich konstruktiv, und manuelle Eingaben
   * oberhalb sollten beim Compose-Roundtrip eine sichtbare 400er aus dem
   * Schema werfen (statt stiller Clamp-Drift). */
  setSeamWidthPxX: (px: number) => void;
  /** Naht-Breite-Y-Setter. Verhalten symmetrisch zu ``setSeamWidthPxX``. */
  setSeamWidthPxY: (px: number) => void;
  /** Compose-Lifecycle-Setter. ``setComposeDone`` schreibt zugleich
   * ``currentMaster``, damit Subscriber Status + Master in einem einzigen
   * Re-Render bekommen (keine zwischenzeitliche „done aber kein Master"-
   * Sicht). */
  setComposeRunning: () => void;
  setComposeDone: (master: MasterEntry) => void;
  setComposeError: (message: string) => void;
  setComposeIdle: () => void;
  /** Räumt einen evtl. vorhandenen ``previewObjectUrl`` und setzt
   * ``currentMaster=null``. Wird vom Setter ``setSample`` intern
   * gerufen (neues Sample → alter Master ist nicht mehr zugeordnet)
   * und kann vom UI für „Master verwerfen" expliziert werden. */
  clearCurrentMaster: () => void;
  /** Setzt den aktiven Wizard-Schritt. Der Aufrufer (Stepper-UI) sollte
   * ``'preview'`` nur dann ansteuern, wenn ``currentMaster`` existiert —
   * der Store erzwingt das nicht. */
  setStep: (step: ComposerStep) => void;
  /** Default-Reset (Tests, AppShell-Mount). Revoke't Sample- + Master-
   * ObjectURLs (sonst Leak bei Remount mit lebendem Sample), analog
   * ``clearSample``. */
  reset: () => void;
}

export const COMPOSER_DEFAULTS: ComposerStateShape = {
  sample: null,
  crop: { ...CROP_DEFAULTS },
  seam: { ...SEAM_DEFAULTS },
  currentMaster: null,
  composeStatus: { kind: 'idle' },
  step: 'crop',
};

export const useComposerStore = create<ComposerStateShape & ComposerActions>(
  (set, get) => ({
    ...COMPOSER_DEFAULTS,

    setSample: (sample) => {
      const before = get();
      if (before.sample?.objectUrl && before.sample.objectUrl !== sample.objectUrl) {
        // ObjectURL des alten Samples freigeben — Browser hält sonst
        // Blob-RAM-Referenz, bis die Tab/Seite weg ist.
        try {
          URL.revokeObjectURL(before.sample.objectUrl);
        } catch {
          /* alte URL evtl. schon ungültig — ignorieren */
        }
      }
      if (before.currentMaster?.previewObjectUrl) {
        try {
          URL.revokeObjectURL(before.currentMaster.previewObjectUrl);
        } catch {
          /* dito */
        }
      }
      set({
        sample,
        crop: { ...CROP_DEFAULTS },
        currentMaster: null,
        composeStatus: { kind: 'idle' },
        step: 'crop',
      });
    },

    clearSample: () => {
      const before = get();
      if (before.sample?.objectUrl) {
        try {
          URL.revokeObjectURL(before.sample.objectUrl);
        } catch {
          /* siehe oben */
        }
      }
      if (before.currentMaster?.previewObjectUrl) {
        try {
          URL.revokeObjectURL(before.currentMaster.previewObjectUrl);
        } catch {
          /* siehe oben */
        }
      }
      set({
        sample: null,
        crop: { ...CROP_DEFAULTS },
        currentMaster: null,
        composeStatus: { kind: 'idle' },
        step: 'crop',
      });
    },

    setCropPan: (x, y) => set((s) => ({ crop: { ...s.crop, x, y } })),

    setCropZoom: (zoom) => set((s) => ({ crop: { ...s.crop, zoom } })),

    setCropZoomAndPan: (zoom, x, y) =>
      set((s) => ({ crop: { ...s.crop, zoom, x, y } })),

    setMasterCm: (cm) => set((s) => ({ crop: { ...s.crop, masterCm: cm } })),

    setFrameSizePx: (size) =>
      set((s) => ({ crop: { ...s.crop, frameSizePx: size } })),

    setFrameOffset: (x, y) =>
      set((s) => ({ crop: { ...s.crop, frameOffsetX: x, frameOffsetY: y } })),

    resetCrop: () => set({ crop: { ...CROP_DEFAULTS } }),

    setSeamWidthPxX: (px) => set((s) => ({ seam: { ...s.seam, pxX: px } })),

    setSeamWidthPxY: (px) => set((s) => ({ seam: { ...s.seam, pxY: px } })),

    setComposeRunning: () => set({ composeStatus: { kind: 'running' } }),

    setComposeDone: (master) => {
      const before = get();
      if (
        before.currentMaster?.previewObjectUrl &&
        before.currentMaster.previewObjectUrl !== master.previewObjectUrl
      ) {
        try {
          URL.revokeObjectURL(before.currentMaster.previewObjectUrl);
        } catch {
          /* dito */
        }
      }
      // Atomarer Swap: ``composeStatus`` UND ``currentMaster`` in einem
      // einzigen ``set(...)`` — kein Render-Tweenstate (Status=done
      // ohne Master oder umgekehrt). ``step`` wird gleich mitgeschaltet,
      // sodass der 2-Schritt-Wizard direkt in die Vorschau springt.
      set({
        composeStatus: { kind: 'done', master },
        currentMaster: master,
        step: 'preview',
      });
    },

    setComposeError: (message) =>
      set({ composeStatus: { kind: 'error', message } }),

    setComposeIdle: () => set({ composeStatus: { kind: 'idle' } }),

    clearCurrentMaster: () => {
      const before = get();
      if (before.currentMaster?.previewObjectUrl) {
        try {
          URL.revokeObjectURL(before.currentMaster.previewObjectUrl);
        } catch {
          /* dito */
        }
      }
      set({ currentMaster: null, composeStatus: { kind: 'idle' }, step: 'crop' });
    },

    setStep: (step) => set({ step }),

    reset: () => {
      const before = get();
      if (before.sample?.objectUrl) {
        try {
          URL.revokeObjectURL(before.sample.objectUrl);
        } catch {
          /* siehe oben */
        }
      }
      if (before.currentMaster?.previewObjectUrl) {
        try {
          URL.revokeObjectURL(before.currentMaster.previewObjectUrl);
        } catch {
          /* dito */
        }
      }
      set({
        ...COMPOSER_DEFAULTS,
        crop: { ...CROP_DEFAULTS },
        seam: { ...SEAM_DEFAULTS },
      });
    },
  }),
);

// ---------------------------------------------------------------------------
// Selektor-Hooks (analog ``useFormLocked`` in ``jobStore.ts``).
// ---------------------------------------------------------------------------

export function useComposerSample(): SampleSlice | null {
  return useComposerStore((s) => s.sample);
}

export function useComposerCrop(): CropSlice {
  return useComposerStore((s) => s.crop);
}

export function useComposerSeam(): SeamSlice {
  return useComposerStore((s) => s.seam);
}

export function useComposerCurrentMaster(): MasterEntry | null {
  return useComposerStore((s) => s.currentMaster);
}

export function useComposerComposeStatus(): ComposeStatus {
  return useComposerStore((s) => s.composeStatus);
}

export function useComposerStep(): ComposerStep {
  return useComposerStore((s) => s.step);
}

export function useComposerSetStep(): (step: ComposerStep) => void {
  return useComposerStore((s) => s.setStep);
}
