// Render-Tests für die Zoom-Gruppe in ``ComposerToolbar``.
//
// Vier Fälle:
//   - Ohne Sample: alle Zoom-Controls disabled, Readout zeigt „—".
//   - + Button: schreibt einen leicht größeren Zoom in den Store.
//   - − Button: schreibt einen leicht kleineren Zoom in den Store
//     (bis zum Min-Zoom — darunter darf nicht geclampt werden).
//   - Fit Button: setzt Zoom auf ``computeFitZoom`` (das Soll des
//     Initial-Layouts in :file:`CropCanvas.tsx`).
//
// Compose-Click und Sample-Picker werden in ``ComposerPanel.test.tsx``
// geprüfte; hier nur die Zoom-Logik.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { computeFitZoom, computeMinZoom } from '../../../lib/crop_geometry';
import { useComposerStore } from '../../../state/composerStore';
import { ComposerToolbar } from '../ComposerToolbar';
import { CROP_WHEEL_ZOOM_STEP } from '../composer_zoom';

const VIEWPORT = { w: 800, h: 600 };

const SAMPLE = {
  file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
  width: 1024,
  height: 768,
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
  useComposerStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useComposerStore.getState().reset();
});

describe('ComposerToolbar Zoom-Gruppe', () => {
  it('Zoom-Controls sind disabled, solange kein Sample geladen ist', () => {
    render(<ComposerToolbar viewport={VIEWPORT} />);
    expect(screen.getByLabelText(/Zoom erhöhen/i)).toBeDisabled();
    expect(screen.getByLabelText(/Zoom verringern/i)).toBeDisabled();
    expect(screen.getByLabelText(/Zoom-Slider/i)).toBeDisabled();
    expect(screen.getByRole('button', { name: 'Fit' })).toBeDisabled();
    // Readout zeigt „—" ohne Sample.
    expect(screen.getByRole('group', { name: /Zoom-Steuerung/i }))
      .toHaveTextContent(/—/);
  });

  it('+ Button erhoeht den Zoom um ein Wheel-Step-Aequivalent', () => {
    useComposerStore.getState().setSample(SAMPLE);
    useComposerStore.getState().setCropZoomAndPan(1.0, 0, 0);

    render(<ComposerToolbar viewport={VIEWPORT} />);
    fireEvent.click(screen.getByLabelText(/Zoom erhöhen/i));
    // Klick = deltaY=-100 → Faktor = step. Pan wird re-clamped.
    expect(useComposerStore.getState().crop.zoom).toBeCloseTo(
      CROP_WHEEL_ZOOM_STEP,
      6,
    );
  });

  it('− Button verringert den Zoom, klampt aber nicht unter Min-Zoom', () => {
    useComposerStore.getState().setSample(SAMPLE);
    const minZoom = computeMinZoom(SAMPLE, VIEWPORT);
    // Start knapp über Min — ein Klick würde drüber rauschen.
    useComposerStore.getState().setCropZoomAndPan(minZoom * 1.005, 0, 0);

    render(<ComposerToolbar viewport={VIEWPORT} />);
    fireEvent.click(screen.getByLabelText(/Zoom verringern/i));
    expect(useComposerStore.getState().crop.zoom).toBeCloseTo(minZoom, 6);
  });

  it('Fit-Button setzt den Zoom auf computeFitZoom(sample, viewport)', () => {
    useComposerStore.getState().setSample(SAMPLE);
    useComposerStore.getState().setCropZoomAndPan(3.0, 0, 0);
    const fit = computeFitZoom(SAMPLE, VIEWPORT);

    render(<ComposerToolbar viewport={VIEWPORT} />);
    fireEvent.click(screen.getByRole('button', { name: 'Fit' }));
    expect(useComposerStore.getState().crop.zoom).toBeCloseTo(fit, 6);
  });

  it('Slider-Aenderung schreibt einen Zoom in [minZoom, maxZoom]', () => {
    useComposerStore.getState().setSample(SAMPLE);
    useComposerStore.getState().setCropZoomAndPan(1.0, 0, 0);
    const minZoom = computeMinZoom(SAMPLE, VIEWPORT);

    render(<ComposerToolbar viewport={VIEWPORT} />);
    const slider = screen.getByLabelText(/Zoom-Slider/i) as HTMLInputElement;
    fireEvent.change(slider, { target: { value: '0' } });
    expect(useComposerStore.getState().crop.zoom).toBeCloseTo(minZoom, 6);
  });
});

describe('ComposerToolbar Naht-Breite', () => {
  it('X- und Y-Slider regeln ihre Achse unabhaengig', () => {
    render(<ComposerToolbar viewport={VIEWPORT} />);
    const xSlider = screen.getByLabelText(/Naht-Breite X-Achse in Pixeln/i);
    const ySlider = screen.getByLabelText(/Naht-Breite Y-Achse in Pixeln/i);
    fireEvent.change(xSlider, { target: { value: '55' } });
    fireEvent.change(ySlider, { target: { value: '90' } });
    const seam = useComposerStore.getState().seam;
    expect(seam.pxX).toBe(55);
    expect(seam.pxY).toBe(90);
  });
});
