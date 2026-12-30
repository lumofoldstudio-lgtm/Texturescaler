// Pan+Zoom-Canvas + festes quadratisches Crop-Overlay.
//
// Drei Layer im Viewport:
//   1. ``<img>`` mit dem Sample-Foto, per CSS-Transform pan+zoom-bar.
//   2. ``<div>``-Letterbox (rgba(0,0,0,0.5) außerhalb des Crops).
//   3. ``<div>``-Crop-Rahmen-Outline (oben drüber, für den User
//      sichtbar).
//
// Pan via Maus-Drag (linke Taste). Zoom via Ctrl+Mausrad. Beides reuset das Pattern (Drag mit
// ``requestAnimationFrame``-Throttling, Zoom-am-Mauszeiger über ``zoomAtPoint``). Min/Max-Zoom
// wird über ``crop_geometry.computeMinZoom`` durchgesetzt; Pan wird über ``clampCropPan`` auf
// den Foto-Bereich gepresst.
//
// Import-Regel: ``ui → api, state, styles, ui, lib``.

import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import {
  CROP_FRAME_MAX_SHARE,
  CROP_FRAME_MIN_PX,
  CROP_SIZE_WARN_PX,
  MAX_ZOOM_FACTOR,
  centerCropOnPhoto,
  clampCropPan,
  computeCropFrameOnScreen,
  computeCropRectInPhotoPx,
  computeFitZoom,
  computeMinZoom,
  type ViewportSize,
} from '../../lib/crop_geometry';
import { snapEdgeDelta } from '../../lib/edge_snap';
import { zoomAtPoint } from '../../lib/preview_transform';
import {
  useComposerCrop,
  useComposerSample,
  useComposerStore,
} from '../../state/composerStore';
import { loadSampleFromFile } from '../../state/loadSample';

import { StartTile } from '../start/StartTile';

import { CROP_WHEEL_ZOOM_STEP, applyWheelDelta } from './composer_zoom';
import styles from './CropCanvas.module.css';

interface DragState {
  startMouseX: number;
  startMouseY: number;
  startPanX: number;
  startPanY: number;
  rafId: number | null;
  pendingX: number;
  pendingY: number;
}

type ResizeEdge = 'right' | 'left' | 'bottom' | 'top';

interface ResizeDragState {
  edge: ResizeEdge;
  startMouseX: number;
  startMouseY: number;
  startFrameSize: number;
  startFrameX: number;
  startFrameY: number;
  startFrameOffsetX: number;
  startFrameOffsetY: number;
}

