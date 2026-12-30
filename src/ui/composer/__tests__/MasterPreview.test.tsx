// MasterPreview-Render + Download-Link + „Nahtlos prüfen"-Toggle.
//
// Geprüft:
//   - Empty-State: Kein Master-Bild, kein Download-Link, Toggle disabled.
//   - Master vorhanden: Bild + Download-Link rendern; ``href`` enthält
//     den absoluten Backend-Pfad (jsdom fällt mangels
//     ``__TAURI_INTERNALS__`` auf ``http://127.0.0.1:8000`` zurück),
//     ``download``-Attribut hat den ``master-<8-hex>.png``-Filename.
//   - Toggle aus → Einzel-``<img>``; Toggle an → 2×2-Tiling-Div (``background-repeat: repeat``,
//     role=img). Spiegelt das „Nahtlos prüfen"-Muster der Bibliothek-DetailPane.
//
// Der Adopt-Button („In Generieren übernehmen") ist raus — Composer und Generieren sind
// entkoppelt.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  cleanup,
  fireEvent,
  render,
  screen,
  waitFor,
} from '@testing-library/react';

import {
  useComposerStore,
  type MasterEntry,
} from '../../../state/composerStore';
import { MasterPreview } from '../MasterPreview';

const MASTER: MasterEntry = {
  masterId: 'deadbeef1234',
  url: '/api/v1/master/deadbeef1234',
  metaUrl: '/api/v1/master/deadbeef1234/meta',
  masterCm: 30,
  masterSizePx: 512,
  cropRect: { x: 0, y: 0, size: 512 },
  sourceFilename: 'marmor.png',
  seed: 0,
  seamWidthPct: 0.08,
  seamWidthPxX: 41,
  seamWidthPxY: 41,
  createdAt: '2026-05-18T12:00:00Z',
  previewObjectUrl: 'blob:master',
};

beforeEach(() => {
  useComposerStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useComposerStore.getState().reset();
});

describe('MasterPreview', () => {
  it('Empty-State: Hinweis sichtbar, kein Download-Link, Toggle disabled', () => {
    render(<MasterPreview />);
    expect(
      screen.getByText(/Noch keine Master generiert/i),
    ).toBeInTheDocument();
    expect(screen.queryByRole('link', { name: /Master-Kachel herunterladen/i })).toBeNull();
    expect(
      screen.getByRole('button', { name: /Nahtlos prüfen/i }),
    ).toBeDisabled();
  });

  it('Master vorhanden: Download-Link rendert mit absolutem href', async () => {
    useComposerStore.getState().setComposeDone(MASTER);
    render(<MasterPreview />);

    // Download-Link erscheint nach ``resolveServerUrl``-Resolve (async).
    const link = (await waitFor(() =>
      screen.getByRole('link', { name: /Master-Kachel herunterladen/i }),
    )) as HTMLAnchorElement;
    expect(link.getAttribute('href')).toBe(
      'http://127.0.0.1:8000/api/v1/master/deadbeef1234',
    );
    expect(link.getAttribute('download')).toBe('master-deadbeef.png');
  });

  it('Adopt-Button gibt es nicht', async () => {
    useComposerStore.getState().setComposeDone(MASTER);
    render(<MasterPreview />);
    // Auf den async ``resolveServerUrl``-Resolve warten, damit der
    // useEffect-Setstate vor Test-Ende abgeschlossen ist.
    await waitFor(() =>
      screen.getByRole('link', { name: /Master-Kachel herunterladen/i }),
    );
    expect(
      screen.queryByRole('button', { name: /In Generieren übernehmen/i }),
    ).toBeNull();
  });

  it('Toggle aus → Einzel-<img>, Toggle an → 2×2-Tiling-Div', async () => {
    useComposerStore.getState().setComposeDone(MASTER);
    render(<MasterPreview />);

    // Auf den async ``resolveServerUrl``-Resolve warten, damit der
    // useEffect-Setstate nicht außerhalb von act() in den Klick fällt.
    await waitFor(() =>
      screen.getByRole('link', { name: /Master-Kachel herunterladen/i }),
    );

    const toggle = screen.getByRole('button', { name: /Nahtlos prüfen/i });
    expect(toggle).not.toBeDisabled();
    expect(toggle).toHaveAttribute('aria-pressed', 'false');

    // Toggle aus: Einzelbild sichtbar, kein Tiling-Div.
    const img = screen.getByRole('img', { name: /Master 30 cm$/i });
    expect(img.tagName).toBe('IMG');
    expect((img as HTMLImageElement).src).toContain('blob:master');

    // Toggle an: aus dem <img> wird der background-repeat-Div (role=img).
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    const tiled = screen.getByRole('img', { name: /2×2 Kachelung/i });
    expect(tiled.tagName).toBe('DIV');
    expect(tiled).toHaveStyle({ backgroundRepeat: 'repeat' });
    expect(screen.queryByRole('img', { name: /Master 30 cm$/i })).toBeNull();

    // Zurück auf Einzelbild.
    fireEvent.click(toggle);
    expect(toggle).toHaveAttribute('aria-pressed', 'false');
    expect(screen.getByRole('img', { name: /Master 30 cm$/i }).tagName).toBe(
      'IMG',
    );
  });
});
