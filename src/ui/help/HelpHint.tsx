// In-App-Hilfe: klickbares "?"-Icon mit Popover.
//
// Wiederverwendbare Komponente für kontextuelle Erklärungen an den
// wichtigsten Bedien-Elementen (Modus-Tabs, Workflow-Knöpfe,
// Parameter-Felder, DropZone). Klick auf den Trigger öffnet ein
// kleines Popover mit der Erklärung; ESC oder Klick irgendwohin
// außerhalb schließt es wieder.
//
// Bewusst kein neues npm-Paket — die App-Regel verbietet das. Positionierung ist absolute im
// Container-Wrapper; das reicht für kurze Hilfe-Bubbles und vermeidet die Komplexität einer
// Floating-UI-Engine.

import { useEffect, useId, useRef, useState, type ReactNode } from 'react';

import styles from './HelpHint.module.css';

export interface HelpHintProps {
  /** Text oder Markup, der im Popover gezeigt wird. */
  children: ReactNode;
  /** Optionaler Heading-Titel über dem Hilfe-Text. */
  title?: string;
  /**
   * Wo das Popover relativ zum "?"-Icon erscheint. Default ``bottom``.
   * ``top`` ist sinnvoll, wenn das Element weit unten im Layout sitzt.
   */
  placement?: 'top' | 'bottom' | 'left' | 'right';
  /** Aria-Label für den Trigger. Default ``Hilfe anzeigen``. */
  ariaLabel?: string;
  /**
   * Wenn ``true``, wird der Trigger etwas kleiner und mit weniger
   * Kontrast — für dichte Layouts wie Number-Inputs in einer Reihe.
   */
  compact?: boolean;
}

export function HelpHint({
  children,
  title,
  placement = 'bottom',
  ariaLabel = 'Hilfe anzeigen',
  compact = false,
}: HelpHintProps) {
  const [open, setOpen] = useState(false);
  const wrapperRef = useRef<HTMLSpanElement | null>(null);
  const popoverId = useId();

  // Outside-Click + ESC. Pointerdown statt click, damit der Popover
  // schon beim Druck schließt, bevor ein anderer Trigger seinen
  // eigenen click verarbeitet — sonst kann ein Klick auf ein zweites
  // "?"-Icon das alte Popover offen lassen.
  useEffect(() => {
    if (!open) return;
    const handlePointer = (event: PointerEvent) => {
      const wrapper = wrapperRef.current;
      if (wrapper === null) return;
      if (event.target instanceof Node && wrapper.contains(event.target)) return;
      setOpen(false);
    };
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === 'Escape') setOpen(false);
    };
    document.addEventListener('pointerdown', handlePointer, true);
    document.addEventListener('keydown', handleKey);
    return () => {
      document.removeEventListener('pointerdown', handlePointer, true);
      document.removeEventListener('keydown', handleKey);
    };
  }, [open]);

  const popoverClass = `${styles.popover} ${styles[`placement_${placement}`]}`;

  return (
    <span ref={wrapperRef} className={styles.wrapper}>
      <button
        type="button"
        className={`${styles.trigger} ${compact ? styles.triggerCompact : ''} ${open ? styles.triggerOpen : ''}`}
        aria-label={ariaLabel}
        aria-expanded={open}
        aria-controls={open ? popoverId : undefined}
        onClick={(event) => {
          event.stopPropagation();
          setOpen((prev) => !prev);
        }}
      >
        ?
      </button>
      {open && (
        <div
          id={popoverId}
          role="tooltip"
          className={popoverClass}
          // Klicks im Popover sollen nicht zum Wrapper-Outside-Handler
          // hochsprudeln (der schaut zwar bereits ``wrapper.contains``,
          // aber stopPropagation entkoppelt zusätzlich von darunter
          // liegenden Klick-Handlern, z.B. dem Modus-Tab).
          onClick={(event) => event.stopPropagation()}
        >
          {title !== undefined && <div className={styles.title}>{title}</div>}
          <div className={styles.body}>{children}</div>
        </div>
      )}
    </span>
  );
}
