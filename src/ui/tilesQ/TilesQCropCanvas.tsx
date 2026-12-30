// Pan+Zoom-Canvas mit rechteckigem Crop-Overlay (Nahtlos-Q-Modus).
//
// 1:1-Spiegel von TilesCropCanvas.tsx, eigene Datei wegen Strukturentscheidung. Reuse
// passiert nur auf Pure-Helfer-Ebene (``tiles_crop_geometry.ts`` ist geteilt,
// ``preview_transform.ts`` und ``composer_zoom.ts`` sind reine Mathematik).

import { useEffect, useLayoutEffect, useRef, useState } from 'react';

import {
  TILES_MAX_ZOOM_FACTOR,
  centerTilesCropOnPhoto,
  clampTilesCropPan,
  computeTilesCropFrameOnScreen,
  computeTilesCropRectInPhotoPx,
  computeTilesFitZoom,
  computeTilesMinZoom,
  type ViewportSize,
} from '../../lib/tiles_crop_geometry';
import { snapEdgeDelta } from '../../lib/edge_snap';
import { zoomAtPoint } from '../../lib/preview_transform';
import { TILES_Q_MAX_TILE_PX, TILES_Q_MIN_TILE_PX } from '../../lib/tilesQTypes';
import { loadSampleFromFile } from '../../state/loadSample';
import {
  useTilesQCrop,
  useTilesQSample,
  useTilesQStore,
} from '../../state/tilesQStore';

import { CROP_WHEEL_ZOOM_STEP, applyWheelDelta } from '../composer/composer_zoom';
import { StartTile } from '../start/StartTile';
import styles from './TilesQCropCanvas.module.css';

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
  startTileWPx: number;
  startTileHPx: number;
  startFrameW: number;
  startFrameH: number;
  startFrameX: number;
  startFrameY: number;
  startFrameOffsetX: number;
  startFrameOffsetY: number;
}

function clampTilePx(v: number): number {
  return Math.max(
    TILES_Q_MIN_TILE_PX,
    Math.min(TILES_Q_MAX_TILE_PX, Math.round(v)),
  );
}

