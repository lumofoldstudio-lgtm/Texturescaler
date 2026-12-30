// TilesPanel-Smoke für den 3-Schritt-Wizard.
//
// Fälle:
//   - Default (step=crop, leer): Stepper sichtbar, CropToolbar mit Sample-
//     Picker + Tile-Inputs, CropCanvas-Placeholder, „Weiter zu Kacheln"
//     disabled.
//   - Mit Sample: Filename sichtbar, „Weiter zu Kacheln" enabled.
//   - step=grid: GridToolbar (Komponieren-Button + Naht-Slider) + GridEditor
//     + CropThumbnail sichtbar.
//   - step=preview: CompositionPreview rendert Pixel-Badge + Download-Link.
//
// jsdom-Stubs: ``ResizeObserver``, ``URL.createObjectURL``.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';

import { useTilesStore } from '../../../state/tilesStore';
import { useUiStore } from '../../../state/uiStore';
import { TilesPanel } from '../TilesPanel';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  if (typeof URL.createObjectURL !== 'function') {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: () => 'blob:stub',
      revokeObjectURL: () => undefined,
    });
  }
  useTilesStore.getState().reset();
  useUiStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useTilesStore.getState().reset();
  useUiStore.getState().reset();
});

describe('TilesPanel — Wizard-Schritte', () => {
  it('Schritt 1 (Default) zeigt Stepper, CropToolbar und CropCanvas-Placeholder', () => {
    render(<TilesPanel />);
    expect(screen.getByRole('navigation', { name: /Kacheln-Wizard/i })).toBeInTheDocument();
    const toolbar = screen.getByRole('toolbar', { name: /Kacheln-Toolbar \(Zuschnitt\)/i });
    expect(toolbar).toHaveTextContent(/Sample-Foto/i);
    expect(
      screen.getByRole('spinbutton', { name: /Kachel-Breite in Pixeln/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('spinbutton', { name: /Kachel-Höhe in Pixeln/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Weiter zu Kacheln/i }),
    ).toBeDisabled();
    expect(screen.getByText(/Textur hierher ziehen/i)).toBeInTheDocument();
  });

  it('Sample-Filename + aktivierter Weiter-Button, sobald sample gesetzt', () => {
    useTilesStore.getState().setSample({
      file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
      width: 2000,
      height: 1500,
      objectUrl: 'blob:test',
    });
    render(<TilesPanel />);
    expect(screen.getByText(/marmor\.png/)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Weiter zu Kacheln/i }),
    ).not.toBeDisabled();
  });

  it('Schritt 2 (step=grid) zeigt GridToolbar, GridEditor und CropThumbnail', () => {
    useTilesStore.getState().setSample({
      file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
      width: 2000,
      height: 1500,
      objectUrl: 'blob:test',
    });
    useTilesStore.getState().setStep('grid');
    render(<TilesPanel />);
    expect(
      screen.getByRole('toolbar', { name: /Kacheln-Toolbar \(Grid\)/i }),
    ).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /VERBINDEN/i })).toBeInTheDocument();
    expect(screen.getByLabelText(/Grid-Editor/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Zurück zum Zuschnitt-Schritt/i }),
    ).toBeInTheDocument();
  });

  it('Schritt 3 (step=preview) rendert die CompositionPreview gross', async () => {
    useTilesStore.getState().setComposeDone({
      masterId: 'deadbeef00000000000000000000beef',
      url: '/api/v1/master/deadbeef00000000000000000000beef',
      metaUrl: '/api/v1/master/deadbeef00000000000000000000beef/meta',
      tileWPx: 512,
      tileHPx: 512,
      compositeWPx: 1024,
      compositeHPx: 1024,
      cropRect: { x: 0, y: 0, w: 800, h: 800 },
      grid: [
        { row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false },
        { row: 0, col: 1, rot90: 0, flip_x: true, flip_y: false },
        { row: 1, col: 0, rot90: 0, flip_x: false, flip_y: true },
        { row: 1, col: 1, rot90: 0, flip_x: true, flip_y: true },
      ],
      seamWidthPx: 24,
      softEdge: false,
      sourceFilename: 'foo.png',
      seed: 0,
      createdAt: '2026-05-18T12:00:00Z',
      previewObjectUrl: 'blob:composition',
    });
    expect(useTilesStore.getState().step).toBe('preview');
    render(<TilesPanel />);
    expect(screen.getByText(/1024×1024 px/)).toBeInTheDocument();
    await waitFor(() =>
      screen.getByRole('link', { name: /Komposit-PNG herunterladen/i }),
    );
  });
});
