// CropThumbnailQ-Render-Tests.
//
// Empty-State (kein Sample) + populated-State (Sample → Meta-Zeile,
// Klick springt zurück auf step='crop').

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { CropThumbnailQ } from '../CropThumbnailQ';

const VIEWPORT = { w: 800, h: 600 };

const SAMPLE = {
  file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
  width: 2000,
  height: 1500,
  objectUrl: 'blob:test',
};

beforeEach(() => {
  useTilesQStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useTilesQStore.getState().reset();
});

describe('CropThumbnailQ', () => {
  it('ohne Sample: Empty-State, kein Thumbnail-Button', () => {
    render(<CropThumbnailQ viewport={VIEWPORT} />);
    expect(screen.getByText(/Kein Sample geladen/i)).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /Zurück zum Zuschnitt-Schritt/i }),
    ).not.toBeInTheDocument();
  });

  it('mit Sample: Meta-Zeile + Klick schaltet step zurueck auf crop', () => {
    useTilesQStore.getState().setSample(SAMPLE);
    useTilesQStore.getState().setStep('grid');
    render(<CropThumbnailQ viewport={VIEWPORT} />);
    expect(screen.getByText(/512×512 px/i)).toBeInTheDocument();
    fireEvent.click(
      screen.getByRole('button', { name: /Zurück zum Zuschnitt-Schritt/i }),
    );
    expect(useTilesQStore.getState().step).toBe('crop');
  });
});