export function TilesQCropCanvas() {
  const sample = useTilesQSample();
  const crop = useTilesQCrop();
  const setCropPan = useTilesQStore((s) => s.setCropPan);
  const setCropZoomAndPan = useTilesQStore((s) => s.setCropZoomAndPan);
  const setTileSize = useTilesQStore((s) => s.setTileSize);
  const setFrameHShare = useTilesQStore((s) => s.setFrameHShare);
  const setFrameOffset = useTilesQStore((s) => s.setFrameOffset);

  const viewportRef = useRef<HTMLDivElement | null>(null);
  const imgRef = useRef<HTMLImageElement | null>(null);
  const dragRef = useRef<DragState | null>(null);
  const resizeRef = useRef<ResizeDragState | null>(null);
  const [viewport, setViewport] = useState<ViewportSize>({ w: 0, h: 0 });

  const cropRef = useRef(crop);
  const sampleRef = useRef(sample);
  const viewportStateRef = useRef(viewport);
  cropRef.current = crop;
  sampleRef.current = sample;
  viewportStateRef.current = viewport;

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
      const aspect = {
        tileWPx: c.tileWPx,
        tileHPx: c.tileHPx,
        frameHShare: c.frameHShare ?? null,
        frameOffsetX: c.frameOffsetX ?? 0,
        frameOffsetY: c.frameOffsetY ?? 0,
      };
      const rect = el.getBoundingClientRect();
      const minZoom = computeTilesMinZoom(s, vp, aspect);
      const rawNext = applyWheelDelta(c.zoom, event.deltaY, CROP_WHEEL_ZOOM_STEP);
      const targetZoom = Math.max(minZoom, Math.min(TILES_MAX_ZOOM_FACTOR, rawNext));
      if (targetZoom === c.zoom) return;
      const mouse = {
        x: event.clientX - rect.left,
        y: event.clientY - rect.top,
      };
      const nextPan = zoomAtPoint(c.zoom, targetZoom, { x: c.x, y: c.y }, mouse);
      const clamped = clampTilesCropPan(nextPan, targetZoom, s, vp, aspect);
      setCropZoomAndPan(targetZoom, clamped.x, clamped.y);
    };
    el.addEventListener('wheel', handler, { passive: false });
    return () => {
      el.removeEventListener('wheel', handler);
    };
  }, [setCropZoomAndPan]);

  useLayoutEffect(() => {
    if (sample === null || viewport.w === 0 || viewport.h === 0) return;
    if (crop.x !== 0 || crop.y !== 0 || crop.zoom !== 1) return;
    const aspect = {
      tileWPx: crop.tileWPx,
      tileHPx: crop.tileHPx,
      frameHShare: crop.frameHShare ?? null,
      frameOffsetX: crop.frameOffsetX ?? 0,
      frameOffsetY: crop.frameOffsetY ?? 0,
    };
    const initialZoom = computeTilesFitZoom(sample, viewport, aspect);
    const centered = centerTilesCropOnPhoto(sample, viewport, aspect, initialZoom);
    const clamped = clampTilesCropPan(centered, initialZoom, sample, viewport, aspect);
    setCropZoomAndPan(initialZoom, clamped.x, clamped.y);
  }, [
    sample,
    viewport,
    crop.x,
    crop.y,
    crop.zoom,
    crop.tileWPx,
    crop.tileHPx,
    crop.frameHShare,
    crop.frameOffsetX,
    crop.frameOffsetY,
    setCropZoomAndPan,
  ]);

  if (sample === null) {
    return (
      <div ref={viewportRef} className={styles.viewport}>
        <StartTile
          title="Textur hierher ziehen"
          subtitle="oder eine Datei als Kachel-Eingang auswählen"
          pikto={{ mode: 'tile', variant: 'a', sizePx: 243 }}
          onFile={(file) => void loadSampleFromFile(file, 'tilesQ')}
        />
      </div>
    );
  }

  const aspect = {
    tileWPx: crop.tileWPx,
    tileHPx: crop.tileHPx,
    frameHShare: crop.frameHShare ?? null,
    frameOffsetX: crop.frameOffsetX ?? 0,
    frameOffsetY: crop.frameOffsetY ?? 0,
  };
  const frame = computeTilesCropFrameOnScreen(viewport, aspect);
  const cropRectPhoto = computeTilesCropRectInPhotoPx(crop, viewport, sample);

  const imgTransform = `translate(${crop.x}px, ${crop.y}px) scale(${crop.zoom})`;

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
    const clamped = clampTilesCropPan(
      { x: d.pendingX, y: d.pendingY },
      crop.zoom,
      sample,
      viewport,
      aspect,
    );
    if (imgRef.current !== null) {
      imgRef.current.style.transform = `translate(${clamped.x}px, ${clamped.y}px) scale(${crop.zoom})`;
    }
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
    const clamped = clampTilesCropPan(
      { x: d.pendingX, y: d.pendingY },
      crop.zoom,
      sample,
      viewport,
      aspect,
    );
    dragRef.current = null;
    window.removeEventListener('mousemove', handleMouseMove);
    window.removeEventListener('mouseup', handleMouseUp);
    viewportRef.current?.classList.remove(styles.grabbing as string);
    setCropPan(clamped.x, clamped.y);
  };

  // Resize-Drag an den orangen Kanten — siehe TilesCropCanvas für
  // die Begründung und den ``frameHShare``-Override.
  //
  // Asymmetrisch: nur der gezogene Rand folgt der Maus, die gegenüber-
  // liegende Kante bleibt anker. Frame-Breite/Hoehe wächst um den vollen
  // Mausweg ``dx``/``dy``; der Frame-Mittelpunkt verschiebt sich um
  // ``dx/2`` bzw. ``dy/2`` (= halber Mausweg), was den Off-Center-Shift
  // in ``frameOffsetX``/``frameOffsetY`` aufbaut.
  const handleResizeMove = (event: MouseEvent) => {
    const r = resizeRef.current;
    if (r === null) return;
    if (viewport.h <= 0) return;
    const rawDx = event.clientX - r.startMouseX;
    const rawDy = event.clientY - r.startMouseY;
    // Snap die gezogene Kante magnetisch an die Foto-Kante (Sample in
    // Screen-Koordinaten). Bricht durch Weiterziehen über den Snap-Radius
    // hinaus wieder los.
    let dx = rawDx;
    let dy = rawDy;
    if (r.edge === 'right') {
      const photoRight = crop.x + sample.width * crop.zoom;
      dx = snapEdgeDelta(rawDx, r.startFrameX + r.startFrameW, photoRight);
    } else if (r.edge === 'left') {
      dx = snapEdgeDelta(rawDx, r.startFrameX, crop.x);
    } else if (r.edge === 'bottom') {
      const photoBottom = crop.y + sample.height * crop.zoom;
      dy = snapEdgeDelta(rawDy, r.startFrameY + r.startFrameH, photoBottom);
    } else {
      dy = snapEdgeDelta(rawDy, r.startFrameY, crop.y);
    }
    let newW = r.startTileWPx;
    let newH = r.startTileHPx;
    let newFrameH = r.startFrameH;
    let newOffsetX = r.startFrameOffsetX;
    let newOffsetY = r.startFrameOffsetY;
    if (r.edge === 'right' || r.edge === 'left') {
      const widthDelta = r.edge === 'right' ? dx : -dx;
      const newFrameW = Math.max(1, r.startFrameW + widthDelta);
      if (r.startFrameH > 0) {
        newW = clampTilePx((r.startTileHPx * newFrameW) / r.startFrameH);
      }
      newOffsetX = r.startFrameOffsetX + dx / 2;
    } else {
      const heightDelta = r.edge === 'bottom' ? dy : -dy;
      newFrameH = Math.max(1, r.startFrameH + heightDelta);
      if (r.startFrameW > 0) {
        newH = clampTilePx((r.startTileWPx * newFrameH) / r.startFrameW);
      }
      newOffsetY = r.startFrameOffsetY + dy / 2;
    }
    setTileSize(newW, newH);
    setFrameHShare(newFrameH / viewport.h);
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
        startTileWPx: crop.tileWPx,
        startTileHPx: crop.tileHPx,
        startFrameW: frame.w,
        startFrameH: frame.h,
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
      aria-label="Sample-Foto-Crop (rechteckig, Nahtlos-Q)"
    >
      <img
        ref={imgRef}
        src={sample.objectUrl}
        alt=""
        className={styles.sample}
        style={{ transform: imgTransform }}
        draggable={false}
      />
      {frame.w > 0 && frame.h > 0 && (
        <>
          <div
            className={styles.letterbox}
            style={{ top: 0, left: 0, right: 0, height: frame.y }}
          />
          <div
            className={styles.letterbox}
            style={{
              top: frame.y + frame.h,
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
              height: frame.h,
            }}
          />
          <div
            className={styles.letterbox}
            style={{
              top: frame.y,
              left: frame.x + frame.w,
              right: 0,
              height: frame.h,
            }}
          />
          <div
            className={styles.cropOutline}
            style={{
              top: frame.y,
              left: frame.x,
              width: frame.w,
              height: frame.h,
            }}
            aria-hidden="true"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleHorizontal}`}
            style={{ top: frame.y - 6, left: frame.x, width: frame.w }}
            onMouseDown={startResize('top')}
            role="separator"
            aria-label="Kachel-Höhe per Drag anpassen (obere Kante)"
            aria-orientation="horizontal"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleHorizontal}`}
            style={{ top: frame.y + frame.h - 6, left: frame.x, width: frame.w }}
            onMouseDown={startResize('bottom')}
            role="separator"
            aria-label="Kachel-Höhe per Drag anpassen (untere Kante)"
            aria-orientation="horizontal"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleVertical}`}
            style={{ top: frame.y, left: frame.x - 6, height: frame.h }}
            onMouseDown={startResize('left')}
            role="separator"
            aria-label="Kachel-Breite per Drag anpassen (linke Kante)"
            aria-orientation="vertical"
          />
          <div
            className={`${styles.resizeHandle} ${styles.resizeHandleVertical}`}
            style={{ top: frame.y, left: frame.x + frame.w - 6, height: frame.h }}
            onMouseDown={startResize('right')}
            role="separator"
            aria-label="Kachel-Breite per Drag anpassen (rechte Kante)"
            aria-orientation="vertical"
          />
        </>
      )}
      <div className={styles.zoomHint} aria-hidden="true">
        Strg + Scrollrad zum Zoomen
      </div>
      <div className={styles.cropBadge} aria-live="polite">
        {cropRectPhoto.w > 0 && cropRectPhoto.h > 0 && (
          <>
            Crop {cropRectPhoto.w}×{cropRectPhoto.h} Foto-Pixel → {crop.tileWPx}×{crop.tileHPx}
          </>
        )}
      </div>
    </div>
  );
}
