// Rotations-Regler als Gradskala-Leiste IM Vorschau-Canvas. Ersetzt den früheren Range-Slider aus
// der Prep-Zone (der Number-Input dort bleibt als exakte Eingabe).
//
// Kein neuer Datenfluss: bindet ``value`` (= Store-``prepRotateDraft``) und
// meldet ``onChange`` beim Ziehen (Live-CSS-Rotation der Vorschau) sowie
// ``onCommit`` beim Loslassen (schreibt ``prepOps`` über die Store-Action
// ``commitPrepRotate`` — identisch zum früheren Slider-Commit).
//
// Pointer-Events: nur die Skala-Leiste (unteres Band) fängt die Maus; der
// Rest der Bühne bleibt frei. Der Aufrufer (DetailPane) blendet das Overlay
// bei aktivem Crop aus, damit es nicht mit den Crop-Griffen kollidiert.
//
// Import-Regel: ``ui → state, lib, styles, ui``.

import { useRef } from 'react';

import styles from './LibraryPanel.module.css';

/** Raster der sichtbaren Skala-Ticks in Grad (alle 5°). */
const TICK_STEP_DEG = 5;
/** Tastatur-Schrittweite (Pfeiltasten). */
const KEY_STEP_DEG = 1;

interface RotationScaleOverlayProps {
  /** Aktueller Winkel in Grad (Live-Draft). */
  value: number;
  min: number;
  max: number;
  /** Live beim Ziehen / Tastendruck. */
  onChange: (deg: number) => void;
  /** Commit beim Loslassen / Tastendruck. */
  onCommit: (deg: number) => void;
}

/** Auf 0,1°-Schritte runden (vermeidet lange Float-Schwänze im Number-Input). */
function snap(deg: number): number {
  return Math.round(deg * 10) / 10;
}

/** Deutsche Dezimaldarstellung (Komma) mit einer Nachkommastelle. */
function formatDeg(deg: number): string {
  return deg.toFixed(1).replace('.', ',');
}

export function RotationScaleOverlay({
  value,
  min,
  max,
  onChange,
  onCommit,
}: RotationScaleOverlayProps) {
  const trackRef = useRef<HTMLDivElement>(null);
  const draggingRef = useRef(false);

  const clamp = (deg: number): number => Math.max(min, Math.min(max, deg));
  const fraction = (deg: number): number => (clamp(deg) - min) / (max - min);

  /** Pixel-Position → Grad über die gemessene Skala-Breite. */
  const degFromClientX = (clientX: number): number => {
    const el = trackRef.current;
    if (el === null) return value;
    const rect = el.getBoundingClientRect();
    if (rect.width === 0) return value;
    const f = (clientX - rect.left) / rect.width;
    return snap(clamp(min + f * (max - min)));
  };

  const handleMove = (event: MouseEvent): void => {
    if (!draggingRef.current) return;
    onChange(degFromClientX(event.clientX));
  };

  const handleUp = (event: MouseEvent): void => {
    if (!draggingRef.current) return;
    draggingRef.current = false;
    window.removeEventListener('mousemove', handleMove);
    window.removeEventListener('mouseup', handleUp);
    onCommit(degFromClientX(event.clientX));
  };

  const handleMouseDown = (event: React.MouseEvent<HTMLDivElement>): void => {
    if (event.button !== 0) return;
    event.preventDefault();
    draggingRef.current = true;
    onChange(degFromClientX(event.clientX)); // Sprung zur Klick-Position
    window.addEventListener('mousemove', handleMove);
    window.addEventListener('mouseup', handleUp);
  };

  const handleKeyDown = (event: React.KeyboardEvent<HTMLDivElement>): void => {
    let next = value;
    switch (event.key) {
      case 'ArrowLeft':
      case 'ArrowDown':
        next = clamp(snap(value - KEY_STEP_DEG));
        break;
      case 'ArrowRight':
      case 'ArrowUp':
        next = clamp(snap(value + KEY_STEP_DEG));
        break;
      case 'Home':
        next = min;
        break;
      case 'End':
        next = max;
        break;
      default:
        return;
    }
    event.preventDefault();
    onChange(next);
    onCommit(next);
  };

  // Tick-Positionen (alle 5°, von min..max). Über Index aufbauen, damit kein
  // Float-Drift die Keys kollidieren lässt.
  const tickCount = Math.round((max - min) / TICK_STEP_DEG);
  const ticks = Array.from({ length: tickCount + 1 }, (_, i) =>
    snap(min + i * TICK_STEP_DEG),
  );

  const thumbLeft = `${fraction(value) * 100}%`;

  return (
    <div className={styles.rotationScaleOverlay}>
      <div
        ref={trackRef}
        className={styles.rotationScaleTrack}
        role="slider"
        tabIndex={0}
        aria-label="Rotation"
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={snap(value)}
        aria-valuetext={`${formatDeg(value)} Grad`}
        onMouseDown={handleMouseDown}
        onKeyDown={handleKeyDown}
      >
        {ticks.map((deg) => {
          const isZero = Math.abs(deg) < 0.001;
          return (
            <span
              key={deg}
              className={`${styles.rotationScaleTick} ${
                isZero ? styles.rotationScaleTickZero : ''
              }`}
              style={{ left: `${fraction(deg) * 100}%` }}
            />
          );
        })}
        <span className={styles.rotationScaleThumb} style={{ left: thumbLeft }} />
        <span className={styles.rotationScaleReadout} style={{ left: thumbLeft }}>
          {formatDeg(value)} °
        </span>
      </div>
    </div>
  );
}
