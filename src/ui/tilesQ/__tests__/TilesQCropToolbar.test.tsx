// TilesQCropToolbar-Render-Tests (Schritt 1 des Q-Wizards).
//
// Crop-Hälfte der früheren kombinierten TilesQToolbar: Tile-Inputs mit
// Draft/Blur-Commit + „Weiter zu Kacheln"-Button (springt auf step='grid').

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { TilesQCropToolbar } from '../TilesQCropToolbar';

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

describe('TilesQCropToolbar — Tile-Inputs', () => {
  it('Tile-W-Input clamped auf [16, 4096] beim Commit (Blur)', () => {
    render(<TilesQCropToolbar viewport={VIEWPORT} />);
    const input = screen.getByRole('spinbutton', {
      name: /Kachel-Breite in Pixeln/i,
    });
    fireEvent.change(input, { target: { value: '10000' } });
    fireEvent.blur(input);
    expect(useTilesQStore.getState().crop.tileWPx).toBe(4096);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '5' } });
    fireEvent.blur(input);
    expect(useTilesQStore.getState().crop.tileWPx).toBe(16);
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '256' } });
    fireEvent.blur(input);
    expect(useTilesQStore.getState().crop.tileWPx).toBe(256);
  });

  it('Zwischen-Tipps clampen NICHT, Store bleibt unangetastet bis Blur', () => {
    render(<TilesQCropToolbar viewport={VIEWPORT} />);
    const input = screen.getByRole('spinbutton', {
      name: /Kachel-Breite in Pixeln/i,
    });
    // Default ist 512 — User tippt "5" auf dem Weg zu "512", darf
    // unterwegs NICHT auf 16 springen.
    fireEvent.focus(input);
    fireEvent.change(input, { target: { value: '5' } });
    expect(useTilesQStore.getState().crop.tileWPx).toBe(512);
    fireEvent.change(input, { target: { value: '51' } });
    expect(useTilesQStore.getState().crop.tileWPx).toBe(512);
    fireEvent.change(input, { target: { value: '512' } });
    fireEvent.blur(input);
    expect(useTilesQStore.getState().crop.tileWPx).toBe(512);
  });
});

describe('TilesQCropToolbar — Weiter-zu-Kacheln', () => {
  it('Button disabled ohne Sample', () => {
    render(<TilesQCropToolbar viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /Weiter zu Kacheln/i }),
    ).toBeDisabled();
  });

  it('mit Sample: Klick schaltet step auf grid', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    render(<TilesQCropToolbar viewport={VIEWPORT} />);
    const next = screen.getByRole('button', { name: /Weiter zu Kacheln/i });
    expect(next).toBeEnabled();
    fireEvent.click(next);
    expect(useTilesQStore.getState().step).toBe('grid');
  });
});
