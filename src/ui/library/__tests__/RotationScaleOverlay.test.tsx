// RotationScaleOverlay: Pixel→Grad-Mapping, Commit beim Loslassen, Tastatur-Zugänglichkeit,
// deutsche Grad-Anzeige. jsdom liefert keine echte Geometrie → die Skala-Breite (200 px) wird per
// ``getBoundingClientRect``-Spy gestellt.

import { afterEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { RotationScaleOverlay } from '../RotationScaleOverlay';

afterEach(cleanup);

function renderOverlay(value = 0) {
  const onChange = vi.fn();
  const onCommit = vi.fn();
  render(
    <RotationScaleOverlay
      value={value}
      min={-45}
      max={45}
      onChange={onChange}
      onCommit={onCommit}
    />,
  );
  const track = screen.getByRole('slider', { name: /Rotation/i });
  vi.spyOn(track, 'getBoundingClientRect').mockReturnValue({
    left: 0,
    top: 0,
    right: 200,
    bottom: 26,
    width: 200,
    height: 26,
    x: 0,
    y: 0,
    toJSON: () => ({}),
  } as DOMRect);
  return { track, onChange, onCommit };
}

describe('RotationScaleOverlay', () => {
  it('Klick+Drag mappt Pixel auf Grad und committet beim Loslassen', () => {
    const { track, onChange, onCommit } = renderOverlay(0);
    // 200px-Skala, Bereich ±45. clientX=150 → fraction 0.75 → -45 + 0.75*90 = 22,5°.
    fireEvent.mouseDown(track, { button: 0, clientX: 150 });
    expect(onChange).toHaveBeenLastCalledWith(22.5);
    // Ziehen auf die Mitte (clientX=100 → fraction 0.5 → 0°).
    fireEvent.mouseMove(window, { clientX: 100 });
    expect(onChange).toHaveBeenLastCalledWith(0);
    // Loslassen committet den finalen Wert.
    fireEvent.mouseUp(window, { clientX: 100 });
    expect(onCommit).toHaveBeenCalledWith(0);
  });

  it('klemmt am Maximum, wenn die Maus ueber die Skala hinausgeht', () => {
    const { track, onChange } = renderOverlay(0);
    fireEvent.mouseDown(track, { button: 0, clientX: 999 });
    expect(onChange).toHaveBeenLastCalledWith(45);
  });

  it('Pfeiltasten aendern den Winkel und committen sofort', () => {
    const { track, onChange, onCommit } = renderOverlay(0);
    fireEvent.keyDown(track, { key: 'ArrowRight' });
    expect(onChange).toHaveBeenCalledWith(1);
    expect(onCommit).toHaveBeenCalledWith(1);
  });

  it('zeigt die Grad-Anzeige mit deutschem Dezimalkomma', () => {
    renderOverlay(11.3);
    expect(screen.getByText(/11,3 °/)).toBeInTheDocument();
  });

  it('setzt korrekte ARIA-Slider-Attribute', () => {
    const { track } = renderOverlay(5);
    expect(track).toHaveAttribute('aria-valuemin', '-45');
    expect(track).toHaveAttribute('aria-valuemax', '45');
    expect(track).toHaveAttribute('aria-valuenow', '5');
  });
});
