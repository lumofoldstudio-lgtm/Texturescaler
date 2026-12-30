// TilesQGridToolbar-Render-Tests (Schritt 2 des Q-Wizards).
//
// Grid-Hälfte der früheren kombinierten TilesQToolbar: Naht-Slider, Patch-Slider (dynamische
// Range + Auto-Clamp), Komponieren-Disabled-Logik (composeBlocked). Seed-Bedienelemente leben seit
// nur in Schritt 3.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { TilesQGridToolbar } from '../TilesQGridToolbar';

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
  useTilesQStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useTilesQStore.getState().reset();
});

describe('TilesQGridToolbar — disabled-Logik', () => {
  it('Komponieren-Button disabled ohne Sample', () => {
    render(<TilesQGridToolbar viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /^KACHEL VERBINDEN$/i }),
    ).toBeDisabled();
  });

  it('Komponieren-Button disabled, wenn Komposit-Limit gerissen wuerde', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    useTilesQStore.getState().setTileSize(4100, 512);
    useTilesQStore.getState().setCropZoomAndPan(0.4, 0, 0);
    render(<TilesQGridToolbar viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /^KACHEL VERBINDEN$/i }),
    ).toBeDisabled();
  });
});

describe('TilesQGridToolbar — Naht-Slider', () => {
  it('Naht-Slider schreibt seamWidthPx', () => {
    render(<TilesQGridToolbar viewport={VIEWPORT} />);
    const slider = screen.getByLabelText(/Naht-Breite in Pixeln/i);
    fireEvent.change(slider, { target: { value: '40' } });
    expect(useTilesQStore.getState().seamWidthPx).toBe(40);
  });
});

describe('TilesQGridToolbar — Patch-Slider', () => {
  it('Patch-Slider schreibt patchPx in den Store', () => {
    // Tile 512x512 → dynamicMax = 256, Slider muss 200 akzeptieren.
    useTilesQStore.getState().setTileSize(512, 512);
    render(<TilesQGridToolbar viewport={VIEWPORT} />);
    const slider = screen.getByLabelText(/Quilting-Patch-Kantenlänge/i);
    fireEvent.change(slider, { target: { value: '200' } });
    expect(useTilesQStore.getState().patchPx).toBe(200);
  });

  it('Patch-Slider clamped automatisch beim Tile-Size-Wechsel', async () => {
    // patchPx ist erst 128, passt zu 512x512-Tile. Beim Setzen auf
    // 64x64 (dynamicMax = 32) muss der Store-Wert automatisch auf 32
    // sinken (useEffect-clamp).
    useTilesQStore.getState().setTileSize(512, 512);
    useTilesQStore.getState().setPatchPx(128);
    const { rerender } = render(<TilesQGridToolbar viewport={VIEWPORT} />);
    expect(useTilesQStore.getState().patchPx).toBe(128);
    useTilesQStore.getState().setTileSize(64, 64);
    rerender(<TilesQGridToolbar viewport={VIEWPORT} />);
    await new Promise((resolve) => setTimeout(resolve, 0));
    expect(useTilesQStore.getState().patchPx).toBeLessThanOrEqual(32);
  });
});

// Seed-Feld + Würfel wurden aus Schritt 2 entfernt (sie wirken nicht auf die Live-Grid-Grafik).
// Regress: sie tauchen hier nicht auf.
describe('TilesQGridToolbar — kein Seed-Bedienelement in Schritt 2', () => {
  it('zeigt weder Seed-Input noch Wuerfel-Button', () => {
    render(<TilesQGridToolbar viewport={VIEWPORT} />);
    expect(screen.queryByLabelText(/Quilting-Seed/i)).toBeNull();
    expect(screen.queryByRole('button', { name: /Seed würfeln/i })).toBeNull();
  });
});
