// TilesCropToolbar-Render-Tests (Schritt 1 des Wizards).
//
// Fälle:
//   - Tile-W-Input clamped auf [16, 4096].
//   - Tile-H-Input setzt nur tileHPx, lässt tileWPx unangetastet.
//   - „Weiter zu Kacheln"-Button disabled ohne Sample.
//   - „Weiter zu Kacheln"-Button enabled mit Sample, Klick setzt step=grid.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesStore } from '../../../state/tilesStore';
import { TilesCropToolbar } from '../TilesCropToolbar';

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

describe('TilesCropToolbar — Tile-Inputs', () => {
  it('Tile-W-Input clamped auf [16, 4096] beim Commit (Blur)', () => {
    render(<TilesCropToolbar viewport={VIEWPORT} />);
    const input = screen.getByRole('spinbutton', {
      name: /Kachel-Breite in Pixeln/i,
    });
    fireEvent.change(input, { target: { value: '10000' } });
    fireEvent.blur(input);
    expect(useTilesStore.getState().crop.tileWPx).toBe(4096);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '5' } });
    fireEvent.blur(input);
    expect(useTilesStore.getState().crop.tileWPx).toBe(16);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '256' } });
    fireEvent.blur(input);
    expect(useTilesStore.getState().crop.tileWPx).toBe(256);
  });

  it('Zwischen-Tipps clampen NICHT, Store bleibt unangetastet bis Blur', () => {
    render(<TilesCropToolbar viewport={VIEWPORT} />);
    const input = screen.getByRole('spinbutton', {
      name: /Kachel-Breite in Pixeln/i,
    });
    // Default ist 512 — User tippt "5" auf dem Weg zu "512", darf
    // unterwegs NICHT auf 16 springen.
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '5' } });
    expect(useTilesStore.getState().crop.tileWPx).toBe(512);
    fireEvent.change(input, { target: { value: '51' } });
    expect(useTilesStore.getState().crop.tileWPx).toBe(512);
    fireEvent.change(input, { target: { value: '512' } });
    fireEvent.blur(input);
    expect(useTilesStore.getState().crop.tileWPx).toBe(512);
  });

  it('Tile-H-Input setzt nur tileHPx, laesst tileWPx unangetastet', () => {
    useTilesStore.getState().setTileSize(800, 512);
    render(<TilesCropToolbar viewport={VIEWPORT} />);
    const input = screen.getByRole('spinbutton', {
      name: /Kachel-Höhe in Pixeln/i,
    });
    fireEvent.change(input, { target: { value: '200' } });
    fireEvent.blur(input);
    const s = useTilesStore.getState();
    expect(s.crop.tileWPx).toBe(800);
    expect(s.crop.tileHPx).toBe(200);
  });
});

describe('TilesCropToolbar — Weiter-Button', () => {
  it('„Weiter zu Kacheln" ist disabled ohne Sample', () => {
    render(<TilesCropToolbar viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /Weiter zu Kacheln/i }),
    ).toBeDisabled();
  });

  it('„Weiter zu Kacheln" setzt step=grid', () => {
    useTilesStore.getState().setSample(SAMPLE);
    render(<TilesCropToolbar viewport={VIEWPORT} />);
    const btn = screen.getByRole('button', { name: /Weiter zu Kacheln/i });
    expect(btn).not.toBeDisabled();
    fireEvent.click(btn);
    expect(useTilesStore.getState().step).toBe('grid');
  });
});
