// Crop-Overlay: interaktiver Zuschnitt-Rahmen über der DetailPane-Vorschau-Bühne. Acht
// Resize-Handles (vier Ecken + vier Kantenmitten) + Verschieben per Drag im Rahmen, Dim-Maske
// außerhalb. Ausgabe = normalisierte Fraktionen relativ zur Bühne — und die Bühne
// (``detailPreviewRotateStage``) ist exakt die post-Transform-Bounding-Box, also schneidet der
// Rahmen WYSIWYG den sichtbaren Stand.
//
// Drag-/Resize-Mathematik abgeschaut von
// ``src/ui/composer/CropCanvas.tsx`` (window-Listener + Start-Snapshot),
// aber hier: freies (nicht-quadratisches) Rechteck mit Eck-Handles, auf
// die gemessene Stage-Box gerechnet statt aufs Sample-Foto. Wie CropCanvas
// definieren wir die Move-/Up-Handler im Render-Body: der bei MouseDown
// registrierte Listener-Satz hält den Start-Snapshot (``dragRef``) und
// die stabile Stage-Größe, Re-Renders durch ``onDraft`` stören ihn nicht.
//
// Import-Regel: ``ui → state, lib, styles, ui``.

import { useRef } from 'react';

import type { CropRect } from '../../lib/libraryTypes';

import styles from './LibraryPanel.module.css';

/** Mindest-Kantenlänge des Rahmens in Bühnen-Pixeln (verhindert einen
 * zur Linie kollabierten Crop). */
const MIN_CROP_PX = 12;

type Handle = 'move' | 'n' | 's' | 'e' | 'w' | 'nw' | 'ne' | 'sw' | 'se';

/** Acht Resize-Griffe + ihre ARIA-Labels. Reihenfolge row-major für eine
 * vorhersehbare DOM-Folge (Tests/Tab-Reihenfolge). */
const HANDLES: ReadonlyArray<{
  handle: Exclude<Handle, 'move'>;
  label: string;
  cursor: string;
}> = [
  { handle: 'nw', label: 'Ecke oben links', cursor: 'nwse-resize' },
  { handle: 'n', label: 'Kante oben', cursor: 'ns-resize' },
  { handle: 'ne', label: 'Ecke oben rechts', cursor: 'nesw-resize' },
  { handle: 'w', label: 'Kante links', cursor: 'ew-resize' },
  { handle: 'e', label: 'Kante rechts', cursor: 'ew-resize' },
  { handle: 'sw', label: 'Ecke unten links', cursor: 'nesw-resize' },
  { handle: 's', label: 'Kante unten', cursor: 'ns-resize' },
  { handle: 'se', label: 'Ecke unten rechts', cursor: 'nwse-resize' },
];

interface DragState {
  handle: Handle;
  startMouseX: number;
  startMouseY: number;
  /** Start-Kanten in Bühnen-Pixeln (Snapshot bei MouseDown). */
  x0: number;
  y0: number;
  x1: number;
  y1: number;
}

interface CropOverlayProps {
  /** Bühnen-Maße in px (= post-Transform-Bounding-Box). */
  stageW: number;
  stageH: number;
  /** Aktuell anzuzeigender Rahmen (Fraktionen 0..1). */
  crop: CropRect;
  /** Schwarz-freie Klemm-Region (Fraktionen 0..1 relativ zur Bühne). Drag/Resize klemmen gegen
   * diese Bounds statt gegen die ganze Bühne, sodass der Rahmen nie ins Schwarze gezogen werden
   * kann. Bei gefülltem Render / ``rotate_deg == 0`` ist das ``{0,0,1,1}`` (ganze Bühne frei). */
  bounds: CropRect;
  /** Live-Update beim Ziehen (jeder MouseMove). */
  onDraft: (crop: CropRect) => void;
  /** Commit bei MouseUp. */
  onCommit: (crop: CropRect) => void;
}

