// Side-by-Side: Quelle links, Ergebnis rechts.
//
// Beide ``<img>`` lesen denselben Pan-Wert (CSS-Pixel, geteilt), haben aber jeweils eine eigene
// Fit-Skala (Source-Sample und Quilt-Ergebnis haben i. d. R. verschiedene naturalWidth/Height). In
// 25/50/100/Custom-Modi wird der gleiche Faktor auf beide Bilder angewendet — die kleinere
// Bild-Pixel-Zahl der Quelle ergibt automatisch eine kleinere CSS-Fläche.
//
// Drag-Pattern: gleiche Drei-Phasen-Logik wie ``PreviewCanvas``, aber der Container hängt zwei
// Bild-Refs an einen rAF-Tick — beide Transforms werden im selben Frame imperativ gesetzt.
//
// Wheel-Zoom: focal point ist die Cursor-Position **innerhalb der
// Pane, über der gerade die Maus liegt**. Diese Pane verhält sich
// dann Photoshop-artig (Bild-Pixel unter Maus stabil); die andere
// Pane skaliert mit demselben Pan-Wert mit.
//
// Edge-Case: ``sourceObjectUrl === null`` fällt graceful auf die rechte Pane allein zurück — die
// Hint-Zeile zeigt PreviewPanel im Status-Bar.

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

import styles from './PreviewCompare.module.css';

// CSS-Module-Schlüssel sind unter ``noUncheckedIndexedAccess`` als
// ``string | undefined`` typisiert; die Klassen sind aber im
// ``.module.css`` definiert (Build-Time-Garantie), deshalb cast.
const CLASS_ACTIVE = styles.active as string;
const CLASS_GRABBING = styles.grabbing as string;
const CLASS_PIXELATED = styles.pixelated as string;
const CLASS_DOWNLOAD_VISIBLE = styles.downloadVisible as string;

export interface PreviewCompareProps {
  sourceObjectUrl: string | null;
  resultSrc: string;
  /** Original-PNG für Lazy-Crossfade ab Zoom > 100 %. */
  resultDownloadSrc: string;
  /** Natural size des Ergebnis-Bildes — Source wird intern erfasst. */
  resultNatural: Size | null;
  onResultLoad: (natural: Size) => void;
}

interface DragState {
  startMouseX: number;
  startMouseY: number;
  startPanX: number;
  startPanY: number;
  rafId: number | null;
  pendingX: number;
  pendingY: number;
  sourceFactor: number;
  resultFactor: number;
}

function buildTransform(panX: number, panY: number, factor: number): string {
  return `translate(${panX}px, ${panY}px) scale(${factor})`;
}

