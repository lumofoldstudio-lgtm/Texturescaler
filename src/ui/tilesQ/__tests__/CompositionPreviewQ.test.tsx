// CompositionPreviewQ-Reroll-Tests.
//
// Verifiziert, dass der Vorschau-Reroll denselben geteilten Worker (useTilesQCompose) mit frischem
// Seed ruft (kein duplizierter Multipart-/Blob-Pfad) und dass der Disabled-State an composeBlocked
// hängt.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { useTilesQCompose } from '../../../state/useTilesQCompose';
import { CompositionPreviewQ } from '../CompositionPreviewQ';

// Der geteilte Compose-Hook wird gemockt: so testen wir, dass der Reroll
// **über genau diesen Hook** läuft (kein eigener Multipart-Pfad in der
// Vorschau) und ihn mit einem frischen Seed antriggert.
vi.mock('../../../state/useTilesQCompose', () => ({
  useTilesQCompose: vi.fn(),
}));

const VIEWPORT = { w: 800, h: 600 };

const mockedUseTilesQCompose = vi.mocked(useTilesQCompose);

function setComposition() {
  useTilesQStore.getState().setComposeDone({
    masterId: 'deadbeef00000000000000000000beef',
    url: '/api/v1/master/deadbeef00000000000000000000beef',
    metaUrl: '/api/v1/master/deadbeef00000000000000000000beef/meta',
    tileWPx: 512,
    tileHPx: 512,
    compositeWPx: 1024,
    compositeHPx: 1024,
    cropRect: { x: 0, y: 0, w: 800, h: 800 },
    grid: [{ row: 0, col: 0, rot90: 0, flip_x: false, flip_y: false }],
    seamWidthPx: 24,
    patchPx: 128,
    tolerance: 0.1,
    sourceFilename: 'foo.png',
    seed: 7,
    createdAt: '2026-06-09T12:00:00Z',
    previewObjectUrl: 'blob:composition',
  });
}

function stubHook(overrides: Partial<ReturnType<typeof useTilesQCompose>> = {}) {
  const runCompose = vi.fn<(overrideSeed: number | null) => Promise<void>>(
    () => Promise.resolve(),
  );
  mockedUseTilesQCompose.mockReturnValue({
    runCompose,
    composeBlocked: false,
    isRunning: false,
    dynamicMaxPatch: 256,
    limitExceeded: false,
    compositeW: 1024,
    compositeH: 1024,
    ...overrides,
  });
  return runCompose;
}

beforeEach(() => {
  mockedUseTilesQCompose.mockReset();
  useTilesQStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useTilesQStore.getState().reset();
});

describe('CompositionPreviewQ — Reroll', () => {
  it('Reroll ruft den geteilten Worker mit frischem Seed', () => {
    const runCompose = stubHook();
    setComposition();
    render(<CompositionPreviewQ viewport={VIEWPORT} />);

    // Hook bekommt den Viewport — der Reroll läuft also über genau
    // diesen geteilten Pfad (kein eigener Multipart-Code in der Vorschau).
    expect(mockedUseTilesQCompose).toHaveBeenCalledWith(VIEWPORT);

    fireEvent.click(screen.getByRole('button', { name: /Reroll/i }));
    expect(runCompose).toHaveBeenCalledTimes(1);
    const seedArg = runCompose.mock.calls[0]?.[0];
    expect(typeof seedArg).toBe('number');
    expect(Number.isInteger(seedArg)).toBe(true);
  });

  it('Reroll-Button disabled, wenn composeBlocked', () => {
    stubHook({ composeBlocked: true });
    setComposition();
    render(<CompositionPreviewQ viewport={VIEWPORT} />);
    expect(screen.getByRole('button', { name: /Reroll/i })).toBeDisabled();
  });

  it('ohne Komposit: Empty-State, kein Reroll-Button', () => {
    stubHook();
    render(<CompositionPreviewQ viewport={VIEWPORT} />);
    expect(screen.getByText(/Noch kein Komposit erstellt/i)).toBeInTheDocument();
    expect(
      screen.queryByRole('button', { name: /Reroll/i }),
    ).not.toBeInTheDocument();
  });
});

describe('CompositionPreviewQ — Zoom/Fit', () => {
  it('zeigt Zoom-Controls + Default Fit (ganzes Bild, keine feste Breite)', () => {
    stubHook();
    setComposition();
    render(<CompositionPreviewQ viewport={VIEWPORT} />);
    expect(screen.getByRole('button', { name: /^Fit$/i })).toBeInTheDocument();
    const img = screen.getByRole('img', { name: /Komposit/i });
    // Fit-Modus: kein Inline-``width`` — CSS-``contain`` passt H+B ein.
    expect(img.getAttribute('style') ?? '').not.toMatch(/width/);
  });

  it('Zoom erhoehen setzt feste Breite, Fit entfernt sie wieder', () => {
    stubHook();
    setComposition();
    render(<CompositionPreviewQ viewport={VIEWPORT} />);
    const img = screen.getByRole('img', { name: /Komposit/i });

    fireEvent.click(screen.getByRole('button', { name: /Zoom erhöhen/i }));
    expect(img).toHaveStyle({ width: '150%' });
    expect(screen.getByText(/150 %/)).toBeInTheDocument();

    fireEvent.click(screen.getByRole('button', { name: /^Fit$/i }));
    expect(img.getAttribute('style') ?? '').not.toMatch(/width/);
  });

  it('Zoom verringern ist an der Untergrenze gesperrt', () => {
    stubHook();
    setComposition();
    render(<CompositionPreviewQ viewport={VIEWPORT} />);
    const out = screen.getByRole('button', { name: /Zoom verringern/i });
    // Mehrfach herauszoomen bis zur Untergrenze (10 %).
    for (let i = 0; i < 10; i += 1) fireEvent.click(out);
    expect(out).toBeDisabled();
  });
});
