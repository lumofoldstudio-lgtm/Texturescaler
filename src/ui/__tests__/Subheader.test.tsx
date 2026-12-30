// Subheader-Tests — verifizieren, dass jedes ``mode``-Setting im
// ``uiStore`` das passende Label + Beschreibung rendert. Statt
// ``vi.mock`` füttern wir den echten Store per ``setMode`` — der
// Selector-Subscriber sorgt für den Re-Render.
//
// Vier Fälle, einer pro ``AppMode``-Variante. Pikto wird über das
// vorhandene ``<svg>`` im aria-hidden-Wrapper erkannt; die
// Snapshot-Verifikation der einzelnen Piktos liegt in
// ``pictograms/__tests__/Pictograms.test.tsx``.

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import { useUiStore, type AppMode } from '../../state/uiStore';
import { Subheader } from '../Subheader';

beforeEach(() => {
  useUiStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useUiStore.getState().reset();
});

interface ModeCase {
  mode: AppMode;
  label: string;
  descFragment: RegExp;
}

const CASES: ModeCase[] = [
  { mode: 'compose',  label: 'Nahtlos (KI)',  descFragment: /Crop \+ LaMa-Filler/ },
  { mode: 'tiles',    label: 'Kacheln (KI)',  descFragment: /LaMa-Naht-Inpainting/ },
  { mode: 'generate', label: 'Generieren (Q)', descFragment: /Image-Quilting/ },
  { mode: 'tilesQ',   label: 'Kacheln (Q)',   descFragment: /Quilting-Nahtschluss/ },
];

describe('Subheader — Modus-Mapping', () => {
  it.each(CASES)('mode=$mode rendert Label + Beschreibung', ({ mode, label, descFragment }) => {
    useUiStore.getState().setMode(mode);
    render(<Subheader />);
    expect(screen.getByText(label)).toBeInTheDocument();
    expect(screen.getByText(descFragment)).toBeInTheDocument();
  });

  it('rendert role=status mit aria-live=polite (Screenreader-Anker)', () => {
    render(<Subheader />);
    const status = screen.getByRole('status');
    expect(status).toHaveAttribute('aria-live', 'polite');
  });

  it('rendert ein SVG-Pikto in einem aria-hidden Wrapper', () => {
    useUiStore.getState().setMode('compose');
    render(<Subheader />);
    // Der aria-hidden-Wrapper enthält das ModePikto-SVG.
    const status = screen.getByRole('status');
    const hiddenWrapper = status.querySelector('[aria-hidden="true"]');
    expect(hiddenWrapper).not.toBeNull();
    expect(hiddenWrapper?.querySelector('svg')).not.toBeNull();
  });

  it('rendert im Bibliothek-Modus das animierte library-Pikto (SVG)', () => {
    useUiStore.getState().setMode('library');
    render(<Subheader />);
    const status = screen.getByRole('status');
    const hiddenWrapper = status.querySelector('[aria-hidden="true"]');
    expect(hiddenWrapper).not.toBeNull();
    expect(hiddenWrapper?.querySelector('svg')).not.toBeNull();
    expect(hiddenWrapper?.textContent).not.toContain('▦');
  });
});
