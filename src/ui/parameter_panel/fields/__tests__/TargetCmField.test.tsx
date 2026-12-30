// Ziel-Maß-Feld: A/B-Achsen-Marker + Eingabe-Verdrahtung.
//
// Geprüft:
//   - Große Marker A (vor Breite) / B (vor Höhe) rendern.
//   - Breite-Input schreibt nach ``target_cm[0]``, Höhe nach ``[1]``.
//   - Aspect-Lock bleibt von den Labels unberührt (Toggle setzt
//     ``aspect_lock_target``).

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useInputStore } from '../../../../state/inputStore';
import { useJobStore } from '../../../../state/jobStore';
import { TargetCmField } from '../TargetCmField';

beforeEach(() => {
  useInputStore.getState().reset();
  useJobStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useInputStore.getState().reset();
  useJobStore.getState().reset();
});

describe('TargetCmField', () => {
  it('rendert die grossen Achsen-Marker A und B', () => {
    render(<TargetCmField />);
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
    // Die Quell-Variante nutzt klein a/b — hier darf nichts Kleines
    // aus diesem Feld kommen.
    expect(screen.queryByText('a')).toBeNull();
    expect(screen.queryByText('b')).toBeNull();
  });

  it('Breite-Input schreibt nach target_cm[0], Hoehe nach target_cm[1]', () => {
    render(<TargetCmField />);

    const widthInput = screen.getByLabelText('Seite A (cm)');
    const heightInput = screen.getByLabelText('Seite B (cm)');

    fireEvent.change(widthInput, { target: { value: '250' } });
    expect(useInputStore.getState().target_cm[0]).toBe(250);

    fireEvent.change(heightInput, { target: { value: '180' } });
    expect(useInputStore.getState().target_cm[1]).toBe(180);
  });

  it('zeigt bei leeren Maßen einen neutralen Hinweis statt rotem Fehler', () => {
    useInputStore.getState().setTargetCm([NaN, NaN]);
    render(<TargetCmField />);
    expect(
      screen.getByText(/gewünschten Zielmaße eingeben/i),
    ).toBeInTheDocument();
    // Im Leer-Zustand kein roter „muss eine Zahl sein"-Fehler.
    expect(screen.queryByText(/müssen Zahlen sein/i)).toBeNull();
  });

  it('Aspect-Lock-Toggle bleibt funktional (setzt aspect_lock_target)', () => {
    render(<TargetCmField />);
    expect(useInputStore.getState().aspect_lock_target).toBe(false);

    const lock = screen.getByRole('checkbox');
    fireEvent.click(lock);
    expect(useInputStore.getState().aspect_lock_target).toBe(true);
  });
});
