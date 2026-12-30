// Einzelbild-Canvas mit Pan-Drag + Ctrl-Wheel-Zoom + Lazy-Download-Crossfade.
//
// Drag-Pattern: Drei Phasen.
//   1. ``mousedown`` auf dem Container: Drag-State in einer ``useRef``-Variable festhalten,
//      Window-Listener für ``mousemove``/``mouseup`` registrieren, ``.active``-Klasse am
//      ``<img>`` setzen (``will-change: transform``).
//   2. ``mousemove`` (Window): rAF-Throttle, schreibt
//      ``imgRef.style.transform`` direkt — **nicht** in den Store, um
//      Re-Render-Stürme zu vermeiden.
//   3. ``mouseup``: finalen Pan-Wert genau einmal in den Store,
//      Window-Listener ab, ``.active`` ab.
//
// Ctrl+Wheel-Zoom: wechselt auf ``zoom_mode === 'custom'`` mit dem aktuellen rendered Faktor als
// Ausgangspunkt; ``zoomAtPoint`` hält das Bild-Pixel unter dem Cursor stabil.
// ``preventDefault()`` verhindert Browser-Scroll/Page-Zoom.
//
// Fit-Mode: Drag bleibt no-op (visuell würde sich nichts ändern,
// weil die Render-Mathematik im Fit zentrierte Offsets schreibt).
// Wheel hingegen wechselt auf Custom und übergibt die zentrierten
// Offsets als ``currentPan`` an ``zoomAtPoint`` — der Cursor-Pixel
// bleibt damit auch beim Sprung aus Fit heraus stabil.
//
// Crossfade: Zwei ``<img>`` übereinander. Das untere zeigt das Preview-JPEG (``src``) und ist
// immer sichtbar; das obere mountet erst beim ersten Mal, dass der Faktor > 1.0 erreicht
// (Lazy-Trigger, ``downloadVisible`` bleibt danach ``true``). Per CSS-Transition fadet die
// ``opacity`` 200 ms. Beide Elemente bekommen denselben Transform im Drag-Tick. ``image-rendering:
// pixelated`` greift ab Faktor > 1.0 via ``.pixelated``-Klasse.

import { useEffect, useRef, useState } from 'react';

import {
  MAX_CUSTOM_ZOOM,
  MIN_CUSTOM_ZOOM,
  WHEEL_ZOOM_STEP,
  zoomAtPoint,
  zoomModeToFactor,
  type Size,
} from '../../lib/preview_transform';
import { usePreviewStore } from '../../state/previewStore';

import styles from './PreviewCanvas.module.css';

// CSS-Module-Schlüssel sind unter ``noUncheckedIndexedAccess`` als
// ``string | undefined`` typisiert; die Klassen sind aber im
// ``.module.css`` definiert (Build-Time-Garantie), deshalb cast.
const CLASS_ACTIVE = styles.active as string;
const CLASS_GRABBING = styles.grabbing as string;
const CLASS_PIXELATED = styles.pixelated as string;
const CLASS_DOWNLOAD_VISIBLE = styles.downloadVisible as string;

export interface PreviewCanvasProps {
  src: string;
  downloadSrc: string;
  imageNatural: Size | null;
  onImageLoad: (natural: Size) => void;
}

interface DragState {
  startMouseX: number;
  startMouseY: number;
  startPanX: number;
  startPanY: number;
  rafId: number | null;
  pendingX: number;
  pendingY: number;
  factor: number;
}

