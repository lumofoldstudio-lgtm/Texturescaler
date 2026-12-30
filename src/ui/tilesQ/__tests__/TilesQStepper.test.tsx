// TilesQStepper-Render-Tests.
//
// Deckt die Freischalt-Logik: Schritt 2 erst mit Sample, Schritt 3 erst mit Komposition; aktiver
// Schritt via aria-current; Klick auf einen freigeschalteten Schritt schreibt ``step`` in den
// Store.

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { TilesQStepper } from '../TilesQStepper';

const SAMPLE = {
  file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
  width: 2000,
  height: 1500,
  objectUrl: 'blob:test',
};

function makeComposition() {
  return {
    masterId: 'abc',
    url: '/api/v1/master/abc',
    metaUrl: '/api/v1/master/abc/meta',
    tileWPx: 512,
    tileHPx: 512,
    compositeWPx: 1024,
    compositeHPx: 1024,
    cropRect: { x: 0, y: 0, w: 700, h: 700 },
    grid: [{ row: 0, col: 0, rot90: 0 as const, flip_x: false, flip_y: false }],
    seamWidthPx: 24,
    patchPx: 128,
    tolerance: 0.1,
    sourceFilename: 'marmor.png',
    seed: 0,
    createdAt: '2026-06-09T00:00:00Z',
    previewObjectUrl: 'blob:comp',
  };
}

beforeEach(() => {
  useTilesQStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useTilesQStore.getState().reset();
});

describe('TilesQStepper — Freischalt-Logik', () => {
  it('ohne Sample: Schritt 2+3 disabled, Schritt 1 aktiv', () => {
    render(<TilesQStepper />);
    expect(
      screen.getByRole('navigation', { name: /Kacheln-Q-Wizard/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Zuschnitt/i })).toHaveAttribute(
      'aria-current',
      'step',
    );
    expect(screen.getByRole('button', { name: /Kacheln/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Vorschau/i })).toBeDisabled();
  });

  it('mit Sample: Schritt 2 enabled, Schritt 3 weiter disabled', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    render(<TilesQStepper />);
    expect(screen.getByRole('button', { name: /Kacheln/i })).toBeEnabled();
    expect(screen.getByRole('button', { name: /Vorschau/i })).toBeDisabled();
  });

  it('mit Komposition: Schritt 3 enabled', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    useTilesQStore.getState().setComposeDone(makeComposition());
    render(<TilesQStepper />);
    expect(screen.getByRole('button', { name: /Vorschau/i })).toBeEnabled();
  });
});

describe('TilesQStepper — Klick schaltet step', () => {
  it('Klick auf freigeschalteten Schritt schreibt step in den Store', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    render(<TilesQStepper />);
    fireEvent.click(screen.getByRole('button', { name: /Kacheln/i }));
    expect(useTilesQStore.getState().step).toBe('grid');
  });

  it('Klick auf disabled-Schritt aendert step nicht', () => {
    render(<TilesQStepper />);
    fireEvent.click(screen.getByRole('button', { name: /Vorschau/i }));
    expect(useTilesQStore.getState().step).toBe('crop');
  });
});
