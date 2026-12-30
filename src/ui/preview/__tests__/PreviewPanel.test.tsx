// Ergebnis-Vorschau: A/B-Kanten-Marker im Einzel-Modus.
//
// Geprüft:
//   - Einzel-Modus (default): A (oben) und B (links) als Kanten-Marker.
//   - Vergleich-Modus: keine canvasArea-Kanten-Marker (würde sonst die
//     Quelle-Pane falsch beschriften).
//   - Es gibt keinen Tiling-Tab mehr (Generieren-Ergebnis ist die fertige Zielfläche).
//
//   - Statuszeile zeigt Maße und Größe des Originals, nicht der Vorschau.
//
// jsdom-Stubs: ``ResizeObserver`` (PreviewCanvas-Effekte) + ``fetch``
// (Abfragen für die Statuszeile in PreviewPanel).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { usePreviewStore } from '../../../state/previewStore';
import { PreviewPanel } from '../PreviewPanel';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

const PROPS = {
  previewSrc: 'http://127.0.0.1:8000/preview.jpg',
  downloadSrc: 'http://127.0.0.1:8000/download.png',
  sourceObjectUrl: 'blob:source',
  jobId: 'deadbeef-1234',
};

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  // Abfragen still beantworten — ohne Nutzdaten, damit die Statuszeile
  // leer bleibt.
  vi.stubGlobal(
    'fetch',
    vi.fn(() =>
      Promise.resolve({
        ok: true,
        headers: { get: () => null },
      } as unknown as Response),
    ),
  );
  usePreviewStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  usePreviewStore.getState().reset();
});

describe('PreviewPanel A/B-Kanten-Marker', () => {
  it('Einzel-Modus: A (oben) und B (links) sind sichtbar', () => {
    render(<PreviewPanel {...PROPS} />);
    expect(usePreviewStore.getState().view_mode).toBe('single');
    expect(screen.getByText('A')).toBeInTheDocument();
    expect(screen.getByText('B')).toBeInTheDocument();
  });

  it('kein Tiling-Tab mehr vorhanden', () => {
    render(<PreviewPanel {...PROPS} />);
    expect(screen.queryByRole('tab', { name: /Tiling/i })).toBeNull();
  });

  it('Vergleich-Modus: keine canvasArea-Kanten-Marker', () => {
    render(<PreviewPanel {...PROPS} />);
    fireEvent.click(screen.getByRole('tab', { name: /Vergleich/i }));
    expect(usePreviewStore.getState().view_mode).toBe('side_by_side');
    expect(screen.queryByText('A')).toBeNull();
    expect(screen.queryByText('B')).toBeNull();
  });
});

describe('PreviewPanel Statuszeile', () => {
  it('zeigt Maße und Dateigröße des Originals', async () => {
    const header = new Uint8Array(24);
    header.set([0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a]);
    new DataView(header.buffer).setUint32(16, 2892);
    new DataView(header.buffer).setUint32(20, 643);
    const fetchMock = vi.fn((_url: string, init?: RequestInit) =>
      Promise.resolve(
        init?.method === 'HEAD'
          ? new Response(null, { headers: { 'Content-Length': '5242880' } })
          : new Response(header, { status: 206 }),
      ),
    );
    vi.stubGlobal('fetch', fetchMock);

    render(<PreviewPanel {...PROPS} />);

    expect(await screen.findByText('2892 × 643 px')).toBeInTheDocument();
    expect(await screen.findByText('5.0 MB')).toBeInTheDocument();
    expect(fetchMock.mock.calls.every(([url]) => url === PROPS.downloadSrc)).toBe(true);
  });
});