export function PreviewCanvas({
  src,
  downloadSrc,
  imageNatural,
  onImageLoad,
}: PreviewCanvasProps) {
  const zoom_mode = usePreviewStore((s) => s.zoom_mode);
  const custom_zoom = usePreviewStore((s) => s.custom_zoom);
  const pan_x = usePreviewStore((s) => s.pan_x);
  const pan_y = usePreviewStore((s) => s.pan_y);
  const setPan = usePreviewStore((s) => s.setPan);
  const setZoomMode = usePreviewStore((s) => s.setZoomMode);
  const setCustomZoom = usePreviewStore((s) => s.setCustomZoom);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const downloadImgRef = useRef<HTMLImageElement | null>(null);
  const dragRef = useRef<DragState | null>(null);
  const [containerSize, setContainerSize] = useState<Size>({ w: 0, h: 0 });
  // ``downloadMounted`` bleibt nach dem ersten Trigger (factor > 1.0) dauerhaft true — das Element
  // bleibt im DOM, der Browser-Cache hält die Bytes, und der Re-Decode entfällt beim
  // Zurückzoomen.
  const [downloadMounted, setDownloadMounted] = useState(false);
  // ``downloadLoaded`` schaltet die Opacity-Transition frei. Wir warten
  // auf das ``onLoad`` des Download-PNG, damit kein leeres Element den
  // Crossfade-Sprung verursacht.
  const [downloadLoaded, setDownloadLoaded] = useState(false);

  // ResizeObserver für Container-Größe (Fit-Berechnung). Wir beobachten den Container, nicht
  // das Window, damit Layout-Wechsel korrekt durchschlagen.
  useEffect(() => {
    const el = containerRef.current;
    if (el === null) return;
    const update = () => {
      setContainerSize({ w: el.clientWidth, h: el.clientHeight });
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, []);

  const handleLoad = (event: React.SyntheticEvent<HTMLImageElement>) => {
    const img = event.currentTarget;
    onImageLoad({ w: img.naturalWidth, h: img.naturalHeight });
  };

  const handleDownloadLoad = () => setDownloadLoaded(true);

  // Lifecycle-Reset bei Source-Wechsel (neuer Job): das alte
  // Download-Element wird unmounted, sonst zeigt PreviewPanel
  // weiterhin das alte Original.
  useEffect(() => {
    setDownloadMounted(false);
    setDownloadLoaded(false);
  }, [downloadSrc]);

  // Solange wir Bild- oder Container-Maße noch nicht haben, rendert
  // das ``<img>`` mit Identitäts-Transform (scale 1, pan 0). Sobald
  // beide Werte da sind, schlägt der echte Faktor ein.
  const hasMeasurements =
    imageNatural !== null && containerSize.w > 0 && containerSize.h > 0;
  const factor = hasMeasurements
    ? zoomModeToFactor(zoom_mode, custom_zoom, imageNatural, containerSize)
    : 1.0;

  // 'fit' rechnet im Render zentrierende Offsets; andere Modi nehmen
  // pan_x/pan_y aus dem Store (vom Drag-/Wheel-Handler gesetzt).
  let offsetX = pan_x;
  let offsetY = pan_y;
  if (zoom_mode === 'fit' && imageNatural !== null && hasMeasurements) {
    offsetX = Math.max(0, Math.floor((containerSize.w - imageNatural.w * factor) / 2));
    offsetY = Math.max(0, Math.floor((containerSize.h - imageNatural.h * factor) / 2));
  }

  const transform = `translate(${offsetX}px, ${offsetY}px) scale(${factor})`;

  // Lazy-Mount des Download-Elements beim ersten Mal, dass der Faktor > 1.0 erreicht. Wir
  // trampolinieren über ``useEffect``, damit der State-Update nicht während des Render-Zyklus
  // passiert.
  useEffect(() => {
    if (factor > 1.0 && !downloadMounted) setDownloadMounted(true);
  }, [factor, downloadMounted]);

  const showDownload = downloadMounted && downloadLoaded && factor > 1.0;
  const pixelated = factor > 1.0;

  // --- Drag-Pan --------------------------------------------------

  const handleMouseDown = (event: React.MouseEvent<HTMLDivElement>) => {
    // Linke Maustaste, kein Modifier (Ctrl ist reserviert für Wheel-
    // Zoom; rechter/mittlerer Klick lassen wir den Browser handhaben).
    if (event.button !== 0 || event.ctrlKey) return;
    // Im Fit-Mode hat Pan keinen Effekt (Render-Override zentriert).
    // Wir starten den Drag gar nicht erst, damit kein „toter" Pan-Wert
    // in den Store rutscht, der beim Wechsel auf 100 % aufploppt.
    if (zoom_mode === 'fit') return;

    event.preventDefault();
    dragRef.current = {
      startMouseX: event.clientX,
      startMouseY: event.clientY,
      startPanX: pan_x,
      startPanY: pan_y,
      rafId: null,
      pendingX: pan_x,
      pendingY: pan_y,
      factor,
    };
    if (imgRef.current !== null) imgRef.current.classList.add(CLASS_ACTIVE);
    if (downloadImgRef.current !== null) downloadImgRef.current.classList.add(CLASS_ACTIVE);
    if (containerRef.current !== null) containerRef.current.classList.add(CLASS_GRABBING);
    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
  };

  const applyPendingTransform = () => {
    const d = dragRef.current;
    if (d === null) return;
    d.rafId = null;
    const t = `translate(${d.pendingX}px, ${d.pendingY}px) scale(${d.factor})`;
    if (imgRef.current !== null) imgRef.current.style.transform = t;
    if (downloadImgRef.current !== null) downloadImgRef.current.style.transform = t;
  };

  const handleMouseMove = (event: MouseEvent) => {
    const d = dragRef.current;
    if (d === null) return;
    const dx = event.clientX - d.startMouseX;
    const dy = event.clientY - d.startMouseY;
    d.pendingX = d.startPanX + dx;
    d.pendingY = d.startPanY + dy;
    if (d.rafId === null) {
      d.rafId = window.requestAnimationFrame(applyPendingTransform);
    }
  };

  const handleMouseUp = () => {
    const d = dragRef.current;
    if (d === null) return;
    if (d.rafId !== null) {
      window.cancelAnimationFrame(d.rafId);
    }
    const finalX = d.pendingX;
    const finalY = d.pendingY;
    dragRef.current = null;
    window.removeEventListener('mousemove', handleMouseMove);
    window.removeEventListener('mouseup', handleMouseUp);
    if (imgRef.current !== null) imgRef.current.classList.remove(CLASS_ACTIVE);
    if (downloadImgRef.current !== null) downloadImgRef.current.classList.remove(CLASS_ACTIVE);
    if (containerRef.current !== null) containerRef.current.classList.remove(CLASS_GRABBING);
    setPan(finalX, finalY);
  };

  useEffect(() => {
    // Cleanup beim Unmount, falls noch ein Drag läuft (kann
    // theoretisch passieren, wenn die Komponente während mousedown
    // unmountet — z. B. View-Mode-Wechsel mit gedrückter Taste).
    return () => {
      if (dragRef.current !== null) {
        if (dragRef.current.rafId !== null) {
          window.cancelAnimationFrame(dragRef.current.rafId);
        }
        window.removeEventListener('mousemove', handleMouseMove);
        window.removeEventListener('mouseup', handleMouseUp);
      }
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // --- Ctrl + Wheel Zoom ----------------------------------------

  const handleWheel = (event: React.WheelEvent<HTMLDivElement>) => {
    if (!event.ctrlKey) return;
    event.preventDefault();
    if (!hasMeasurements || imageNatural === null) return;
    const rect = containerRef.current?.getBoundingClientRect();
    if (rect === undefined) return;

    const step = event.deltaY < 0 ? WHEEL_ZOOM_STEP : 1 / WHEEL_ZOOM_STEP;
    const currentFactor = factor;
    const newFactor = Math.max(
      MIN_CUSTOM_ZOOM,
      Math.min(MAX_CUSTOM_ZOOM, currentFactor * step),
    );
    if (newFactor === currentFactor) return;

    const mouse = {
      x: event.clientX - rect.left,
      y: event.clientY - rect.top,
    };
    // currentPan ist das **gerenderte** Offset — im Fit-Modus die
    // zentrierten Werte, sonst pan_x/pan_y. So bleibt der Cursor-Pixel
    // auch beim Sprung Fit -> Custom stabil.
    const currentPan = { x: offsetX, y: offsetY };
    const newPan = zoomAtPoint(currentFactor, newFactor, currentPan, mouse);

    setZoomMode('custom');
    setCustomZoom(newFactor);
    setPan(newPan.x, newPan.y);
  };

  const canvasClass = showDownload
    ? `${styles.canvas} ${CLASS_DOWNLOAD_VISIBLE}`
    : styles.canvas;
  const previewImgClass = pixelated
    ? `${styles.image} ${CLASS_PIXELATED}`
    : styles.image;
  // ``downloadImage`` startet mit ``opacity: 0``; CSS-Selektor
  // ``.canvas.downloadVisible .downloadImage`` setzt sie auf 1 (200 ms
  // Transition).
  const downloadImgClass = pixelated
    ? `${styles.downloadImage} ${CLASS_PIXELATED}`
    : styles.downloadImage;

  return (
    <div
      ref={containerRef}
      className={canvasClass}
      onMouseDown={handleMouseDown}
      onWheel={handleWheel}
    >
      <img
        ref={imgRef}
        src={src}
        alt="Pipeline-Vorschau"
        className={previewImgClass}
        style={{ transform }}
        onLoad={handleLoad}
        draggable={false}
      />
      {downloadMounted && (
        <img
          ref={downloadImgRef}
          src={downloadSrc}
          alt="Pipeline-Vorschau (Original)"
          className={downloadImgClass}
          style={{ transform }}
          onLoad={handleDownloadLoad}
          draggable={false}
        />
      )}
    </div>
  );
}
