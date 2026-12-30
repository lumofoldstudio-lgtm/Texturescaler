// Detail-Pane: Vorschau + Filename + cm-Hinweis + PrepZone. KI-Vorschau-Button: ruft ``/prep`` mit
// ``fill_voids='lama'`` und ersetzt das CSS-rotierte Bild durch das gefüllte Resultat. Manueller
// Trigger, weil jeder Tick einen LaMa-Roundtrip bräuchte. Die Verarbeitung läuft jetzt auf der
// **Originaldatei in voller Auflösung** (``source_path`` statt Thumbnail-Blob; das
// 1024er-Thumbnail war für die KI „Datenmüll"). Timeout 600 s, weil ein 4000²-Original ~30-40
// Tiles inferiert; die Anzeige skaliert das große PNG per CSS.
//
// Compare-Layout (``compareSlotPath !== null``) blendet PrepZone aus
// und ersetzt die Single-Vorschau durch ``ComparePane``.

import { useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';

import {
  clampCropToBounds,
  cropContentBounds,
} from '../../lib/crop_content_bounds';
import { stemFromFilename } from '../../lib/filename_pattern';
import {
  formatFileSize,
  formatImageFormat,
  formatImageFormatFromMime,
} from '../../lib/format_file_meta';
import {
  MAX_ROTATE_DEG,
  MIN_ROTATE_DEG,
  defaultCropRect,
  defaultPrepOps,
  prepOpsAreIdentity,
} from '../../lib/libraryTypes';
import type { CropRect, LibraryEntry, PrepOperations } from '../../lib/libraryTypes';
import {
  MAX_CUSTOM_ZOOM,
  WHEEL_ZOOM_STEP,
  zoomAtPoint,
} from '../../lib/preview_transform';
import { confirmOverwrite, pickSavePathViaTauri } from '../../lib/save_dialog';
import { openInSystemViewer } from '../../lib/system_opener';
import { postPrep, postPrepSave } from '../../state/sendToHandlers';
import { runPrepFillJob } from '../../state/prepFillJob';
import {
  useLibraryCompareSlotPath,
  useLibraryCropActive,
  useLibraryEntries,
  useLibraryPrepCropDraft,
  useLibraryPrepOpsFor,
  useLibraryPrepRotateDraft,
  useLibrarySelectedPath,
  useLibraryStore,
} from '../../state/libraryStore';

import { ComparePane } from './ComparePane';
import { CropOverlay } from './CropOverlay';
import { LibraryContextMenu } from './LibraryContextMenu';
import styles from './LibraryPanel.module.css';
import { RotationScaleOverlay } from './RotationScaleOverlay';
import { openLibraryAt } from './open_library';
import { PrepZone } from './PrepZone';
import { thumbnailUrl } from './thumbnail_url';

interface LamaPreviewState {
  /** Object-URL des gerenderten PNG. */
  url: string;
  /** Pfad, für den die Vorschau gemacht wurde — Invalidations-Key. */
  forPath: string;
  /** Rotationswinkel, der in den Render eingegangen ist. */
  forRotate: number;
  /** Füll-Modus, mit dem gerendert wurde. Teil des Invalidations-Keys: ein Wechsel
   * lama<->mirror<->quilting bei gleichem Pfad + Winkel muss die Vorschau veralten lassen, sonst
   * zeigt der Cache den alten Modus weiter (sichtbare Naht/Milch trotz Quilting-Auswahl). */
  forFillVoids: 'lama' | 'mirror' | 'quilting';
  /** Verlustfreie Ausricht-Ops, mit denen gebacken wurde. Auch Teil des Invalidations-Keys:
   * dreht/spiegelt der User nach dem Backen, zeigt das gebackene PNG sonst die alte Orientierung
   * weiter. */
  forQuarter: number;
  forFlipH: boolean;
  forFlipV: boolean;
  // ``forCrop`` entfernt: der Füll-Render ist entkoppelt (ungeschnitten), ein Crop-Wechsel
  // veraltet ihn nicht mehr.
}

/** Feldweise Crop-Gleichheit. Für die Bounds-Re-Klemmung (statt für den
 * Füll-Render-Invalidations-Key). */
function cropEq(a: CropRect | null, b: CropRect | null): boolean {
  if (a === null || b === null) return a === b;
  return a.x === b.x && a.y === b.y && a.w === b.w && a.h === b.h;
}

// Nutzer-Zoom (Mausrad/Drag). Untergrenze 1.0 = contain-Ansicht (nie kleiner als die eingepasste
// Stage), Obergrenze aus dem geteilten preview_transform-Modul. CSS-Modul-Klassen sind unter
// ``noUncheckedIndexedAccess`` ``string | undefined`` — Cast, da im ``.module.css`` definiert
// (Build-Zeit-Garantie).
const USER_MIN_ZOOM = 1.0;
const USER_MAX_ZOOM = MAX_CUSTOM_ZOOM;
const CLASS_ZOOM_GRABBING = styles.detailPreviewZoomLayerGrabbing as string;

/** Äußere Nutzer-Transform (translate(pan) scale(zoom)). */
function buildUserTransform(panX: number, panY: number, zoom: number): string {
  return `translate(${panX}px, ${panY}px) scale(${zoom})`;
}

interface PanDragState {
  startMouseX: number;
  startMouseY: number;
  startPanX: number;
  startPanY: number;
  rafId: number | null;
  pendingX: number;
  pendingY: number;
}

function findEntry(
  entries: readonly LibraryEntry[],
  path: string | null,
): LibraryEntry | null {
  if (path === null) return null;
  return entries.find((e) => e.absolute_path === path) ?? null;
}

export function DetailPane() {
  const entries = useLibraryEntries();
  const selectedPath = useLibrarySelectedPath();
  const compareSlotPath = useLibraryCompareSlotPath();
  const ops = useLibraryPrepOpsFor(selectedPath);
  const rotateDraft = useLibraryPrepRotateDraft();
  // Crop-Tool: Sichtbarkeit + Live-Draft (geteilt mit PrepZone über den Store), plus die Setter
  // für Draft (Live) und Commit (MouseUp).
  const cropActive = useLibraryCropActive();
  const prepCropDraft = useLibraryPrepCropDraft();
  const setPrepCropDraft = useLibraryStore((s) => s.setPrepCropDraft);
  const setPrepOps = useLibraryStore((s) => s.setPrepOps);
  // „Ergebnis verwerfen" setzt alle Prep-Ops + Drafts zurück (wandert hierher aus dem früheren
  // PrepZone-„Verwerfen").
  const clearPrepOps = useLibraryStore((s) => s.clearPrepOps);
  const setPrepRotateDraft = useLibraryStore((s) => s.setPrepRotateDraft);
  // Commit der Canvas-Rotations-Overlay-Eingabe (identisch zum früheren PrepZone-Slider-Commit).
  const commitPrepRotate = useLibraryStore((s) => s.commitPrepRotate);
  const setCropActive = useLibraryStore((s) => s.setCropActive);

  // Verlustfreie Ausricht-Ops für die CSS-Vorschau. Sie committen sofort (kein Draft, anders als
  // der Rotations-Slider), also ist ``ops`` die Live-Quelle. ``quarterOdd`` (90°/270°) tauscht die
  // Aspect-Achse: die Fein-Rotation läuft auf dem bereits gedrehten Frame, dessen W/H vertauscht
  // sind — sonst stimmt die Stage-Bounding-Box nicht.
  const previewQuarter = ((ops?.rotate_quarter ?? 0) % 4 + 4) % 4;
  const previewFlipH = ops?.flip_h ?? false;
  const previewFlipV = ops?.flip_v ?? false;
  const quarterOdd = previewQuarter % 2 === 1;

  const selectedEntry = useMemo(
    () => findEntry(entries, selectedPath),
    [entries, selectedPath],
  );

  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [imageShape, setImageShape] = useState<{ w: number; h: number } | null>(null);
  // Arbeitsbild (destruktives Backen): „Anwenden (einbacken)" rendert den aktuellen Stand
  // voll-auflösend in einen neuen Basis-Blob im Speicher (same-origin ``blob:``-URL). ``null`` =
  // Original/Thumbnail wie bisher. Ab dem ersten Bake ist dieser Blob die Render-/Save-Quelle
  // (statt ``source_path``), und die Vorschau zeigt ihn — das ``<img>``-onLoad übernimmt seine
  // (gebackene, evtl. gecroppte) Dimension nach ``imageShape``, wodurch ``stageLayout``
  // automatisch neu einpasst.
  const [workingImage, setWorkingImage] = useState<{ url: string; blob: Blob } | null>(null);
  // Eigenes Kontextmenü (Viewport-Position oder ``null`` = zu).
  const [contextMenu, setContextMenu] = useState<{ x: number; y: number } | null>(null);
  // Backen-Status (eigener Spinner/Fehler, getrennt vom KI/Q-Render, weil ein Crop-only-Bake bei
  // ``rotate==0`` läuft, wo die KI-Render-Zeile ausgeblendet ist).
  const [baking, setBaking] = useState(false);
  const [bakeError, setBakeError] = useState<string | null>(null);
  // Kachelungs-Prüfung: rendert die 1024er-Vorschau als 2×2-CSS-Tiling
  // (background-repeat). Wechselt der ausgewählte Eintrag, fällt der
  // Toggle zurück auf Einzelansicht — Wiederherstellung wäre falsche
  // Persistenz, weil die nahtlose Eigenschaft pro Textur entschieden wird.
  const [tilingMode, setTilingMode] = useState(false);

  // KI-Vorschau-State. ``lamaPreview`` hält die gerenderte Vorschau samt Invalidations-Keys (Pfad
  // + Rotation), sodass ein veränderter Slider- oder Eintrag-Wechsel sie automatisch verwirft.
  // ``lamaPreviewError`` ist Klartext-Detail aus dem 503-Response.
  const [lamaPreview, setLamaPreview] = useState<LamaPreviewState | null>(null);
  const [lamaPreviewLoading, setLamaPreviewLoading] = useState(false);
  const [lamaPreviewError, setLamaPreviewError] = useState<string | null>(null);
  // Echter Fortschritt des Q-Füll-Renders (``(current, total)`` pro Patch-Box). ``null`` = noch
  // kein Tick (indeterminater Balken), sonst eine determinierte ``<progress value max>``-Bar.
  const [lamaPreviewProgress, setLamaPreviewProgress] = useState<{
    current: number;
    total: number;
  } | null>(null);
  // Race-Schutz: ein laufender Render darf einen frischen nicht überschreiben.
  const lamaRenderTokenRef = useRef(0);
  // Abbrechen: der ``AbortController`` des laufenden /prep-Renders liegt sonst nur lokal in
  // ``handleLamaPreviewRender``. Wir spiegeln ihn in einen Ref, damit der „Abbrechen"-Button ihn
  // erreicht. ``cancelledRef`` unterscheidet den Nutzer-Abbruch vom Timeout-Abbruch: ersterer
  // fällt still auf idle zurück (kein Fehler-Toast).
  const lamaAbortRef = useRef<AbortController | null>(null);
  const lamaCancelledRef = useRef(false);

  // Save-State: „Speichern" / „Speichern unter…" schreiben das Prep-Resultat über ``POST
  // /prep-save``. ``saving`` blockt Doppelklicks, ``saveMsg`` ist die knappe Erfolgsmeldung,
  // ``saveError`` der Fehlertext.
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Ref auf den (schwarzen) Vorschau-Wrap. Wir messen NUR diesen Container und rechnen daraus die
  // Bühnengröße + Fit-Scale (s. Effekt unten). So gibt es keine zwei verschachtelten
  // ``overflow:hidden``-Boxen mehr, deren Höhen-Caps gegeneinander laufen → kein Clipping.
  const previewWrapRef = useRef<HTMLDivElement>(null);
  const [stageLayout, setStageLayout] = useState<{
    w: number;
    h: number;
    scale: number;
    // Der unrotierte Bild-Fussabdruck (contain von ``a`` in der Bühne), den das ``<img>``
    // einnehmen MUSS. Wird explizit als width/height gesetzt: ``max-width/height:100%`` skaliert
    // NICHT hoch, also würde ein Thumbnail mit kleiner Kurzseite (extreme Aspect-Ratio:
    // Längsseite-Cap 1024 → Kurzseite winzig) die Bühne nur teilweise füllen → das Crop-Overlay
    // läge im schwarzen Letterbox-Rand statt auf der Textur.
    imgW: number;
    imgH: number;
  } | null>(null);

  // Lokaler Nutzer-Zoom/Pan. Liegt als äußere Transform über der contain-/Rotations-Stage.
  // ``userViewRef`` spiegelt den Live-Stand für den nativen Wheel-Listener + den Drag-Pan (kein
  // Stale-Closure).
  const [userZoom, setUserZoom] = useState(1);
  const [userPan, setUserPan] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  const userViewRef = useRef({ zoom: 1, panX: 0, panY: 0 });
  const zoomLayerRef = useRef<HTMLDivElement | null>(null);
  const panDragRef = useRef<PanDragState | null>(null);
  useEffect(() => {
    userViewRef.current = { zoom: userZoom, panX: userPan.x, panY: userPan.y };
  }, [userZoom, userPan]);

  // Anzeige-Quelle: das Arbeitsbild hat Vorrang vor dem Thumbnail. Überall fürs **Anzeigen** + den
  // Render-Gate verwenden statt ``previewUrl``.
  const baseImageUrl = workingImage?.url ?? previewUrl;

  const selectedAbsolutePath = selectedEntry?.absolute_path ?? null;
  const selectedMtime = selectedEntry?.mtime;
  useEffect(() => {
    // Save-Status gehört zum aktuellen Eintrag; bei Wechsel räumen.
    setSaveMsg(null);
    setSaveError(null);
    setBakeError(null);
    // Arbeitsbild ist Eintrag-lokal: beim Wechsel verwerfen (der url-Revoke-Effekt unten gibt den
    // alten ``blob:`` frei). Auch nach dem Überschreiben-Save (neue ``mtime`` triggert diesen
    // Effekt) korrekt: das frische Thumbnail zeigt dann das gespeicherte Resultat.
    setWorkingImage(null);
    // Die KI/Q-Vorschau ist Eintrag-lokal: beim Wechsel verwerfen, sonst bleibt der (große,
    // voll-aufloesende) PNG-Blob im RAM hängen, bis der nächste Render ihn ersetzt oder die
    // Komponente unmountet. Auf null setzen genügt — der URL-Revoke-Effekt unten (keyed auf
    // ``lamaPreview.url``) gibt den vorigen Blob frei. Der Token-Bump entwertet zusätzlich einen
    // evtl. noch für den ALTEN Eintrag laufenden /prep-Render, sodass dessen späte Antwort keine
    // neue Object-URL mehr setzt.
    lamaRenderTokenRef.current++;
    setLamaPreview(null);
    setLamaPreviewError(null);
    setLamaPreviewLoading(false);
    setLamaPreviewProgress(null);
    if (selectedAbsolutePath === null) {
      setPreviewUrl(null);
      setImageShape(null);
      setTilingMode(false);
      return;
    }
    setTilingMode(false);
    let cancelled = false;
    // ``selectedMtime`` als Cache-Buster — nach Überschreiben der Datei
    // liefert das Re-Listing eine neue mtime → frische Detail-Vorschau.
    void thumbnailUrl(selectedAbsolutePath, 1024, selectedMtime).then((url) => {
      if (!cancelled) setPreviewUrl(url);
    });
    return () => {
      cancelled = true;
    };
  }, [selectedAbsolutePath, selectedMtime]);

  // Object-URL der KI-Vorschau bei Unmount freigeben (sonst halten wir bis zu N PNG-Bytes pro
  // besuchtem Eintrag im RAM fest).
  useEffect(() => {
    return () => {
      if (lamaPreview !== null) {
        try {
          URL.revokeObjectURL(lamaPreview.url);
        } catch {
          /* nothing */
        }
      }
    };
    // Absicht: nur beim Unmount/Wechsel des Vorschau-State revoken.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [lamaPreview?.url]);

  // Den Arbeitsbild-``blob:`` freigeben, sobald er ersetzt wird (neuer Bake) oder die Komponente
  // unmountet/den Eintrag wechselt (dann ist ``workingImage`` schon ``null`` → Cleanup gibt den
  // vorigen frei). Spiegelt das lamaPreview-Muster; ``full-res``-Blobs (~48 MB dekodiert) sonst
  // Leck.
  useEffect(() => {
    return () => {
      if (workingImage !== null) {
        try {
          URL.revokeObjectURL(workingImage.url);
        } catch {
          /* nothing */
        }
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [workingImage?.url]);

  // Bühnengröße + Fit-Scale aus dem GEMESSENEN Wrap rechnen.
  //
  // Früher: die Bühne hatte ``aspect-ratio`` + ``max-height:60vh`` und
  // lag in einem ebenfalls ``max-height:60vh``-gedeckelten Wrap. Sobald
  // die KI-Steuerzeile erschien (Klick auf eine KI-Radio-Option) reflowte
  // das Pane, die Bühne wurde größer als der Wrap → der Wrap clippte
  // die Bühne (oben/unten), während der theoretische Scale weiter von
  // der vollen Bühnenhöhe ausging → Ecken abgeschnitten.
  //
  // Jetzt messen wir NUR den (definit großen) Wrap und leiten daraus die
  // Bühne in px ab: ein Kasten mit exaktem ``rotatedBoxAspect``, der
  // garantiert in den Wrap passt, plus den Scale, der die rotierte Textur
  // diesen Kasten exakt füllen lässt. Keine verschachtelten Caps mehr →
  // kein Clipping, egal wie das Pane reflowt. Vgl. [[f23e-preview-clip]].
  useLayoutEffect(() => {
    const wrap = previewWrapRef.current;
    if (wrap === null) return;
    const recompute = (aw: number, ah: number): void => {
      if (aw <= 0 || ah <= 0) return;
      // Natürliches Bild-Aspect (CSS sizet das ``<img>`` mit DIESEM Aspect
      // via max-width/height) …
      const a =
        imageShape !== null && imageShape.h > 0
          ? imageShape.w / imageShape.h
          : 1;
      // … und das **orientierte** Aspect, das die Fein-Rotation tatsächlich sieht: nach einem
      // 90°/270°-Quarter sind W/H getauscht.
      const aEff = quarterOdd ? 1 / a : a;
      const rad = (rotateDraft * Math.PI) / 180;
      const c = Math.abs(Math.cos(rad));
      const s = Math.abs(Math.sin(rad));
      // Aspect der rotierten Bounding-Box (auf dem orientierten Frame).
      const r = (aEff * c + s) / (aEff * s + c);
      // Größter Kasten mit Aspect r, der in aw×ah passt (object-fit:
      // contain auf die Bounding-Box).
      let sw: number;
      let sh: number;
      if (aw / ah >= r) {
        sh = ah;
        sw = ah * r;
      } else {
        sw = aw;
        sh = aw / r;
      }
      // ``contain``-Masse des **unrotierten** Bildes (natürliches Aspect a)
      // in diesem Kasten — so wird das ``<img>`` von CSS gerendert, BEVOR
      // der CSS-Transform (Quarter+Flip+Fein-Rotation) greift.
      let dw: number;
      let dh: number;
      if (a >= 1) {
        dw = sw;
        dh = sw / a;
      } else {
        dh = sh;
        dw = sh * a;
      }
      // Der 90°/270°-Quarter im CSS-Transform tauscht die Fussabdruck-Achsen, BEVOR die
      // Fein-Rotation die Bounding-Box aufzieht. Flips sind reine Spiegelungen (kein
      // Größen-Effekt) und bleiben hier außen vor.
      const fw = quarterOdd ? dh : dw;
      const fh = quarterOdd ? dw : dh;
      const bbw = fw * c + fh * s;
      const bbh = fw * s + fh * c;
      const scale = Math.min(sw / bbw, sh / bbh);
      setStageLayout((prev) =>
        prev !== null &&
        Math.abs(prev.w - sw) < 0.5 &&
        Math.abs(prev.h - sh) < 0.5 &&
        Math.abs(prev.scale - scale) < 0.001 &&
        Math.abs(prev.imgW - dw) < 0.5 &&
        Math.abs(prev.imgH - dh) < 0.5
          ? prev
          : { w: sw, h: sh, scale, imgW: dw, imgH: dh },
      );
    };
    // Erst-Berechnung (ResizeObserver feuert zwar gleich, aber so ist der
    // erste Paint schon korrekt). ``clientWidth`` enthält das Padding —
    // wir ziehen es ab, um die Content-Box zu treffen.
    const cs = getComputedStyle(wrap);
    const px = parseFloat(cs.paddingLeft) + parseFloat(cs.paddingRight);
    const py = parseFloat(cs.paddingTop) + parseFloat(cs.paddingBottom);
    recompute(wrap.clientWidth - px, wrap.clientHeight - py);
    const ro = new ResizeObserver((entries) => {
      for (const e of entries) {
        recompute(e.contentRect.width, e.contentRect.height);
      }
    });
    ro.observe(wrap);
    return () => {
      ro.disconnect();
    };
  }, [rotateDraft, imageShape, compareSlotPath, quarterOdd]);

  // Zoom/Pan auf contain zurücksetzen, sobald sich die gezeigte Geometrie ändert:
  // Eintrag-Wechsel, Fein-Rotation, 90°-Quarter, Flip, Crop oder ein Wechsel des Anzeige-Modus
  // (Tiling/Compare/Crop-Tool). Ohne diesen Reset „springt" die Ansicht, weil die alte
  // Nutzer-Transform auf eine völlig andere Stage zeigt.
  const cropKey =
    ops?.crop != null
      ? `${ops.crop.x},${ops.crop.y},${ops.crop.w},${ops.crop.h}`
      : 'none';
  useEffect(() => {
    setUserZoom(1);
    setUserPan({ x: 0, y: 0 });
  }, [
    selectedAbsolutePath,
    rotateDraft,
    previewQuarter,
    previewFlipH,
    previewFlipV,
    cropKey,
    tilingMode,
    compareSlotPath,
    cropActive,
  ]);

  // Mausrad-Zoom mit Fokuspunkt = Cursor (Muster aus ``PreviewCompare``, aber lokaler State).
  // Nativer, NICHT-passiver Listener, damit ``preventDefault`` das Pane-Scrollen sicher
  // unterbindet (React-``onWheel`` ist je nach Browser passiv). Gegated: nur in der Einzelansicht
  // (kein Compare/Tiling), nicht während das Crop-Tool aktiv ist (dessen Drag-Mathematik rechnet
  // 1:1, ein Zoom würde sie verzerren), und erst wenn eine Stage gemessen ist. Live-Werte aus
  // ``userViewRef``.
  const zoomEnabled =
    compareSlotPath === null && !tilingMode && !cropActive && stageLayout !== null;
  useEffect(() => {
    const wrap = previewWrapRef.current;
    if (wrap === null || !zoomEnabled) return;
    const onWheel = (event: WheelEvent) => {
      event.preventDefault();
      const rect = wrap.getBoundingClientRect();
      // Fokuspunkt relativ zur Wrap-Box. Der wenige-px-Versatz durch
      // Border/Padding (spacing-1) ist für den Zoom-Fokus vernachlässigbar.
      const mouse = { x: event.clientX - rect.left, y: event.clientY - rect.top };
      const v = userViewRef.current;
      const step = event.deltaY < 0 ? WHEEL_ZOOM_STEP : 1 / WHEEL_ZOOM_STEP;
      const newZoom = Math.max(
        USER_MIN_ZOOM,
        Math.min(USER_MAX_ZOOM, v.zoom * step),
      );
      if (newZoom === v.zoom) return;
      // Auf contain (Untergrenze) zurück → Pan ebenfalls nullen, sonst
      // bliebe das Bild verschoben „kleben".
      if (newZoom === USER_MIN_ZOOM) {
        setUserZoom(1);
        setUserPan({ x: 0, y: 0 });
        return;
      }
      const newPan = zoomAtPoint(
        v.zoom,
        newZoom,
        { x: v.panX, y: v.panY },
        mouse,
      );
      setUserZoom(newZoom);
      setUserPan({ x: newPan.x, y: newPan.y });
    };
    wrap.addEventListener('wheel', onWheel, { passive: false });
    return () => {
      wrap.removeEventListener('wheel', onWheel);
    };
  }, [zoomEnabled]);

  // Laufenden Drag-Pan beim Unmount sauber abräumen.
  useEffect(() => {
    return () => {
      const d = panDragRef.current;
      if (d !== null) {
        if (d.rafId !== null) window.cancelAnimationFrame(d.rafId);
        window.removeEventListener('mousemove', handlePanMove);
        window.removeEventListener('mouseup', handlePanUp);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Der ``selectedEntry === null``-Guard steht jetzt WEITER UNTEN (nach ``contentBounds`` +
  // Re-Klemm-Effect), damit alle Hooks bei jedem Render in gleicher Reihenfolge laufen
  // (Rules-of-Hooks). Die folgenden reinen Berechnungen sind ``selectedEntry``-null-sicher.
  const isCompare = compareSlotPath !== null;

  // Die Backend-Vorschau ist nur sinnvoll, wenn ein Füll-Modus aktiv ist (``lama`` einseitig,
  // ``mirror`` Spiegel-Kontext ODER ``quilting`` echte Patches) UND eine echte Rotation vorliegt
  // (sonst gibt es keine Voids).
  const lamaModeActive =
    ops?.fill_voids === 'lama' ||
    ops?.fill_voids === 'mirror' ||
    ops?.fill_voids === 'quilting';
  // Aktiver Füll-Modus; geht in Render UND in den Invalidations-Key der
  // Vorschau ein (Default 'lama', wenn kein Füll-Modus aktiv ist).
  const kiFillMode: 'lama' | 'mirror' | 'quilting' =
    ops?.fill_voids === 'mirror'
      ? 'mirror'
      : ops?.fill_voids === 'quilting'
        ? 'quilting'
        : 'lama';
  // Quilting läuft ohne KI-Modell (kein „~30 s Modell-Load", deterministisch). Der frühere
  // ``isQuiltingMode`` unterschied nur die Labels des entfernten Render-Buttons; die
  // Q/KI-Unterscheidung steht jetzt an den Füll-Buttons (PrepZone, Tooltips).
  const canRenderLamaPreview = lamaModeActive && rotateDraft !== 0;
  // Fix (Bug „Vorschau veraltet" nach Lücken füllen (Q)): Die Frische gegen das **committete**
  // ``ops`` prüfen — eine einzige Quelle — statt den Roh-Draft ``rotateDraft`` direkt zu
  // vergleichen. ``rotateDraft`` ist der Live-Slider/ Overlay-Wert und weicht nur **während eines
  // aktiven Ziehens** vom committeten Winkel ab; der ``rotateSettled``-Guard blendet die gebackene
  // Vorschau genau dann aus (→ Live-CSS-Rotation), sonst bleibt sie frisch, solange Winkel + Modus
  // zum gebackenen Stand passen. So invalidieren interne Re-Renders (Crop-Re-Klamm,
  // Vorschau-``onLoad`` des großen PNGs) die Vorschau nicht mehr fälschlich, während der lange
  // Q-Render läuft. ``kiFillMode``/``previewQuarter``/ ``previewFlip*`` kommen ohnehin schon aus
  // ``ops``.
  const committedRotate = ops?.rotate_deg ?? 0;
  const rotateSettled = rotateDraft === committedRotate;
  const lamaPreviewFresh =
    lamaPreview !== null &&
    rotateSettled &&
    lamaPreview.forPath === selectedEntry?.absolute_path &&
    lamaPreview.forRotate === committedRotate &&
    lamaPreview.forFillVoids === kiFillMode &&
    lamaPreview.forQuarter === previewQuarter &&
    lamaPreview.forFlipH === previewFlipH &&
    lamaPreview.forFlipV === previewFlipV;
  // ``forCrop`` ist KEIN Frische-Kriterium mehr: der Füll-Render ist jetzt ungeschnitten
  // (crop:null), also invalidiert ein geänderter Crop ihn nicht — der Crop wird erst beim
  // Speichern/Send-To angewandt.
  const showLamaPreview = !isCompare && !tilingMode && lamaPreviewFresh;

  // Stage und Scale für die CSS-rotierte Live-Vorschau.
  //
  // Idee: der Vorschau-Rahmen wird auf das Aspect der post-Rotations-
  // Bounding-Box gesetzt, dann fasst er die rotierte Textur tight ein —
  // keine schwarzen Streifen mehr links/rechts. LaMa muss später nur
  // noch die 4 echten Eck-Dreiecke füllen, nicht zusätzlichen Leerraum.
  //
  // Geometrie: ein (Wr × Hr)-Bild rotiert um θ hat die Bounding-Box
  // (Wr·|cos|+Hr·|sin|) × (Wr·|sin|+Hr·|cos|). Daraus ergibt sich
  // ``rotatedBoxAspect`` und — weil die Stage nun aspect-aware ist — ein
  // geschlossener Scale-Faktor, der beide Seiten exakt füllt. Die Fall-
  // unterscheidung landscape/portrait entsteht daraus, welche Seite der
  // Quelle zuerst gegen die Stage stößt (vgl. CSS object-fit: contain).
  const rotateRad = (rotateDraft * Math.PI) / 180;
  const rotCos = Math.abs(Math.cos(rotateRad));
  const rotSin = Math.abs(Math.sin(rotateRad));
  const naturalAspect =
    imageShape !== null && imageShape.h > 0
      ? imageShape.w / imageShape.h
      : 1;
  // Die Fein-Rotation läuft auf dem orientierten Frame: bei 90°/270° ist das Aspect invertiert
  // (W/H getauscht). Nur dieser Wert geht in die Stage-Bounding-Box (Fallback-aspectRatio vor der
  // Messung + der gebackene KI/Q-Vorschau, dessen PNG bereits dieses Aspect hat).
  const previewAspect = quarterOdd ? 1 / naturalAspect : naturalAspect;
  const rotatedBoxAspect =
    (previewAspect * rotCos + rotSin) /
    (previewAspect * rotSin + rotCos);
  const rotateFitScale =
    previewAspect >= 1
      ? previewAspect / (previewAspect * rotCos + rotSin)
      : 1 / (previewAspect * rotSin + rotCos);

  // Schwarz-freie Klemm-Region: wird der gefüllte Render gezeigt (kein Schwarz), ist die ganze
  // Bühne frei; sonst das größte achsen-parallele Rechteck im gedrehten Bild.
  // ``cropContentBounds`` deckt ``rotate_deg == 0`` selbst ab (→ ganze Bühne). Stabil memoisiert,
  // damit der Re-Klemm-Effect unten nicht bei jedem Render feuert.
  const contentBounds: CropRect = useMemo(
    () =>
      showLamaPreview
        ? { x: 0, y: 0, w: 1, h: 1 }
        : cropContentBounds(rotateDraft, previewAspect),
    [showLamaPreview, rotateDraft, previewAspect],
  );

  // Re-Klemm-Regel: ändert sich die Region (Rotation / Füll-Zustand), wird ein bereits
  // **committeter** Crop in die neuen Bounds geschoben/geschrumpft, statt im Schwarzen stehen zu
  // bleiben. Nur bei echter Abweichung committen → kein Render-Loop (cropEq-Guard). Der reine
  // Anzeige-Clamp (``cropForOverlay``) deckt zusätzlich den noch nicht committeten Draft ab.
  // Steht VOR dem ``selectedEntry``-Guard (Hooks-Regel) und prüft selbst auf null.
  const committedCrop = ops?.crop ?? null;
  useEffect(() => {
    if (selectedEntry === null || committedCrop === null) return;
    const clamped = clampCropToBounds(committedCrop, contentBounds);
    if (!cropEq(clamped, committedCrop)) {
      setPrepCropDraft(clamped);
      // Das aktuelle ``ops`` FRISCH aus dem Store lesen, nicht aus der (eslint-disabled) Closure.
      // Sonst kann ein veraltetes/leeres Closure-``ops`` beim ``showLamaPreview``-Flip am
      // Render-Ende ``fill_voids='quilting'`` mit ``defaultPrepOps()``'s ``'reflect'``
      // überschreiben → ``kiFillMode`` kippt auf ``'lama'`` und die gerade gefüllte Vorschau gilt
      // fälschlich als „veraltet". Hier ändert sich ausschließlich ``crop``; ist gar kein ``ops``
      // mehr gesetzt (gelöscht), gibt es nichts mehr zu re-klemmen → still bailen.
      const freshOps =
        useLibraryStore.getState().prepOps[selectedEntry.absolute_path];
      if (freshOps === undefined) return;
      setPrepOps(selectedEntry.absolute_path, { ...freshOps, crop: clamped });
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [contentBounds, committedCrop, selectedEntry?.absolute_path]);

  if (selectedEntry === null) {
    return (
      <div className={styles.detailPane}>
        <div className={styles.detailEmpty}>Wählen Sie eine Textur.</div>
      </div>
    );
  }

  // Der Render wird jetzt direkt von den Füll-Buttons (PrepZone) ausgelöst. Das ``override``
  // reicht den Ziel-Modus + Winkel **explizit** herein, um die Stale-Closure-Falle zu umgehen:
  // direkt nach ``setPrepOps`` in PrepZone hat dieser Komponenten-Render ``ops`` (→
  // ``kiFillMode``) noch nicht aktualisiert, der Closure-Wert wäre veraltet. Ohne Override (z. B.
  // ein evtl. künftiger interner Aufruf) gelten die State-Werte wie bisher.
  const handleLamaPreviewRender = async (override?: {
    fillMode: 'lama' | 'mirror' | 'quilting';
    rotateDeg: number;
  }): Promise<void> => {
    if (baseImageUrl === null) return;
    const effectiveFillMode = override?.fillMode ?? kiFillMode;
    const effectiveRotate = override?.rotateDeg ?? rotateDraft;
    // Render-Voraussetzung an den **effektiven** Werten prüfen (nicht am
    // möglicherweise veralteten ``canRenderLamaPreview``): ein Füll-Modus
    // (mirror/quilting/lama) UND eine echte Rotation. Die PrepZone-Gating-
    // Logik lässt die Füll-Buttons ohnehin nur bei ``rotate_deg != 0`` zu.
    if (effectiveRotate === 0) return;
    const token = ++lamaRenderTokenRef.current;
    setLamaPreviewLoading(true);
    setLamaPreviewError(null);
    setLamaPreviewProgress(null);
    // Voll-Auflösung: das Backend verarbeitet die Originaldatei (nicht mehr das
    // 1024er-Thumbnail). Bei einem 4000²-Original sind das ~30-40 LaMa-Tiles plus der
    // Erst-Lade-Spike (~30 s Modell laden). Timeout darum auf 600 s; danach kommt eine klare
    // Fehlermeldung statt einem generischen „Failed to fetch", wenn die Tauri/WebView-Verbindung
    // stillschweigend abläuft.
    const timeoutMs = 600_000;
    const controller = new AbortController();
    // Controller für den „Abbrechen"-Button erreichbar machen und das Cancel-Flag für diesen Lauf
    // zurücksetzen.
    lamaAbortRef.current = controller;
    lamaCancelledRef.current = false;
    const timeoutId = setTimeout(() => controller.abort(), timeoutMs);
    try {
      // Kein Thumbnail-Fetch mehr: wir schicken nur den ``source_path`` des Library-Eintrags, der
      // Server liest das Original voll-aufloesend von der Platte (Library-Wurzel-validiert).
      const renderOps: PrepOperations = {
        // Verlustfreie Ausricht-Ops aus dem aktiven Stand übernehmen, damit der gebackene
        // KI/Q-Render dieselbe Drehung/ Spiegelung zeigt wie die CSS-Vorschau (sonst divergieren
        // beide).
        ...(ops ?? defaultPrepOps()),
        rotate_deg: effectiveRotate,
        // Mit dem aktiven KI-Modus rendern (lama oder mirror), nicht hart 'lama'.
        // ``effectiveFillMode`` kommt vom Füll-Button-Override (frisch), sonst aus dem
        // Komponenten-State.
        fill_voids: effectiveFillMode,
        // Füll-Render vom Crop ENTKOPPELN: die gefüllte **volle** Leinwand rendern, NICHT
        // geschnitten. Nur so kann das Crop-Overlay über dem gefüllten Bild liegen und ein noch
        // ungeschnittenes Bild bedienen. Der Crop bleibt nicht-destruktiv Teil von ``ops`` und
        // wird erst beim Speichern/Send-To angewandt.
        crop: null,
      };
      // Job-basierter Füll-Render mit echtem Fortschritt (``runPrepFillJob`` statt synchronem
      // ``postPrep``). Der ``onProgress``-Callback (token-gated gegen überholte Läufe) speist
      // die determinierte ``<progress>``-Bar. Render-Quelle umschalten: liegt ein Arbeitsbild vor,
      // rendert das Backend aus dem In-Memory-Blob (Multipart ``source``), sonst wie bisher aus
      // ``source_path`` (Original auf der Platte).
      const onProgress = (current: number, total: number): void => {
        if (token === lamaRenderTokenRef.current) {
          setLamaPreviewProgress({ current, total });
        }
      };
      const rendered =
        workingImage !== null
          ? await runPrepFillJob({
              sourceBlob: workingImage.blob,
              sourceFilename: selectedEntry.filename,
              ops: renderOps,
              signal: controller.signal,
              onProgress,
            })
          : await runPrepFillJob({
              sourceBlob: null,
              sourceFilename: selectedEntry.filename,
              ops: renderOps,
              sourcePath: selectedEntry.absolute_path,
              signal: controller.signal,
              onProgress,
            });
      if (token !== lamaRenderTokenRef.current) {
        // Ein neuer Render-Klick hat unsere Anfrage überholt — verwerfen.
        return;
      }
      const url = URL.createObjectURL(rendered);
      setLamaPreview((prev) => {
        if (prev !== null) {
          try {
            URL.revokeObjectURL(prev.url);
          } catch {
            /* nothing */
          }
        }
        return {
          url,
          forPath: selectedEntry.absolute_path,
          // Die Frische-Schlüssel an den **effektiven** Render-Werten festmachen: nach dem
          // Füll-Button-Commit holt ``ops`` (→ State) auf, sodass die Vorschau dann als „frisch"
          // gilt (kein sofortiges „veraltet" durch die Override-/State-Diskrepanz).
          forRotate: effectiveRotate,
          forFillVoids: effectiveFillMode,
          forQuarter: previewQuarter,
          forFlipH: previewFlipH,
          forFlipV: previewFlipV,
        };
      });
    } catch (err) {
      if (token !== lamaRenderTokenRef.current) return;
      let detail: string;
      if (err instanceof DOMException && err.name === 'AbortError') {
        // Nutzer-Abbruch (Button): still zurück auf idle, kein Fehler-Toast. Das ``finally`` setzt
        // ``lamaPreviewLoading`` zurück.
        if (lamaCancelledRef.current) return;
        detail = `Timeout nach ${Math.round(timeoutMs / 1000)} s. Backend antwortet nicht — Logs prüfen.`;
      } else if (err instanceof TypeError) {
        // ``TypeError: Failed to fetch`` ist der Netzwerk-Level-Fehler:
        // Backend nicht erreichbar (gestorben, Port-Drift, CORS-Block).
        detail = `${err.message}. Backend nicht erreichbar — Prozess noch aktiv?`;
      } else {
        detail = err instanceof Error ? err.message : String(err);
      }
      setLamaPreviewError(`KI-Füllung: ${detail}`);
    } finally {
      clearTimeout(timeoutId);
      if (token === lamaRenderTokenRef.current) {
        setLamaPreviewLoading(false);
        setLamaPreviewProgress(null);
      }
    }
  };

  // „Abbrechen": laufende Berechnung sofort stoppen. ``cancelledRef`` markiert den Abbruch als
  // Nutzer-Aktion, sodass der AbortError-Zweig oben still auf idle zurückfällt (kein
  // Fehler-Toast). Das Backend rechnet eine bereits gestartete Anfrage evtl. zu Ende, das Resultat
  // wird verworfen — kein State-Leak.
  const cancelRender = (): void => {
    lamaCancelledRef.current = true;
    lamaAbortRef.current?.abort();
  };

  // „Ergebnis verwerfen": zurück zum Original. Wirft das fertige Resultat (KI **und** Q schreiben
  // ``lamaPreview``) weg — Object-URL revoken — und setzt alle Prep-Ops + Drafts auf Identity
  // zurück (frühere PrepZone-„Verwerfen"-Funktion). Der Token-Bump entwertet einen evtl. noch
  // laufenden Render-Callback, sodass er kein neues Resultat mehr setzt.
  const handleDiscardResult = (): void => {
    lamaRenderTokenRef.current++;
    setLamaPreview((prev) => {
      if (prev !== null) {
        try {
          URL.revokeObjectURL(prev.url);
        } catch {
          /* nothing */
        }
      }
      return null;
    });
    setLamaPreviewError(null);
    setBakeError(null);
    clearPrepOps(selectedEntry.absolute_path);
    setPrepRotateDraft(0);
    setCropActive(false);
    setPrepCropDraft(null);
    // „Ergebnis verwerfen" geht aufs **Original** zurück: das Arbeitsbild (letzter Bake) ebenfalls
    // verwerfen (url-Revoke via Effekt).
    setWorkingImage(null);
  };

  // „Anwenden (einbacken)": rendert den aktuellen Vorschau-Stand (Ausrichtung + Füllung +
  // Zuschnitt) **voll-auflösend** in einen neuen Basis-Blob (Arbeitsbild) im Speicher, vergisst
  // die Ops und passt neu ein. Danach sind die Befehle unabhängig — beliebige Reihenfolge auf dem
  // gebackenen Bild. Schreibt NICHT auf Platte. Quelle = Arbeitsbild-Blob (ab dem 2. Bake) oder
  // Original-``source_path`` (1. Bake). Eine frische, ungeschnittene KI/Q-Vorschau wird
  // wiederverwendet (schon voll-auflösend).
  const handleApplyFlatten = async (): Promise<void> => {
    if (selectedEntry === null) return;
    const currentOps = ops ?? defaultPrepOps();
    if (prepOpsAreIdentity(currentOps)) return; // nichts zu backen
    setBaking(true);
    setBakeError(null);
    // Abort wiederverwenden: der Füll-Bake kann 1–2 min dauern.
    const controller = new AbortController();
    lamaAbortRef.current = controller;
    lamaCancelledRef.current = false;
    try {
      let finalBlob: Blob;
      if (
        showLamaPreview &&
        lamaPreview !== null &&
        (currentOps.crop ?? null) === null
      ) {
        // Frische, ungeschnittene KI/Q-Vorschau == Endresultat → Bytes
        // wiederverwenden (kein zweiter Voll-Render).
        finalBlob = await fetch(lamaPreview.url).then((r) => r.blob());
      } else {
        finalBlob =
          workingImage !== null
            ? await postPrep(
                workingImage.blob,
                selectedEntry.filename,
                currentOps,
                controller.signal,
              )
            : await postPrep(
                null,
                selectedEntry.filename,
                currentOps,
                controller.signal,
                selectedEntry.absolute_path,
              );
      }
      // Arbeitsbild setzen (alten ``blob:`` gibt der Revoke-Effekt frei).
      const url = URL.createObjectURL(finalBlob);
      setWorkingImage({ url, blob: finalBlob });
      // Zustand vergessen: laufende Render-Callbacks entwerten, Vorschau-Blob
      // revoken, Ops + Drafts auf Identität. Das neue ``<img>`` (Arbeitsbild,
      // Identity-Ops) feuert ``onLoad`` → ``imageShape`` = gebackene Dimension
      // → ``stageLayout`` passt automatisch neu ein („auszoomen").
      lamaRenderTokenRef.current++;
      setLamaPreview((prev) => {
        if (prev !== null) {
          try {
            URL.revokeObjectURL(prev.url);
          } catch {
            /* nothing */
          }
        }
        return null;
      });
      setLamaPreviewError(null);
      clearPrepOps(selectedEntry.absolute_path);
      setPrepRotateDraft(0);
      setCropActive(false);
      setPrepCropDraft(null);
    } catch (err) {
      // Nutzer-Abbruch (Button): still auf idle (kein Fehler-Toast).
      if (
        err instanceof DOMException &&
        err.name === 'AbortError' &&
        lamaCancelledRef.current
      ) {
        return;
      }
      setBakeError(err instanceof Error ? err.message : String(err));
    } finally {
      setBaking(false);
    }
  };

  // Save-Buttons sind nur aktiv, wenn die Ops ein vom Original abweichendes Resultat erzeugen. Bei
  // Identität disabled + Tooltip.
  const saveIsIdentity = prepOpsAreIdentity(ops);
  // Speicherbar, sobald ein vom Original abweichendes Resultat vorliegt: offene Ops ODER ein
  // gebackenes Arbeitsbild (dessen Ops nach dem Bake wieder identisch sind, das Bild aber bereits
  // abweicht).
  const canSave = !saveIsIdentity || workingImage !== null;

  // Liegt eine FRISCHE KI/Quilting-Vorschau vor, ihre schon voll- auflösend gerenderten Bytes
  // wiederverwenden statt server-seitig 1–2 min neu zu rendern. ``lamaPreview.url`` ist eine
  // same-origin blob:-URL (kein CORS-Cache-Thema, vgl. [[feedback-cors-cache-partition]] — das
  // betraf ``previewUrl``, nicht diese Object-URL). Schlägt der Fetch fehl, rendert das Backend
  // aus den Ops neu.
  const freshRenderedBlobForSave = async (): Promise<Blob | null> => {
    // 1. Frische, ungeschnittene KI/Q-Vorschau == Endresultat (schon voll- auflösend) → Bytes
    //    wiederverwenden. Der Füll-Render ist seit der Crop-Entkopplung UNGESCHNITTEN;
    //    ``postPrepSave`` wendet auf einen ``rendered``-Blob KEINEN Crop an. Liegt ein Crop vor,
    //    NICHT wiederverwenden (sonst ginge der Zuschnitt verloren) → unten neu rendern bzw. dem
    //    Backend überlassen.
    if (showLamaPreview && lamaPreview !== null && (ops?.crop ?? null) === null) {
      try {
        return await fetch(lamaPreview.url).then((r) => r.blob());
      } catch {
        /* Fallthrough — unten neu rendern / Backend aus Ops. */
      }
    }
    // 2. Liegt ein Arbeitsbild vor, kann das Backend es NICHT von der Platte lesen
    //    (``source_path`` zeigt aufs Original). Also hier rendern: bei Identität (frisch gebacken,
    //    keine offenen Ops) den Blob direkt durchreichen, sonst voll-auflösend aus Blob + Ops
    //    (inkl. Crop).
    if (workingImage !== null) {
      if (saveIsIdentity) return workingImage.blob;
      return await postPrep(
        workingImage.blob,
        selectedEntry?.filename ?? 'working.png',
        ops ?? defaultPrepOps(),
      );
    }
    // 3. Kein Arbeitsbild, keine wiederverwendbare Vorschau → das Backend
    //    rendert aus ``source_path`` + Ops (inkl. Crop).
    return null;
  };

  const handleSaveTo = async (savePath: string): Promise<boolean> => {
    if (selectedEntry === null) return false;
    // Speicherbar, sobald es ein abweichendes Resultat gibt: offene Ops ODER ein gebackenes
    // Arbeitsbild (dessen Ops nach dem Bake identisch sind).
    if (ops === undefined && workingImage === null) return false;
    setSaving(true);
    setSaveError(null);
    setSaveMsg(null);
    try {
      const rendered = await freshRenderedBlobForSave();
      const result = await postPrepSave(
        savePath,
        ops ?? defaultPrepOps(),
        selectedEntry.absolute_path,
        rendered,
      );
      setSaveMsg(`Gespeichert: ${result.saved_path}`);
      return true;
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
      return false;
    } finally {
      setSaving(false);
    }
  };

  // Nach Erfolg die Library explizit neu einlesen, damit das Grid ohne Fokuswechsel die neue mtime
  // sieht.
  const handleSaveOverwrite = async (): Promise<void> => {
    if (selectedEntry === null) return;
    // Der native Dialog-Schritt (``invoke``) liegt VOR ``handleSaveTo`` und damit außerhalb
    // dessen try/catch. Wirft er (z. B. Plugin-/ACL-Fehler), würde der ``void``-Aufrufer den
    // Reject verschlucken → „nichts passiert". Daher hier abfangen und sichtbar in ``saveError``
    // schreiben.
    let ok: boolean;
    try {
      ok = await confirmOverwrite(selectedEntry.absolute_path);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
      return;
    }
    if (!ok) return;
    const saved = await handleSaveTo(selectedEntry.absolute_path);
    if (!saved) return;
    const folderPath = useLibraryStore.getState().folderPath;
    if (folderPath !== null) {
      try {
        const { folderPath: resolved, entries } = await openLibraryAt(folderPath);
        useLibraryStore.getState().setOpenFolderResult(resolved, entries);
      } catch {
        /* Best-Effort — der Fokus-Trigger fängt es sonst. */
      }
    }
    // Nach dem Überschreiben IST die Originaldatei das Resultat. Die Prep-Ops, das gebackene
    // Vorschau-Bild UND das Arbeitsbild auf das (frisch eingelesene) Original zurücksetzen, sonst
    // legt die Vorschau Rotation/Crop ein ZWEITES Mal über die bereits geschnittene Datei (sah
    // aus, als hätte der Zuschnitt nicht gegriffen). ``handleDiscardResult`` macht genau diesen
    // Clean-up (ops + Drafts + Vorschau-Blob + Arbeitsbild revoken/zuruecksetzen). Nur bei
    // „Speichern" (Original überschreiben), NICHT bei „Speichern unter…" (dort bleibt das
    // Original unverändert → Ops/Arbeitsbild bleiben fürs Weiterarbeiten).
    handleDiscardResult();
  };

  // „Speichern unter…" → nativer Save-Dialog → freier Pfad. Abbruch = No-op.
  const handleSaveAs = async (): Promise<void> => {
    if (selectedEntry === null) return;
    const defaultName = `${stemFromFilename(selectedEntry.filename)}_prep.png`;
    // Wie ``handleSaveOverwrite``: der native Save-Dialog liegt vor ``handleSaveTo``; einen Reject
    // sichtbar machen statt vom ``void`` schlucken.
    let path: string | null;
    try {
      path = await pickSavePathViaTauri(defaultName);
    } catch (err) {
      setSaveError(err instanceof Error ? err.message : String(err));
      return;
    }
    if (path === null) return;
    await handleSaveTo(path);
  };

  // Crop-Overlay-Verdrahtung. Der Rahmen rendert aus dem Live-Draft (falls vorhanden), sonst dem
  // gespeicherten ``crop``, sonst dem zentrierten Default. Live-Drag schreibt nur den Draft; bei
  // MouseUp committet ``crop`` in ``prepOps`` (immer non-identity, daher direkt über
  // ``setPrepOps`` — der Identity-Auto-Clear ist nur für das Crop-AUS in PrepZone relevant). Der
  // angezeigte Rahmen wird auf die schwarz-freie Region geklemmt, damit er nie ins Schwarze ragt
  // (auch vor dem ersten Drag, z. B. wenn der 80 %-Default größer als das gedrehte Innenrechteck
  // ist).
  const cropForOverlay: CropRect = clampCropToBounds(
    prepCropDraft ?? ops?.crop ?? defaultCropRect(),
    contentBounds,
  );
  const handleCropDraft = (c: CropRect): void => {
    setPrepCropDraft(c);
  };
  const handleCropCommit = (c: CropRect): void => {
    setPrepCropDraft(c);
    const current = ops ?? defaultPrepOps();
    setPrepOps(selectedEntry.absolute_path, { ...current, crop: c });
  };
  // Overlay liegt jetzt AUCH über dem gefüllten KI/Q-Render (``!showLamaPreview`` entfernt). Ist
  // dieser Render ungeschnitten und teilt die ``stageLayout``-Geometrie der Live-Vorschau, also
  // mappen die Crop-Fraktionen 1:1 — der Rahmen schneidet damit das gefüllte (erweiterte) Bild.
  // Voraussetzung bleibt: Tool aktiv, gemessene Bühne, kein Vergleichs-/Kachel-Modus.
  const showCropOverlay =
    cropActive && !isCompare && !tilingMode && stageLayout !== null;

  // Drag-Pan (nur sinnvoll, sobald über contain hinaus gezoomt). Drei-Phasen-Muster wie
  // ``PreviewCompare``: rAF-gedrosselt imperativ die Transform setzen, Endwert bei MouseUp in den
  // State committen.
  const applyPanTransform = (): void => {
    const d = panDragRef.current;
    if (d === null) return;
    d.rafId = null;
    if (zoomLayerRef.current !== null) {
      zoomLayerRef.current.style.transform = buildUserTransform(
        d.pendingX,
        d.pendingY,
        userViewRef.current.zoom,
      );
    }
  };
  const handlePanMove = (event: MouseEvent): void => {
    const d = panDragRef.current;
    if (d === null) return;
    d.pendingX = d.startPanX + (event.clientX - d.startMouseX);
    d.pendingY = d.startPanY + (event.clientY - d.startMouseY);
    if (d.rafId === null) {
      d.rafId = window.requestAnimationFrame(applyPanTransform);
    }
  };
  const handlePanUp = (): void => {
    const d = panDragRef.current;
    if (d === null) return;
    if (d.rafId !== null) window.cancelAnimationFrame(d.rafId);
    const finalX = d.pendingX;
    const finalY = d.pendingY;
    panDragRef.current = null;
    window.removeEventListener('mousemove', handlePanMove);
    window.removeEventListener('mouseup', handlePanUp);
    if (zoomLayerRef.current !== null) {
      zoomLayerRef.current.classList.remove(CLASS_ZOOM_GRABBING);
    }
    setUserPan({ x: finalX, y: finalY });
  };
  const handlePanMouseDown = (event: React.MouseEvent<HTMLDivElement>): void => {
    // Nur linke Maustaste; bei contain (zoom<=1) gibt es nichts zu pannen.
    if (event.button !== 0) return;
    const v = userViewRef.current;
    if (v.zoom <= USER_MIN_ZOOM) return;
    event.preventDefault();
    panDragRef.current = {
      startMouseX: event.clientX,
      startMouseY: event.clientY,
      startPanX: v.panX,
      startPanY: v.panY,
      rafId: null,
      pendingX: v.panX,
      pendingY: v.panY,
    };
    if (zoomLayerRef.current !== null) {
      zoomLayerRef.current.classList.add(CLASS_ZOOM_GRABBING);
    }
    window.addEventListener('mousemove', handlePanMove);
    window.addEventListener('mouseup', handlePanUp);
  };

  // Doppelklick: ist die Ansicht gezoomt/verschoben, auf contain zurücksetzen; sonst die
  // bestehende Aktion (im System-Bildbetrachter öffnen) beibehalten — sonst ginge diese verloren.
  const isUserZoomed = userZoom !== 1 || userPan.x !== 0 || userPan.y !== 0;
  const handlePreviewDoubleClick = (): void => {
    if (isUserZoomed) {
      setUserZoom(1);
      setUserPan({ x: 0, y: 0 });
      return;
    }
    void openInSystemViewer(selectedEntry.absolute_path).catch(
      (err: unknown) => {
        console.warn('openInSystemViewer fehlgeschlagen', err);
      },
    );
  };

  return (
    <div className={styles.detailPane}>
      <div className={styles.detailHeader}>
        <div className={styles.detailHeaderLeft}>
          <span className={styles.detailFilename} title={selectedEntry.absolute_path}>
            {selectedEntry.filename}
          </span>
          {/* Roh-Metadaten: Pixelmasse (aus imageShape, nach Bild-Load) · Dateigröße · Format.
              Größe + Format folgen dem **aktuellen Stand**: liegt nach einem Bake ein
              Arbeitsbild-Blob vor, kommen sie aus ``workingImage.blob`` (echte Groesse/MIME),
              sonst weiter aus ``selectedEntry`` (Original-Bytes/-Endung). px bleibt bewusst
              ``imageShape``. Sitzt inline in der Kopfzeile direkt neben dem Dateinamen. */}
          <div className={styles.detailMetaRow} data-testid="detail-meta">
            {imageShape !== null ? (
              <span className={styles.detailMetaItem}>
                {imageShape.w}×{imageShape.h} px
              </span>
            ) : (
              <span
                className={`${styles.detailMetaItem} ${styles.detailMetaPlaceholder}`}
              >
                … px
              </span>
            )}
            <span className={styles.detailMetaItem}>
              {formatFileSize(
                workingImage !== null
                  ? workingImage.blob.size
                  : selectedEntry.bytes,
              )}
            </span>
            {(workingImage !== null
              ? formatImageFormatFromMime(workingImage.blob.type)
              : formatImageFormat(selectedEntry.filename)) !== null && (
              <span className={styles.detailMetaItem}>
                {workingImage !== null
                  ? formatImageFormatFromMime(workingImage.blob.type)
                  : formatImageFormat(selectedEntry.filename)}
              </span>
            )}
          </div>
        </div>
        <div className={styles.detailHeaderRight}>
          {!isCompare && (
            <button
              type="button"
              className={[
                styles.toolbarToggle,
                tilingMode ? styles.toolbarToggleActive : '',
              ]
                .filter(Boolean)
                .join(' ')}
              onClick={() => setTilingMode((v) => !v)}
              disabled={baseImageUrl === null}
              title="2×2-Kachelung einblenden — sichtbare Nähte verraten nicht-nahtlose Texturen"
              aria-pressed={tilingMode}
            >
              Nahtlos prüfen
            </button>
          )}
        </div>
      </div>

      {isCompare ? (
        <ComparePane
          leftPath={selectedEntry.absolute_path}
          rightPath={compareSlotPath}
        />
      ) : (
        <div
          ref={previewWrapRef}
          className={styles.detailPreviewWrap}
          // Logik in ``handlePreviewDoubleClick``.
          onDoubleClick={handlePreviewDoubleClick}
          // Rechtsklick: WebView2-Default-Menü unterdrücken und das eigene flache Menü an der
          // Cursor-Position öffnen.
          onContextMenu={(e) => {
            e.preventDefault();
            setContextMenu({ x: e.clientX, y: e.clientY });
          }}
          title={
            isUserZoomed
              ? 'Doppelklick: Zoom zurücksetzen'
              : 'Doppelklick: im Systembildbetrachter öffnen'
          }
        >
          {baseImageUrl !== null ? (
            tilingMode ? (
              <div
                className={styles.detailPreviewTiled}
                style={{
                  backgroundImage: `url(${baseImageUrl})`,
                  backgroundRepeat: 'repeat',
                  backgroundSize: '50% 50%',
                }}
                role="img"
                aria-label={`${selectedEntry.filename} (2×2 Kachelung)`}
              />
            ) : (
              // Live-Vorschau: schwarzer Hintergrund-Container, damit die rotierten Eck-Dreiecke
              // sichtbar werden. CSS-Transform statt Backend-Rotation (60 fps, kein Roundtrip).
              // Wenn eine frische KI-Vorschau vorliegt, zeigen wir die bereits rotiert+gefüllt
              // aus dem Backend, ohne zusätzlichen CSS-Transform (die LaMa-Pipeline hat die
              // Rotation bereits eingebacken). Zoom/Pan-Schicht über der Rotations-Stage. Trägt
              // die äußere Nutzer-Transform; die Stage darunter behält ihre
              // contain-/Rotations-/Crop-Geometrie unverändert.
              <div
                ref={zoomLayerRef}
                data-testid="detail-zoom-layer"
                className={
                  userZoom > 1
                    ? `${styles.detailPreviewZoomLayer} ${styles.detailPreviewZoomLayerPannable}`
                    : styles.detailPreviewZoomLayer
                }
                style={{
                  transform: buildUserTransform(userPan.x, userPan.y, userZoom),
                }}
                onMouseDown={handlePanMouseDown}
              >
              <div
                className={styles.detailPreviewRotateStage}
                data-testid="detail-rotate-stage"
                style={{
                  ...(stageLayout !== null
                    ? { width: `${stageLayout.w}px`, height: `${stageLayout.h}px` }
                    : { aspectRatio: String(rotatedBoxAspect) }),
                }}
              >
                {showLamaPreview && lamaPreview !== null ? (
                  // Das gebackene LaMa-PNG ist der **expandierte** Bounding-Box-Frame (Rotation
                  // eingerendert), sein Aspect == ``rotatedBoxAspect``. Es darf ``imageShape``
                  // NICHT setzen: das muss die Original-Quellmasse (aus der Thumbnail-Vorschau)
                  // bleiben, sonst verrechnet sich ``rotatedBoxAspect`` (Doppel-Rotation) und
                  // PrepZone bekäme falsche Crop-Vorschlagsmasse.
                  <img
                    className={styles.detailPreview}
                    src={lamaPreview.url}
                    alt={`${selectedEntry.filename} (KI-gefüllt)`}
                  />
                ) : (
                  <img
                    className={styles.detailPreview}
                    // Schlimmer: es brach die „Nahtlos prüfen"-Kachelung. Die legt dieselbe URL
                    // per CSS ``background-image`` (immer no-cors) in den geteilten
                    // WebView2-Cache; das cors-Mode-``<img>`` davor erzeugt einen
                    // Cache-Mode-Mismatch → das Tiling-Bild lädt nicht → schwarzes Feld. Ohne das
                    // Attribut laden ``<img>`` und CSS-Hintergrund beide no-cors, gleiche
                    // Partition. Vgl. [[feedback-cors-cache-partition]]. ``baseImageUrl`` =
                    // Arbeitsbild-``blob:`` (nach einem Bake) oder das Thumbnail. ``onLoad``
                    // übernimmt die (gebackene) Dimension nach ``imageShape`` → Re-Fit.
                    src={baseImageUrl}
                    alt={selectedEntry.filename}
                    style={{
                      // Den Bild-Fussabdruck EXPLIZIT setzen (statt nur ``max-width/height:100%``,
                      // das nicht hochskaliert). So füllt das Thumbnail die gemessene Bühne
                      // exakt, auch bei extremer Aspect-Ratio (winzige Kurzseite) → kein schwarzer
                      // Letterbox-Rand zwischen Textur und Crop-Overlay. dw×dh hat Aspect ``a`` →
                      // keine Verzerrung. Vor der ersten Messung greift ``max-width/height``
                      // (CSS).
                      ...(stageLayout !== null
                        ? { width: `${stageLayout.imgW}px`, height: `${stageLayout.imgH}px` }
                        : {}),
                      // Scale aus der gemessenen Bühne (clippt nie); vor der ersten Messung der
                      // theoretische Wert als Fallback, damit der erste Paint schon passt.
                      // Transform-Komposition exakt in Backend-Reihenfolge. CSS wendet die Liste
                      // innen→außen an (rechts zuerst): scale(fit) → rotate(Quarter) →
                      // scale(Flip) → rotate(Fein). Inhaltlich also Quarter → Flip → Fein-Rotation
                      // — deckungsgleich zum ``oriented``-Frame in ``apply_prep``. Quarter (CSS
                      // positiv = im Uhrzeigersinn) matcht ``np.rot90(k=-q)``, Flip-H =
                      // ``scaleX(-1)`` = ``np.flip(axis=1)``.
                      transform: `rotate(${rotateDraft}deg) scale(${previewFlipH ? -1 : 1}, ${previewFlipV ? -1 : 1}) rotate(${previewQuarter * 90}deg) scale(${stageLayout?.scale ?? rotateFitScale})`,
                      transition: 'none',
                    }}
                    onLoad={(e) => {
                      const img = e.currentTarget;
                      setImageShape({ w: img.naturalWidth, h: img.naturalHeight });
                    }}
                  />
                )}
                {/* Crop-Overlay über der Live-Vorschau UND über dem gefüllten (ungeschnittenen)
                    KI/Q-Render. ``stageLayout`` ist in beiden Fällen dieselbe
                    post-Transform-Bounding-Box → Fraktionen mappen 1:1. ``contentBounds`` hält
                    den Rahmen aus dem Schwarzen. */}
                {showCropOverlay && stageLayout !== null && (
                  <CropOverlay
                    stageW={stageLayout.w}
                    stageH={stageLayout.h}
                    crop={cropForOverlay}
                    bounds={contentBounds}
                    onDraft={handleCropDraft}
                    onCommit={handleCropCommit}
                  />
                )}
                {/* Rotations-Gradskala im Canvas. Nur auf der Live-Basis-Vorschau und nur wenn
                    NICHT gecroppt wird (sonst kollidieren die Pointer-Events mit den Crop-Griffen)
                    und kein gefüllter Render (Q) angezeigt wird. */}
                {!showCropOverlay && !showLamaPreview && stageLayout !== null && (
                  <RotationScaleOverlay
                    value={rotateDraft}
                    min={MIN_ROTATE_DEG}
                    max={MAX_ROTATE_DEG}
                    onChange={setPrepRotateDraft}
                    onCommit={commitPrepRotate}
                  />
                )}
              </div>
              </div>
            )
          ) : (
            <div className={styles.detailPreviewPlaceholder}>Lade…</div>
          )}
        </div>
      )}

      {/* Eigenes Kontextmenü (flach). Liegt position:fixed an der Cursor-Position;
          ``selectedEntry`` ist hier garantiert gesetzt (Guard oben). */}
      {contextMenu !== null && (
        <LibraryContextMenu
          x={contextMenu.x}
          y={contextMenu.y}
          absolutePath={selectedEntry.absolute_path}
          onClose={() => setContextMenu(null)}
        />
      )}

      {/* Der separate „Vorschau anzeigen/aktualisieren"-Button ist entfernt: der Füll-Button
          (Q/KI) in der PrepZone löst den Render jetzt direkt aus. Diese Zeile bleibt als reine
          **Status-/Abbrechen-Zeile** („Abbrechen" bleibt erreichbar) + Lade-/
          Fehler-/Veraltet-Feedback, weiterhin gated auf ``canRenderLamaPreview``. */}
      {!isCompare && canRenderLamaPreview && (
        <div className={styles.detailLamaPreviewRow}>
          {/* „Abbrechen": nur während eines laufenden Renders. Stoppt die Berechnung sofort
              (Client-abort, Q und KI). */}
          {lamaPreviewLoading && (
            <button
              type="button"
              className={styles.prepButtonGhost}
              onClick={cancelRender}
              title="Laufende Berechnung sofort stoppen."
            >
              Abbrechen
            </button>
          )}
          {/* Der frühere ``<a download>`` (Browser-Download des KI/Q-Resultats) ist durch die
              „Speichern"/„Speichern unter…"- Buttons in der Aktions-Leiste ersetzt (nativer
              Save-Dialog, freier Pfad / Original überschreiben). */}
          {/* Echter Fortschritt für die Q-Füllung: der Job-basierte ``/prep-fill`` meldet
              ``(current, total)`` pro Patch-Box über den WebSocket. Liegt schon ein Tick vor,
              zeigt die Bar den determinierten Stand (``value``/``max``) + Prozent; bis zum ersten
              Tick bleibt sie indeterminate (kein ``value``). */}
          {lamaPreviewLoading && (
            <>
              {lamaPreviewProgress !== null && lamaPreviewProgress.total > 0 ? (
                <progress
                  className={styles.prepProgress}
                  aria-label="Lücken füllen läuft"
                  value={lamaPreviewProgress.current}
                  max={lamaPreviewProgress.total}
                />
              ) : (
                <progress
                  className={styles.prepProgress}
                  aria-label="Lücken füllen läuft"
                />
              )}
              <span className={styles.prepHint}>
                {lamaPreviewProgress !== null && lamaPreviewProgress.total > 0
                  ? `Lücken füllen — ${Math.round(
                      (lamaPreviewProgress.current / lamaPreviewProgress.total) * 100,
                    )} %`
                  : 'Lücken füllen — kann 1–2 min dauern.'}
              </span>
            </>
          )}
          {lamaPreviewError !== null && (
            <span className={styles.detailLamaPreviewError} title={lamaPreviewError}>
              Fehler: {lamaPreviewError}
            </span>
          )}
          {!lamaPreviewFresh && lamaPreview !== null && !lamaPreviewLoading && (
            <span className={styles.prepHint}>
              Vorschau veraltet — Rotation oder Füll-Modus hat sich
              seitdem geändert.
            </span>
          )}
        </div>
      )}

      {/* Backen-Status: eigener Spinner/Abbrechen + Fehler, getrennt von der KI/Q-Zeile (die ist
          auf ``canRenderLamaPreview`` gated und bei einem Crop-only-Bake bei ``rotate==0``
          ausgeblendet). */}
      {!isCompare && (baking || bakeError !== null) && (
        <div className={styles.detailLamaPreviewRow}>
          {baking && (
            <button
              type="button"
              className={styles.prepButtonGhost}
              onClick={cancelRender}
              title="Laufendes Einbacken sofort stoppen."
            >
              Abbrechen
            </button>
          )}
          {baking && (
            <span className={styles.prepHint}>
              Einbacken — Voll-Auflösung, kann 1–2 min dauern.
            </span>
          )}
          {bakeError !== null && (
            <span
              className={styles.detailLamaPreviewError}
              role="alert"
              title={bakeError}
            >
              Einbacken fehlgeschlagen: {bakeError}
            </span>
          )}
        </div>
      )}

      {/* Der Füll-Button (Q/KI) in der PrepZone löst den Render direkt aus. ``onRequestRender``
          reicht Modus + Winkel explizit herein (Stale-Closure-Schutz, s.
          ``handleLamaPreviewRender``). ``onApplyFlatten`` löst das destruktive Backen aus. */}
      {!isCompare && (
        <PrepZone
          onRequestRender={(req) => {
            void handleLamaPreviewRender(req);
          }}
          onApplyFlatten={() => {
            void handleApplyFlatten();
          }}
        />
      )}

      {/* „Ergebnis verwerfen": sichtbar, sobald es etwas zu verwerfen gibt — ein fertiges
          (KI/Q-)Resultat, gesetzte Prep-Ops ODER ein gebackenes Arbeitsbild. Klar getrennt vom
          „Abbrechen" (stoppt nur die laufende Berechnung). */}
      {!isCompare &&
        ((showLamaPreview && lamaPreview !== null) ||
          ops !== undefined ||
          workingImage !== null) && (
          <div className={styles.detailPrepActionsRow}>
            {/* „Speichern"-Label entfernt; die drei Buttons (Speichern · Speichern unter… ·
                Ergebnis verwerfen) erklären sich selbst. */}
            {/* „Speichern" (Original überschreiben, Format erhalten, mit Rückfrage) + „Speichern
                unter…" (nativer Dialog, freier Pfad). Nur aktiv, wenn die Ops ein abweichendes
                Resultat erzeugen; während des Schreibens disabled. */}
            <button
              type="button"
              className={styles.prepButton}
              onClick={() => void handleSaveOverwrite()}
              disabled={!canSave || saving}
              title={
                !canSave
                  ? 'Erst drehen / füllen / zuschneiden / einbacken — es gibt noch kein verändertes Resultat.'
                  : `Originaldatei „${selectedEntry.filename}" mit dem Prep-Resultat überschreiben (Format bleibt erhalten, mit Sicherheits-Rückfrage).`
              }
            >
              {saving ? 'Speichert…' : 'Speichern'}
            </button>
            <button
              type="button"
              className={styles.prepButton}
              onClick={() => void handleSaveAs()}
              disabled={!canSave || saving}
              title={
                !canSave
                  ? 'Erst drehen / füllen / zuschneiden / einbacken — es gibt noch kein verändertes Resultat.'
                  : 'Das Prep-Resultat voll-auflösend an einen frei gewählten Pfad speichern (nativer Dialog).'
              }
            >
              Speichern unter…
            </button>
            {saveMsg !== null && (
              <span className={styles.prepHint} title={saveMsg}>
                Gespeichert ✓
              </span>
            )}
            {saveError !== null && (
              <span
                className={styles.detailLamaPreviewError}
                role="alert"
                title={saveError}
              >
                Speichern fehlgeschlagen: {saveError}
              </span>
            )}
            <button
              type="button"
              className={styles.prepButtonGhost}
              onClick={handleDiscardResult}
              title="Fertiges Resultat verwerfen und alle Prep-Einstellungen zurück auf das Original setzen."
            >
              Ergebnis verwerfen
            </button>
          </div>
        )}
    </div>
  );
}