export function PreviewCompare({
  sourceObjectUrl,
  resultSrc,
  resultDownloadSrc,
  resultNatural,
  onResultLoad,
}: PreviewCompareProps) {
  const zoom_mode = usePreviewStore((s) => s.zoom_mode);
  const custom_zoom = usePreviewStore((s) => s.custom_zoom);
  const pan_x = usePreviewStore((s) => s.pan_x);
  const pan_y = usePreviewStore((s) => s.pan_y);
  const setPan = usePreviewStore((s) => s.setPan);
  const setZoomMode = usePreviewStore((s) => s.setZoomMode);
  const setCustomZoom = usePreviewStore((s) => s.setCustomZoom);

  const containerRef = useRef<HTMLDivElement | null>(null);
  const leftPaneRef = useRef<HTMLDivElement | null>(null);
  const rightPaneRef = useRef<HTMLDivElement | null>(null);
  const sourceImgRef = useRef<HTMLImageElement | null>(null);
  const resultImgRef = useRef<HTMLImageElement | null>(null);
  const resultDownloadImgRef = useRef<HTMLImageElement | null>(null);
  const dragRef = useRef<DragState | null>(null);

  const [leftSize, setLeftSize] = useState<Size>({ w: 0, h: 0 });
  const [rightSize, setRightSize] = useState<Size>({ w: 0, h: 0 });
  const [sourceNatural, setSourceNatural] = useState<Size | null>(null);
  // Lazy-Mount des Original-PNG in der rechten Pane. Source bekommt keinen Crossfade
  // (sourceObjectUrl ist ohnehin Original).
  const [downloadMounted, setDownloadMounted] = useState(false);
  const [downloadLoaded, setDownloadLoaded] = useState(false);

  // ResizeObserver für beide Panes — jede Pane hat eine eigene Fit-Skala, deshalb braucht jede
  // ihre eigene Container-Größe.
  useEffect(() => {
    const left = leftPaneRef.current;
    const right = rightPaneRef.current;
    if (left === null || right === null) return;
    const updateLeft = () => setLeftSize({ w: left.clientWidth, h: left.clientHeight });
    const updateRight = () => setRightSize({ w: right.clientWidth, h: right.clientHeight });
    updateLeft();
    updateRight();
    const roLeft = new ResizeObserver(updateLeft);
    const roRight = new ResizeObserver(updateRight);
    roLeft.observe(left);
    roRight.observe(right);
    return () => {
      roLeft.disconnect();
      roRight.disconnect();
    };
  }, [sourceObjectUrl]);

  const sourceLoad = (event: React.SyntheticEvent<HTMLImageElement>) => {
    const img = event.currentTarget;
    setSourceNatural({ w: img.naturalWidth, h: img.naturalHeight });
  };

  const resultLoad = (event: React.SyntheticEvent<HTMLImageElement>) => {
    const img = event.currentTarget;
    onResultLoad({ w: img.naturalWidth, h: img.naturalHeight });
  };

  const handleDownloadLoad = () => setDownloadLoaded(true);

  // Lifecycle-Reset bei Download-Src-Wechsel (neuer Job).
  useEffect(() => {
    setDownloadMounted(false);
    setDownloadLoaded(false);
  }, [resultDownloadSrc]);

  const hasResultMeasurements =
    resultNatural !== null && rightSize.w > 0 && rightSize.h > 0;
  const hasSourceMeasurements =
    sourceNatural !== null && leftSize.w > 0 && leftSize.h > 0;

  const resultFactor = hasResultMeasurements
    ? zoomModeToFactor(zoom_mode, custom_zoom, resultNatural, rightSize)
    : 1.0;
  const sourceFactor = hasSourceMeasurements
    ? zoomModeToFactor(zoom_mode, custom_zoom, sourceNatural, leftSize)
    : 1.0;

  // Im Fit-Mode zentriert jede Pane ihr Bild für sich (zwei eigene
  // Offsets). Sonst teilen sich beide Panes pan_x/pan_y.
  let resultOffsetX = pan_x;
  let resultOffsetY = pan_y;
  let sourceOffsetX = pan_x;
  let sourceOffsetY = pan_y;
  if (zoom_mode === 'fit' && resultNatural !== null && hasResultMeasurements) {
    resultOffsetX = Math.max(0, Math.floor((rightSize.w - resultNatural.w * resultFactor) / 2));
    resultOffsetY = Math.max(0, Math.floor((rightSize.h - resultNatural.h * resultFactor) / 2));
  }
  if (zoom_mode === 'fit' && sourceNatural !== null && hasSourceMeasurements) {
    sourceOffsetX = Math.max(0, Math.floor((leftSize.w - sourceNatural.w * sourceFactor) / 2));
    sourceOffsetY = Math.max(0, Math.floor((leftSize.h - sourceNatural.h * sourceFactor) / 2));
  }

  const resultTransform = buildTransform(resultOffsetX, resultOffsetY, resultFactor);
  const sourceTransform = buildTransform(sourceOffsetX, sourceOffsetY, sourceFactor);

  // Lazy-Mount, sobald der Result-Faktor > 1.0 erreicht.
  useEffect(() => {
    if (resultFactor > 1.0 && !downloadMounted) setDownloadMounted(true);
  }, [resultFactor, downloadMounted]);

  const showDownload =
    downloadMounted && downloadLoaded && resultFactor > 1.0;
  const resultPixelated = resultFactor > 1.0;
  const sourcePixelated = sourceFactor > 1.0;

  // --- Drag --------------------------------------------------

  const handleMouseDown = (event: React.MouseEvent<HTMLDivElement>) => {
    if (event.button !== 0 || event.ctrlKey) return;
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
      sourceFactor,
      resultFactor,
    };
    if (sourceImgRef.current !== null) sourceImgRef.current.classList.add(CLASS_ACTIVE);
    if (resultImgRef.current !== null) resultImgRef.current.classList.add(CLASS_ACTIVE);
    if (resultDownloadImgRef.current !== null)
      resultDownloadImgRef.current.classList.add(CLASS_ACTIVE);
    if (containerRef.current !== null) containerRef.current.classList.add(CLASS_GRABBING);
    window.addEventListener('mousemove', handleMouseMove);
    window.addEventListener('mouseup', handleMouseUp);
  };

  const applyPendingTransform = () => {
    const d = dragRef.current;
    if (d === null) return;
    d.rafId = null;
    if (sourceImgRef.current !== null) {
      sourceImgRef.current.style.transform = buildTransform(d.pendingX, d.pendingY, d.sourceFactor);
    }
    const rt = buildTransform(d.pendingX, d.pendingY, d.resultFactor);
    if (resultImgRef.current !== null) resultImgRef.current.style.transform = rt;
    if (resultDownloadImgRef.current !== null) resultDownloadImgRef.current.style.transform = rt;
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
    if (sourceImgRef.current !== null) sourceImgRef.current.classList.remove(CLASS_ACTIVE);
    if (resultImgRef.current !== null) resultImgRef.current.classList.remove(CLASS_ACTIVE);
    if (resultDownloadImgRef.current !== null)
      resultDownloadImgRef.current.classList.remove(CLASS_ACTIVE);
    if (containerRef.current !== null) containerRef.current.classList.remove(CLASS_GRABBING);
    setPan(finalX, finalY);
  };

  useEffect(() => {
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

    // Welche Pane ist unter dem Cursor? Das gibt uns die Bezugsskala
    // und die Maus-Koordinaten im Pane-Frame für ``zoomAtPoint``.
    const leftRect = leftPaneRef.current?.getBoundingClientRect();
    const rightRect = rightPaneRef.current?.getBoundingClientRect();

    let activeRect: DOMRect | undefined;
    let activeFactor: number;
    let activeOffset: { x: number; y: number };
    if (
      rightRect !== undefined &&
      event.clientX >= rightRect.left &&
      event.clientX <= rightRect.right
    ) {
      if (!hasResultMeasurements) return;
      activeRect = rightRect;
      activeFactor = resultFactor;
      activeOffset = { x: resultOffsetX, y: resultOffsetY };
    } else if (
      leftRect !== undefined &&
      event.clientX >= leftRect.left &&
      event.clientX <= leftRect.right
    ) {
      if (!hasSourceMeasurements) return;
      activeRect = leftRect;
      activeFactor = sourceFactor;
      activeOffset = { x: sourceOffsetX, y: sourceOffsetY };
    } else {
      return;
    }

    const step = event.deltaY < 0 ? WHEEL_ZOOM_STEP : 1 / WHEEL_ZOOM_STEP;
    const newFactor = Math.max(
      MIN_CUSTOM_ZOOM,
      Math.min(MAX_CUSTOM_ZOOM, activeFactor * step),
    );
    if (newFactor === activeFactor) return;

    const mouse = {
      x: event.clientX - activeRect.left,
      y: event.clientY - activeRect.top,
    };
    const newPan = zoomAtPoint(activeFactor, newFactor, activeOffset, mouse);

    setZoomMode('custom');
    setCustomZoom(newFactor);
    setPan(newPan.x, newPan.y);
  };

  // Edge-Case: keine Quelle -> nur Ergebnis-Pane sichtbar. Status-Bar in PreviewPanel zeigt den
  // Hint.
  const showSource = sourceObjectUrl !== null;

  return (
    <div
      ref={containerRef}
      className={showSource ? styles.grid : styles.gridSingle}
      onMouseDown={handleMouseDown}
      onWheel={handleWheel}
    >
      {showSource && (
        <div ref={leftPaneRef} className={styles.pane}>
          <span className={styles.paneLabel}>Quelle</span>
          <img
            ref={sourceImgRef}
            src={sourceObjectUrl}
            alt="Quell-Bild"
            className={
              sourcePixelated ? `${styles.image} ${CLASS_PIXELATED}` : styles.image
            }
            style={{ transform: sourceTransform }}
            onLoad={sourceLoad}
            draggable={false}
          />
        </div>
      )}
      <div
        ref={rightPaneRef}
        className={
          showDownload ? `${styles.pane} ${CLASS_DOWNLOAD_VISIBLE}` : styles.pane
        }
      >
        <span className={styles.paneLabel}>Ergebnis</span>
        <img
          ref={resultImgRef}
          src={resultSrc}
          alt="Pipeline-Vorschau"
          className={
            resultPixelated ? `${styles.image} ${CLASS_PIXELATED}` : styles.image
          }
          style={{ transform: resultTransform }}
          onLoad={resultLoad}
          draggable={false}
        />
        {downloadMounted && (
          <img
            ref={resultDownloadImgRef}
            src={resultDownloadSrc}
            alt="Pipeline-Vorschau (Original)"
            className={
              resultPixelated
                ? `${styles.downloadImage} ${CLASS_PIXELATED}`
                : styles.downloadImage
            }
            style={{ transform: resultTransform }}
            onLoad={handleDownloadLoad}
            draggable={false}
          />
        )}
      </div>
    </div>
  );
}
