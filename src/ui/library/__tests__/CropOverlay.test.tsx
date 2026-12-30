// CropOverlay-Drag-Smokes: ein simulierter Drag an einem Handle schreibt normalisierte Fraktionen
// relativ zur Bühnen-Größe.

import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { CropOverlay } from '../CropOverlay';

afterEach(cleanup);

describe('CropOverlay', () => {
  it('Drag an der Ecke unten rechts committet die erwarteten Fraktionen', () => {
    const onDraft = vi.fn();
    const onCommit = vi.fn();
    // Bühne 200×100; Start-Rahmen 80% zentriert → px (20,10) .. (180,90).
    render(
      <CropOverlay
        stageW={200}
        stageH={100}
        crop={{ x: 0.1, y: 0.1, w: 0.8, h: 0.8 }}
        bounds={{ x: 0, y: 0, w: 1, h: 1 }}
        onDraft={onDraft}
        onCommit={onCommit}
      />,
    );
    const handle = screen.getByRole('separator', { name: /Ecke unten rechts/i });
    fireEvent.mouseDown(handle, { button: 0, clientX: 180, clientY: 90 });
    // dx=-20, dy=-10 → x1 180→160, y1 90→80 (Eck-Handle 'se' zieht beide Kanten).
    fireEvent.mouseMove(window, { clientX: 160, clientY: 80 });
    fireEvent.mouseUp(window, { clientX: 160, clientY: 80 });

    expect(onDraft).toHaveBeenCalled();
    expect(onCommit).toHaveBeenCalledTimes(1);
    const arg = onCommit.mock.calls.at(-1)?.[0] as {
      x: number;
      y: number;
      w: number;
      h: number;
    };
    expect(arg.x).toBeCloseTo(0.1); // x0 20/200
    expect(arg.y).toBeCloseTo(0.1); // y0 10/100
    expect(arg.w).toBeCloseTo(0.7); // (160-20)/200
    expect(arg.h).toBeCloseTo(0.7); // (80-10)/100
  });

  it('Verschieben per Rahmen-Flaeche klemmt am Buehnenrand', () => {
    const onDraft = vi.fn();
    const onCommit = vi.fn();
    render(
      <CropOverlay
        stageW={200}
        stageH={100}
        crop={{ x: 0.1, y: 0.1, w: 0.8, h: 0.8 }}
        bounds={{ x: 0, y: 0, w: 1, h: 1 }}
        onDraft={onDraft}
        onCommit={onCommit}
      />,
    );
    const rect = screen.getByRole('button', { name: /verschieben/i });
    fireEvent.mouseDown(rect, { button: 0, clientX: 0, clientY: 0 });
    // Weit nach links/oben schieben → an die Kante (x=0, y=0) geklemmt.
    fireEvent.mouseMove(window, { clientX: -500, clientY: -500 });
    fireEvent.mouseUp(window, { clientX: -500, clientY: -500 });
    const arg = onCommit.mock.calls.at(-1)?.[0] as { x: number; y: number };
    expect(arg.x).toBeCloseTo(0); // an den linken Rand geklemmt
    expect(arg.y).toBeCloseTo(0); // an den oberen Rand geklemmt
  });

  it('Resize ueber die bounds hinaus wird auf die Klemm-Region geklemmt', () => {
    const onDraft = vi.fn();
    const onCommit = vi.fn();
    // Bühne 200×100; Bounds = schwarz-freie Region {0.25,0.25,0.5,0.5}
    // → px (50,25)..(150,75). Start-Rahmen sitzt darin (60,30)..(140,70).
    render(
      <CropOverlay
        stageW={200}
        stageH={100}
        crop={{ x: 0.3, y: 0.3, w: 0.4, h: 0.4 }}
        bounds={{ x: 0.25, y: 0.25, w: 0.5, h: 0.5 }}
        onDraft={onDraft}
        onCommit={onCommit}
      />,
    );
    const handle = screen.getByRole('separator', { name: /Ecke unten rechts/i });
    // se-Handle weit nach unten rechts ziehen (über den Bühnenrand hinaus) →
    // x1/y1 dürfen die Bounds-Kante (150,75) nicht überschreiten.
    fireEvent.mouseDown(handle, { button: 0, clientX: 140, clientY: 70 });
    fireEvent.mouseMove(window, { clientX: 999, clientY: 999 });
    fireEvent.mouseUp(window, { clientX: 999, clientY: 999 });
    const arg = onCommit.mock.calls.at(-1)?.[0] as {
      x: number;
      y: number;
      w: number;
      h: number;
    };
    // x1 = 150px → x+w = 0.75; y1 = 75px → y+h = 0.75. Nicht ins Schwarze.
    expect(arg.x + arg.w).toBeCloseTo(0.75, 5);
    expect(arg.y + arg.h).toBeCloseTo(0.75, 5);
  });

  it('Verschieben klemmt am Bounds-Rand (nicht am Buehnenrand)', () => {
    const onDraft = vi.fn();
    const onCommit = vi.fn();
    render(
      <CropOverlay
        stageW={200}
        stageH={100}
        crop={{ x: 0.3, y: 0.3, w: 0.2, h: 0.2 }}
        bounds={{ x: 0.25, y: 0.25, w: 0.5, h: 0.5 }}
        onDraft={onDraft}
        onCommit={onCommit}
      />,
    );
    const rect = screen.getByRole('button', { name: /verschieben/i });
    fireEvent.mouseDown(rect, { button: 0, clientX: 0, clientY: 0 });
    // Weit nach links/oben → an die BOUNDS-Kante (0.25/0.25), nicht an 0/0.
    fireEvent.mouseMove(window, { clientX: -999, clientY: -999 });
    fireEvent.mouseUp(window, { clientX: -999, clientY: -999 });
    const arg = onCommit.mock.calls.at(-1)?.[0] as { x: number; y: number };
    expect(arg.x).toBeCloseTo(0.25, 5);
    expect(arg.y).toBeCloseTo(0.25, 5);
  });
});
