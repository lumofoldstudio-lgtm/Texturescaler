// Quell-Maß-Feld: Leer-Hinweis bei frisch geladener Textur.
//
// Geprüft:
//   - Leere Maße (NaN) → neutraler Hinweis statt rotem Fehler.
//   - Gültige Maße → kein Hinweis, kein Fehler.
//   - Kleine a/b-Achsen-Marker rendern weiter (unverändert ggü. Quelle).

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import { useInputStore } from '../../../../state/inputStore';
import { useJobStore } from '../../../../state/jobStore';
import { SourceCmField } from '../SourceCmField';

beforeEach(() => {
  useInputStore.getState().reset();
  useJobStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useInputStore.getState().reset();
  useJobStore.getState().reset();
});

describe('SourceCmField', () => {
  it('rendert die kleinen Achsen-Marker a und b', () => {
    render(<SourceCmField />);
    expect(screen.getByText('a')).toBeInTheDocument();
    expect(screen.getByText('b')).toBeInTheDocument();
  });

  it('leere Maße → neutraler Hinweis, kein roter Fehler', () => {
    useInputStore.getState().setSourceCm([NaN, NaN]);
    render(<SourceCmField />);
    expect(
      screen.getByText(/realen Maße deiner Quell-Textur eingeben/i),
    ).toBeInTheDocument();
    expect(screen.queryByText(/müssen Zahlen sein/i)).toBeNull();
  });

  it('gueltige Maße → weder Hinweis noch Fehler', () => {
    useInputStore.getState().setSourceCm([60, 40]);
    render(<SourceCmField />);
    expect(
      screen.queryByText(/realen Maße deiner Quell-Textur eingeben/i),
    ).toBeNull();
    expect(screen.queryByText(/müssen/i)).toBeNull();
  });
});
