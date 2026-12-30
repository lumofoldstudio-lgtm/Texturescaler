// TilesQPanel-Smoke für den 3-Schritt-Wizard.
//
// Fälle:
//   - Schritt 1 (Default, leer): Stepper, CropToolbar (Sample-Picker +
//     Tile-Inputs), CropCanvas-Placeholder, „Weiter zu Kacheln" disabled.
//   - Mit Sample: Filename sichtbar, „Weiter zu Kacheln" enabled.
//   - step=grid: GridToolbar (Komponieren + Naht/Patch/Seed) + GridEditorQ
//     + CropThumbnailQ sichtbar.
//   - step=preview: CompositionPreviewQ rendert Pixel-Badge + Download-Link.
//
// jsdom-Stubs: ``ResizeObserver``, ``URL.createObjectURL``.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { useUiStore } from '../../../state/uiStore';
import { TilesQPanel } from '../TilesQPanel';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

const SAMPLE = {
  file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
  width: 2000,
  height: 1500,
  objectUrl: 'blob:test',
};

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  if (typeof URL.createObjectURL !== 'function') {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: () => 'blob:stub',
      revokeObjectURL: () => undefined,
    });
  }
  useTilesQStore.getState().reset();
  useUiStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useTilesQStore.getState().reset();
  useUiStore.getState().reset();
});

describe('TilesQPanel — Wizard-Schritte', () => {
  it('Schritt 1 (Default) zeigt Stepper, CropToolbar und CropCanvas-Placeholder', () => {
    render(<TilesQPanel />);
    expect(
      screen.getByRole('navigation', { name: /Kacheln-Q-Wizard/i }),
    ).toBeInTheDocument();
    const toolbar = screen.getByRole('toolbar', {
      name: /Nahtlos-Q-Toolbar \(Zuschnitt\)/i,
    });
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
    useTilesQStore.getState().setSample(SAMPLE);
    render(<TilesQPanel />);
    expect(screen.getByText(/marmor\.png/)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Weiter zu Kacheln/i }),
    ).not.toBeDisabled();
  });

  it('Schritt 2 (step=grid) zeigt GridToolbar, GridEditorQ und CropThumbnailQ', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    useTilesQStore.getState().setStep('grid');
    render(<TilesQPanel />);
    expect(
      screen.getByRole('toolbar', { name: /Nahtlos-Q-Toolbar \(Grid\)/i }),
    ).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /^KACHEL VERBINDEN$/i }),
    ).toBeInTheDocument();
    expect(screen.getByLabelText(/Quilting-Patch-Kantenlänge/i)).toBeInTheDocument();
    expect(screen.getByLabelText(/Grid-Editor \(Nahtlos-Q\)/i)).toBeInTheDocument();
    expect(
      screen.getByRole('button', { name: /Zurück zum Zuschnitt-Schritt/i }),
    ).toBeInTheDocument();
  });

  it('Schritt 3 (step=preview) rendert die CompositionPreviewQ gross', async () => {
    useTilesQStore.getState().setComposeDone({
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
      patchPx: 128,
      tolerance: 0.1,
      sourceFilename: 'foo.png',
      seed: 7,
      createdAt: '2026-06-09T12:00:00Z',
      previewObjectUrl: 'blob:composition',
    });
    expect(useTilesQStore.getState().step).toBe('preview');
    render(<TilesQPanel />);
    expect(screen.getByText(/1024×1024 px/)).toBeInTheDocument();
    expect(screen.getByText(/Patch: 128 px/)).toBeInTheDocument();
    await waitFor(() =>
      screen.getByRole('link', { name: /Komposit-PNG herunterladen/i }),
    );
  });
});