export function CropOverlay({
  stageW,
  stageH,
  crop,
  bounds,
  onDraft,
  onCommit,
}: CropOverlayProps) {
  const dragRef = useRef<DragState | null>(null);

  // Anzuzeigender Rahmen in px (aus den Fraktionen).
  const left = crop.x * stageW;
  const top = crop.y * stageH;
  const width = crop.w * stageW;
  const height = crop.h * stageH;

  const toFractions = (x0: number, y0: number, x1: number, y1: number): CropRect => ({
    x: x0 / stageW,
    y: y0 / stageH,
    w: (x1 - x0) / stageW,
    h: (y1 - y0) / stageH,
  });

  // Klemm-Region in Bühnen-Pixeln (aus den Fraktions-Bounds). Statt hart auf die Bühne (früher
  // 0..stageW/0..stageH) klemmen Drag und Resize gegen dieses Rechteck — bei Rotation ist es das
  // schwarz-freie Innenrechteck, sonst die ganze Bühne. So kann der Rahmen nie ins Schwarze.
  const bx0 = bounds.x * stageW;
  const by0 = bounds.y * stageH;
  const bx1 = (bounds.x + bounds.w) * stageW;
  const by1 = (bounds.y + bounds.h) * stageH;

  /** Neue Kanten aus Start-Snapshot + Maus-Delta, auf die Klemm-Region
   * ``[bx0,bx1] × [by0,by1]`` geklemmt; ``MIN_CROP_PX`` bleibt die
   * Mindest-Kantenlänge. */
  const computeRect = (
    d: DragState,
    dx: number,
    dy: number,
  ): { x0: number; y0: number; x1: number; y1: number } => {
    let { x0, y0, x1, y1 } = d;
    if (d.handle === 'move') {
      const w = x1 - x0;
      const h = y1 - y0;
      const nx0 = Math.max(bx0, Math.min(x0 + dx, bx1 - w));
      const ny0 = Math.max(by0, Math.min(y0 + dy, by1 - h));
      return { x0: nx0, y0: ny0, x1: nx0 + w, y1: ny0 + h };
    }
    if (d.handle.includes('w')) {
      x0 = Math.max(bx0, Math.min(x0 + dx, x1 - MIN_CROP_PX));
    }
    if (d.handle.includes('e')) {
      x1 = Math.min(bx1, Math.max(x1 + dx, x0 + MIN_CROP_PX));
    }
    if (d.handle.includes('n')) {
      y0 = Math.max(by0, Math.min(y0 + dy, y1 - MIN_CROP_PX));
    }
    if (d.handle.includes('s')) {
      y1 = Math.min(by1, Math.max(y1 + dy, y0 + MIN_CROP_PX));
    }
    return { x0, y0, x1, y1 };
  };

  const handleMove = (event: MouseEvent): void => {
    const d = dragRef.current;
    if (d === null) return;
    const r = computeRect(d, event.clientX - d.startMouseX, event.clientY - d.startMouseY);
    onDraft(toFractions(r.x0, r.y0, r.x1, r.y1));
  };

  const handleUp = (event: MouseEvent): void => {
    const d = dragRef.current;
    if (d === null) return;
    const r = computeRect(d, event.clientX - d.startMouseX, event.clientY - d.startMouseY);
    dragRef.current = null;
    window.removeEventListener('mousemove', handleMove);
    window.removeEventListener('mouseup', handleUp);
    onCommit(toFractions(r.x0, r.y0, r.x1, r.y1));
  };

  const startDrag =
    (handle: Handle) =>
    (event: React.MouseEvent<HTMLDivElement>): void => {
      if (event.button !== 0) return;
      event.preventDefault();
      event.stopPropagation();
      dragRef.current = {
        handle,
        startMouseX: event.clientX,
        startMouseY: event.clientY,
        x0: left,
        y0: top,
        x1: left + width,
        y1: top + height,
      };
      window.addEventListener('mousemove', handleMove);
      window.addEventListener('mouseup', handleUp);
    };

  const handlePoint = (handle: Exclude<Handle, 'move'>): { x: number; y: number } => {
    const cx = handle.includes('w') ? left : handle.includes('e') ? left + width : left + width / 2;
    const cy = handle.includes('n') ? top : handle.includes('s') ? top + height : top + height / 2;
    return { x: cx, y: cy };
  };

  return (
    <div className={styles.cropOverlay} aria-label="Zuschneiden-Werkzeug">
      {/* Dim-Maske: vier Rechtecke außerhalb des Rahmens (pointer-events
          none — rein visuell). */}
      <div className={styles.cropDim} style={{ top: 0, left: 0, right: 0, height: top }} />
      <div
        className={styles.cropDim}
        style={{ top: top + height, left: 0, right: 0, bottom: 0 }}
      />
      <div className={styles.cropDim} style={{ top, left: 0, width: left, height }} />
      <div
        className={styles.cropDim}
        style={{ top, left: left + width, right: 0, height }}
      />
      {/* Rahmen-Fläche = Verschieben per Drag. */}
      <div
        className={styles.cropRect}
        style={{ top, left, width, height }}
        onMouseDown={startDrag('move')}
        role="button"
        aria-label="Ausschnitt verschieben"
      />
      {/* Acht Resize-Handles. Windows-Fotoanzeige-Stil: Ecken sind weiße
          L-Winkel (``cropHandleCorner``), Kantenmitten kurze Striche
          (``cropHandleEdge``). Die sichtbare Markierung zeichnet das CSS per
          Pseudo-Element; das 16-px-Div bleibt transparente Hit-Zone. Die
          Orientierung pro Ecke/Kante steuert ``data-handle`` (CSS-Attribut-
          Selektor). Drag-/ARIA-/Cursor-Logik unverändert. */}
      {HANDLES.map(({ handle, label, cursor }) => {
        const { x, y } = handlePoint(handle);
        const isCorner = handle.length === 2;
        return (
          <div
            key={handle}
            data-handle={handle}
            className={`${styles.cropHandle} ${
              isCorner ? styles.cropHandleCorner : styles.cropHandleEdge
            }`}
            style={{ left: x, top: y, cursor }}
            onMouseDown={startDrag(handle)}
            role="separator"
            aria-label={`Ausschnitt anpassen: ${label}`}
          />
        );
      })}
    </div>
  );
}