export function CropCanvas() {
  const sample = useComposerSample();
  const crop = useComposerCrop();
  const setCropPan = useComposerStore((s) => s.setCropPan);
  const setCropZoomAndPan = useComposerStore((s) => s.setCropZoomAndPan);
  const setFrameSizePx = useComposerStore((s) => s.setFrameSizePx);
  const setFrameOffset = useComposerStore((s) => s.setFrameOffset);

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const dragRef = useRef<DragState | null>(null);
  const resizeRef = useRef<ResizeDragState | null>(null);
  const [viewport, setViewport] = useState<ViewportSize>({ w: 0, h: 0 });

  // Refs auf den aktuellen Zustand, damit der native Wheel-Listener
  // (siehe unten) ohne Re-Attach pro Render auf den frischen ``crop``-
  // Wert zugreifen kann. React-State-Closures würden den Listener mit
  // der ``crop``-Snapshot bei Mount „einfrieren".
  const cropRef = useRef(crop);
  const sampleRef = useRef(sample);
  const viewportStateRef = useRef(viewport);
  cropRef.current = crop;
  sampleRef.current = sample;
  viewportStateRef.current = viewport;

  // ResizeObserver für Viewport.
  useEffect(() => {
    const el = viewportRef.current;
    if (el === null) return;
    const update = () => {
      setViewport({ w: el.clientWidth, h: el.clientHeight });
    };
    update();
    const ro = new ResizeObserver(update);
    ro.observe(el);
    return () => {
      ro.disconnect();
    };
  }, []);

  // Nativer Wheel-Listener mit ``passive: false``.
  //
  // React reicht Wheel-Events als ``passive: true`` durch; dort greift
  // ``event.preventDefault()`` nicht und der Browser zoomt die ganze
  // Seite, sobald der User Ctrl+Wheel über dem Composer benutzt. Mit
  // einem manuell registrierten Listener + ``{ passive: false }``
  // bleibt der Page-Zoom unterdrückt und der Composer-Zoom übernimmt.
  //
  // Der Handler liest ``crop`` / ``sample`` / ``viewport`` über Refs,
  // damit er auch nach State-Änderungen frisch arbeitet, ohne dass
  // wir den Listener pro Frame re-attachen müssen.
  useEffect(() => {
    const el = viewportRef.current;
    if (el === null) return;
    const handler = (event: WheelEvent) => {
      if (!event.ctrlKey) return;
      const s = sampleRef.current;
      if (s === null) return;
      const vp = viewportStateRef.current;
      if (vp.w === 0 || vp.h === 0) return;
      event.preventDefault();
      const c = cropRef.current;
      const ov = {
        sizePx: c.frameSizePx ?? null,
        offsetX: c.frameOffsetX ?? 0,
        offsetY: c.frameOffsetY ?? 0,
      };
      const rect = el.getBoundingClientRect();
      const minZoom = computeMinZoom(s, vp, ov);
      const rawNext = applyWheelDelta(c.zoom, event.deltaY, CROP_WHEEL_ZOOM_STEP);
      const targetZoom = Math.max(minZoom, Math.min(MAX_ZOOM_FACTOR, rawNext));
      if (targetZoom === c.zoom) return;
      const mouse = {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      };
      const nextPan = zoomAtPoint(c.zoom, targetZoom, { x: c.x, y: c.y }, mouse);
      const clamped = clampCropPan(nextPan, targetZoom, s, vp, ov);
      setCropZoomAndPan(targetZoom, clamped.x, clamped.y);
    };
    el.addEventListener('wheel', handler, { passive: false });
    return () => {
      el.removeEventListener('wheel', handler);
    };
  }, [setCropZoomAndPan]);

  // Wenn ein neues Sample kommt oder die Viewport-Größe erstmals
  // gemessen wird, zentrieren wir das Foto unter dem Crop-Rahmen mit
  // einem sinnvollen Initial-Zoom: so klein, dass das ganze Foto in
  // den Viewport passt, mindestens jedoch der Min-Zoom (sonst rutscht
  // der Crop über den Foto-Rand). Wird nur einmal pro Sample-Wechsel
  // gefeuert (``crop`` ist Default → wir schreiben nur, wenn pan=0/0
  // und zoom=1, sonst respektieren wir User-Eingaben).
  useLayoutEffect(() => {
    if (sample === null || viewport.w === 0 || viewport.h === 0) return;
    if (crop.x !== 0 || crop.y !== 0 || crop.zoom !== 1) return;
    const ov = {
      sizePx: crop.frameSizePx ?? null,
      offsetX: crop.frameOffsetX ?? 0,
      offsetY: crop.frameOffsetY ?? 0,
    };
    const initialZoom = computeFitZoom(sample, viewport, ov);
    const centered = centerCropOnPhoto(sample, viewport, initialZoom, ov);
    const clamped = clampCropPan(centered, initialZoom, sample, viewport, ov);
    setCropZoomAndPan(initialZoom, clamped.x, clamped.y);
  }, [
    sample,
    viewport,
    crop.x,
    crop.y,
    crop.zoom,
    crop.frameSizePx,
    crop.frameOffsetX,
    crop.frameOffsetY,
    setCropZoomAndPan,
  ]);

  if (sample === null) {
    return (
      <div ref={viewportRef} className={styles.viewport}>
        <StartTile
          title="Textur hierher ziehen"
          subtitle="oder eine Datei zum nahtlos Aufbereiten auswählen"
          pikto={{ mode: 'seamless', variant: 'c' }}
          onFile={(file) => void loadSampleFromFile(file, 'compose')}
        />
      </div>
    );
  }

  const frameOverride = {
    sizePx: crop.frameSizePx ?? null,
    offsetX: crop.frameOffsetX ?? 0,
    offsetY: crop.frameOffsetY ?? 0,
  };
  const frame = computeCropFrameOnScreen(viewport, frameOverride);
  const cropRectPhoto = computeCropRectInPhotoPx(crop, viewport, sample);
  const warnSmallCrop =
    cropRectPhoto.size > 0 && cropRectPhoto.size < CROP_SIZE_WARN_PX;
  const minSide = Math.min(viewport.w, viewport.h);
  const maxFrameSize = Math.max(
    CROP_FRAME_MIN_PX,
    Math.floor(minSide * CROP_FRAME_MAX_SHARE),
  );

  const imgTransform = `translate(${crop.x}px, ${crop.y}px) scale(${crop.zoom})`;

  // --- Drag-Pan (Pattern) ---------------------------------------
  const handleMouseDown = (event: React.MouseEvent<HTMLDivElement>) => {
    if (event.button !== 0 || event.ctrlKey) return;
    event.preventDefault();
    dragRef.current = {
      startMouseX: event.clientX,
      startMouseY: event.clientY,
      startPanX: crop.x,
      startPanY: crop.y,
      rafId: null,
      pendingX: crop.x,
      pendingY: crop.y,
    };
    viewportRef.current?.classList.add(styles.grabbing as string);
    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
  };

  const applyPendingTransform = () => {
    const d = dragRef.current;
    if (d === null) return;
    d.rafId = null;
    const clamped = clampCropPan(
      { x: d.pendingX, y: d.pendingY },
      crop.zoom,
      sample,
      viewport,
      frameOverride,
    );
    if (imgRef.current !== null) {
      imgRef.current.style.transform = `translate(${clamped.x}px, ${clamped.y}px) scale(${crop.zoom})`;
    }
    // Wir behalten den pending-Wert (vor dem Clamp), damit weiteres
    // Drag-Delta nicht "ruckelt", aber der visuell angezeigte Transform
    // ist sauber innerhalb der Foto-Grenzen.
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
    if (d.rafId !== null) window.cancelAnimationFrame(d.rafId);
    const clamped = clampCropPan(
      { x: d.pendingX, y: d.pendingY },
      crop.zoom,
      sample,
      viewport,
      frameOverride,
    );
    dragRef.current = null;
    window.removeEventListener('mousemove', handleMouseMove);
    window.removeEventListener('mouseup', handleMouseUp);
    viewportRef.current?.classList.remove(styles.grabbing as string);
    setCropPan(clamped.x, clamped.y);
  };

  // Resize-Drag an den vier Kanten des quadratischen Crop-Rahmens.
  // Asymmetrisch: nur der gezogene Rand folgt der Maus, der gegenüber-
  // liegende bleibt anker. Da der Rahmen quadratisch ist, wächst die
  // andere Achse symmetrisch um den vollen Delta-Betrag (vertikal beim
  // horizontalen Drag, horizontal beim vertikalen) — die nicht gezogene
  // Achse bleibt zentriert (Offset unverändert).
  const handleResizeMove = (event: MouseEvent) => {
    const r = resizeRef.current;
    if (r === null) return;
    if (viewport.w <= 0 || viewport.h <= 0) return;
    const rawDx = event.clientX - r.startMouseX;
    const rawDy = event.clientY - r.startMouseY;
    // Snap die gezogene Kante an die korrespondierende Foto-Kante (Sample
    // in Screen-Koordinaten). Außerhalb des Snap-Radius bleibt das Raw-
    // Delta erhalten — der User „durchbricht" die Foto-Kante durch
    // einfaches Weiterziehen.
    let effectiveDx = rawDx;
    let effectiveDy = rawDy;
    if (r.edge === 'right') {
      const photoRight = crop.x + sample.width * crop.zoom;
      effectiveDx = snapEdgeDelta(rawDx, r.startFrameX + r.startFrameSize, photoRight);
    } else if (r.edge === 'left') {
      const photoLeft = crop.x;
      effectiveDx = snapEdgeDelta(rawDx, r.startFrameX, photoLeft);
    } else if (r.edge === 'bottom') {
      const photoBottom = crop.y + sample.height * crop.zoom;
      effectiveDy = snapEdgeDelta(rawDy, r.startFrameY + r.startFrameSize, photoBottom);
    } else {
      const photoTop = crop.y;
      effectiveDy = snapEdgeDelta(rawDy, r.startFrameY, photoTop);
    }
    let sizeDelta: number;
    let newOffsetX = r.startFrameOffsetX;
    let newOffsetY = r.startFrameOffsetY;
    if (r.edge === 'right' || r.edge === 'left') {
      sizeDelta = r.edge === 'right' ? effectiveDx : -effectiveDx;
      newOffsetX = r.startFrameOffsetX + effectiveDx / 2;
    } else {
      sizeDelta = r.edge === 'bottom' ? effectiveDy : -effectiveDy;
      newOffsetY = r.startFrameOffsetY + effectiveDy / 2;
    }
    const rawNextSize = r.startFrameSize + sizeDelta;
    const nextSize = Math.max(
      CROP_FRAME_MIN_PX,
      Math.min(maxFrameSize, rawNextSize),
    );
    setFrameSizePx(nextSize);
    setFrameOffset(newOffsetX, newOffsetY);
  };

  const handleResizeUp = () => {
    resizeRef.current = null;
    window.removeEventListener('mousemove', handleResizeMove);
    window.removeEventListener('mouseup', handleResizeUp);
  };

  const startResize = (edge: ResizeEdge) =>
    (event: React.MouseEvent<HTMLDivElement>) => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      resizeRef.current = {
        edge,
        startMouseX: event.clientX,
        startMouseY: event.clientY,
        startFrameSize: frame.size,
        startFrameX: frame.x,
        startFrameY: frame.y,
        startFrameOffsetX: crop.frameOffsetX ?? 0,
        startFrameOffsetY: crop.frameOffsetY ?? 0,
      };
      window.addEventListener('mousemove', handleResizeMove);
      window.addEventListener('mouseup', handleResizeUp);
    };

  return (
    <div
      ref={viewportRef}
      className={styles.viewport}
      onMouseDown={handleMouseDown}
      role="img"
      aria-label="Sample-Foto-Crop"
    >
      <img
        ref={imgRef}
        src={sample.objectUrl}
        alt=""
        className={styles.sample}
        style={{ transform: imgTransform }}
        draggable={false}
      />
      {/* Letterbox-Overlay: vier Rechtecke außerhalb des Crop-Frames.
          SVG-Mask wäre eleganter, aber vier divs sind GPU-billiger und
          knipsen sauber in den Browser-Layer-Cache. */}
      {frame.size > 0 && (
        <>
          <div
            className={styles.letterbox}
            style={{ top: 0, left: 0, right: 0, height: frame.y }}
          />
          <div
            className={styles.letterbox}
            style={{
              top: frame.y + frame.size,
              left: 0,
              right: 0,
              bottom: 0,
            }}
          />
          <div
            className={styles.letterbox}
            style={{
              top: frame.y,
              left: 0,
              width: frame.x,
              height: frame.size,
            }}
          />
          <div
            className={styles.letterbox}
            style={{
              top: frame.y,
              left: frame.x + frame.size,
              right: 0,
              height: frame.size,
            }}
          />
          <div
            className={styles.cropOutline}
            style={{
              top: frame.y,
              left: frame.x,
              width: frame.size,
              height: frame.size,
            }}
            aria-hidden="true"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleHorizontal}`}
            style={{ top: frame.y - 6, left: frame.x, width: frame.size }}
            onMouseDown={startResize('top')}
            role="separator"
            aria-label="Crop-Größe per Drag anpassen (obere Kante)"
            aria-orientation="horizontal"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleHorizontal}`}
            style={{ top: frame.y + frame.size - 6, left: frame.x, width: frame.size }}
            onMouseDown={startResize('bottom')}
            role="separator"
            aria-label="Crop-Größe per Drag anpassen (untere Kante)"
            aria-orientation="horizontal"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleVertical}`}
            style={{ top: frame.y, left: frame.x - 6, height: frame.size }}
            onMouseDown={startResize('left')}
            role="separator"
            aria-label="Crop-Größe per Drag anpassen (linke Kante)"
            aria-orientation="vertical"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleVertical}`}
            style={{ top: frame.y, left: frame.x + frame.size - 6, height: frame.size }}
            onMouseDown={startResize('right')}
            role="separator"
            aria-label="Crop-Größe per Drag anpassen (rechte Kante)"
            aria-orientation="vertical"
          />
        </>
      )}
      <div className={styles.cropBadge} aria-live="polite">
        {cropRectPhoto.size > 0 && (
          <>
            Crop {cropRectPhoto.size}×{cropRectPhoto.size} Foto-Pixel
            {warnSmallCrop && (
              <span className={styles.warn}>
                {' '}— sehr kleiner Ausschnitt, LaMa kann unscharf werden
              </span>
            )}
          </>
        )}
      </div>
    </div>
  );
}
