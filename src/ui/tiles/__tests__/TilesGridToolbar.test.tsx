// TilesGridToolbar-Render-Tests (Schritt 2 des Wizards).
//
// Fälle:
//   - Komponieren-Button disabled ohne Sample.
//   - Komponieren-Button disabled, wenn Komposit das 4096-px-Limit reißt.
//   - Naht-Slider schreibt seamWidthPx.
//   - Soft-Edge-Toggle schreibt softEdge.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesStore } from '../../../state/tilesStore';
import { TilesGridToolbar } from '../TilesGridToolbar';

const VIEWPORT = { w: 800, h: 600 };

const SAMPLE = {
  file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
  width: 2000,
  height: 1500,
  objectUrl: 'blob:test',
};

beforeEach(() => {
  if (typeof URL.createObjectURL !== 'function') {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: () => 'blob:stub',
      revokeObjectURL: () => undefined,
    });
  }
  useTilesStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useTilesStore.getState().reset();
});

describe('TilesGridToolbar — disabled-Logik', () => {
  it('Komponieren-Button disabled ohne Sample', () => {
    render(<TilesGridToolbar viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /VERBINDEN/i }),
    ).toBeDisabled();
  });

  it('Komponieren-Button disabled, wenn Komposit-Limit gerissen wuerde', () => {
    useTilesStore.getState().setSample(SAMPLE);
    useTilesStore.getState().setTileSize(4100, 512);
    useTilesStore.getState().setCropZoomAndPan(0.4, 0, 0);
    render(<TilesGridToolbar viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /VERBINDEN/i }),
    ).toBeDisabled();
  });
});

describe('TilesGridToolbar — Naht-Slider + Soft-Edge', () => {
  it('Naht-Slider schreibt seamWidthPx', () => {
    render(<TilesGridToolbar viewport={VIEWPORT} />);
    const slider = screen.getByLabelText(/Naht-Breite in Pixeln/i);
    fireEvent.change(slider, { target: { value: '40' } });
    expect(useTilesStore.getState().seamWidthPx).toBe(40);
  });

  it('Soft-Edge-Toggle schreibt softEdge', () => {
    render(<TilesGridToolbar viewport={VIEWPORT} />);
    const checkbox = screen.getByLabelText(/Soft-Edge-Blend an Nähten/i);
    fireEvent.click(checkbox);
    expect(useTilesStore.getState().softEdge).toBe(true);
    fireEvent.click(checkbox);
    expect(useTilesStore.getState().softEdge).toBe(false);
  });
});
