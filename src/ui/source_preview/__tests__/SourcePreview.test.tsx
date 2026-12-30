// Regressions-Test für die Quell-Textur-Vorschau im Generieren-(Q)-Modus.
//
// Hintergrund: Die ``SourcePreview`` ist ein ``inline-grid``, das sich aufs Bild zusammenziehen
// soll. Der ``generateCanvas``-Parent ist ein ``flex-direction: column`` mit ``align-items:
// stretch`` (default), der das Grid quer auf volle Breite streckte → ``.frame``/``.outline``
// blähten auf, das Bild blieb winzig oben links und die a/b-Kanten-Labels drifteten weg.
//
// Wichtig: jsdom rechnet kein Layout aus ``.module.css`` (``css: false``
// + Identity-Proxy für CSS-Module — auch ``?raw`` wird abgefangen),
// darum lässt sich der reine Layout-Fix (``align-self: flex-start``)
// hier NICHT per computed-style oder Stylesheet-Scrape prüfen. Der
// echte Beweis ist der Tauri-Smoke + Sicht. Dieser Test sichert das
// DOM-Kontrakt: das Bild und die a/b-Achsen-Marker rendern überhaupt,
// damit eine künftige Änderung an der Struktur nicht still durchrutscht.

import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { cleanup, render, screen } from '@testing-library/react';

import { useInputStore } from '../../../state/inputStore';
import { SourcePreview } from '../SourcePreview';

beforeEach(() => {
  // Nur die Methode stubben, falls jsdom sie nicht mitbringt — den
  // ``URL``-Konstruktor selbst nicht ersetzen (sonst bricht ``new URL``).
  if (typeof URL.createObjectURL !== 'function') {
    URL.createObjectURL = () => 'blob:stub';
    URL.revokeObjectURL = () => undefined;
  }
  useInputStore.getState().reset();
});

afterEach(() => {
  cleanup();
  useInputStore.getState().reset();
});

function loadSource() {
  const file = new File([new Uint8Array([1, 2, 3])], 'marmor.png', {
    type: 'image/png',
  });
  useInputStore.getState().setSourceFile(file);
}

describe('SourcePreview', () => {
  it('rendert null, solange keine Quell-Datei geladen ist', () => {
    const { container } = render(<SourcePreview />);
    expect(container).toBeEmptyDOMElement();
  });

  it('rendert Bild plus a/b-Achsen-Labels, sobald eine Datei geladen ist', () => {
    loadSource();
    render(<SourcePreview />);

    const img = screen.getByRole('img', { name: /Quell-Textur/i });
    expect(img.tagName).toBe('IMG');
    expect((img as HTMLImageElement).src).toContain('blob:');

    // a (oben) / b (links) — die Achsen-Marker, die zum SourceCmField
    // gehören. aria-hidden, daher per Textinhalt geholt.
    expect(screen.getByText('a')).toBeInTheDocument();
    expect(screen.getByText('b')).toBeInTheDocument();
  });
});
