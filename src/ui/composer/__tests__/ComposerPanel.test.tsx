// ComposerPanel-Smoke (Nahtlos-(KI)-Wizard).
//
// 2-Schritt-Wizard (Zuschnitt → Vorschau, ``setComposeDone`` schaltet
// auto auf Vorschau):
// - leer       : Stepper sichtbar, Sample-Picker + Komponieren-Button,
//                CropCanvas-Placeholder; MasterPreview-Empty NICHT
//                sichtbar (lebt in Schritt 2).
// - mit Sample : Sample-Filename sichtbar, Komponieren-Button möglich
//                (Schritt 1).
// - mit Master : ``setComposeDone`` schaltet auf Schritt 2; MasterPreview
//                zeigt Badge + Download-Link.
//
// jsdom stubs: ``ResizeObserver`` (Viewport-Effect), ``URL.createObjectURL``
// (für setSample-Calls). Echte ``fetch``/``POST /compose``-Roundtrips
// laufen hier NICHT.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';

import { useComposerStore } from '../../../state/composerStore';
import { useJobStore } from '../../../state/jobStore';
import { useUiStore } from '../../../state/uiStore';
import { ComposerPanel } from '../ComposerPanel';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  // URL.createObjectURL/revokeObjectURL: jsdom hat sie, aber Defensive.
  if (typeof URL.createObjectURL !== 'function') {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: () => 'blob:stub',
      revokeObjectURL: () => undefined,
    });
  }
  useComposerStore.getState().reset();
  useJobStore.getState().reset();
  useUiStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useComposerStore.getState().reset();
  useJobStore.getState().reset();
  useUiStore.getState().reset();
});

describe('ComposerPanel — Wizard-Schritte', () => {
  it('Schritt 1 (Default) zeigt Stepper, Toolbar und CropCanvas-Placeholder', () => {
    render(<ComposerPanel />);
    // Wizard-Header
    expect(screen.getByRole('navigation', { name: /Nahtlos-Wizard/i })).toBeInTheDocument();
    // Sample-Picker — der File-Input lebt im Toolbar.
    const toolbar = screen.getByRole('toolbar', { name: /Composer-Toolbar/i });
    expect(toolbar).toHaveTextContent(/Sample-Foto/i);
    // master_cm-Input (Label + Spinbutton mit aria-label)
    expect(
      screen.getByRole('spinbutton', { name: /Material-Kantenlänge in cm/i }),
    ).toBeInTheDocument();
    // Komponieren-Button
    const composeBtn = screen.getByRole('button', { name: /NAHTLOS/i });
    expect(composeBtn).toBeDisabled();
    // CropCanvas-Leerzustand: einheitliche Start-Kachel.
    expect(screen.getByText(/Textur hierher ziehen/i)).toBeInTheDocument();
    // MasterPreview lebt in Schritt 2 — im Default-Step nicht sichtbar.
    expect(screen.queryByText(/Noch keine Master generiert/i)).toBeNull();
  });

  it('zeigt den Sample-Dateinamen, sobald sample gesetzt ist', () => {
    useComposerStore.getState().setSample({
      file: new File([new Uint8Array([0])], 'marmor.png', { type: 'image/png' }),
      width: 1024,
      height: 768,
      objectUrl: 'blob:test',
    });
    render(<ComposerPanel />);
    expect(screen.getByText(/marmor\.png/)).toBeInTheDocument();
    expect(screen.queryByText(/Textur hierher ziehen/i)).toBeNull();
  });

  it('Schritt 2 (nach setComposeDone) zeigt MasterPreview mit Badge + Download + Nahtlos-Toggle', async () => {
    useComposerStore.getState().setComposeDone({
      masterId: 'deadbeef',
      url: '/api/v1/master/deadbeef',
      metaUrl: '/api/v1/master/deadbeef/meta',
      masterCm: 45,
      masterSizePx: 1024,
      cropRect: { x: 100, y: 100, size: 1024 },
      sourceFilename: 'foo.png',
      seed: 0,
      seamWidthPct: 0.08,
      seamWidthPxX: 41,
      seamWidthPxY: 41,
      createdAt: '2026-05-18T12:00:00Z',
      previewObjectUrl: 'blob:master',
    });
    render(<ComposerPanel />);
    // ``setComposeDone`` hat auf ``step='preview'`` geschaltet —
    // MasterPreview-Badge ist sichtbar.
    expect(screen.getByText(/45 cm · 1024px/)).toBeInTheDocument();
    // Kein Adopt-Button (Entkopplung), dafür der Download-Link.
    expect(
      screen.queryByRole('button', { name: /In Generieren übernehmen/i }),
    ).toBeNull();
    await waitFor(() =>
      screen.getByRole('link', { name: /Master-Kachel herunterladen/i }),
    );
    // „Nahtlos prüfen"-Toggle ist im Vorschau-Schritt sichtbar.
    expect(
      screen.getByRole('button', { name: /Nahtlos prüfen/i }),
    ).toBeInTheDocument();
  });

  it('Komponieren-Button bleibt disabled, solange kein Sample geladen ist', () => {
    render(<ComposerPanel />);
    expect(screen.getByRole('button', { name: /NAHTLOS/i })).toBeDisabled();
  });
});
