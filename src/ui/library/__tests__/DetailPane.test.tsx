// DetailPane KI-Vorschau: schickt die Originaldatei (source_path) in voller Auflösung statt des
// 1024er-Thumbnail-Blobs.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';

import type { LibraryEntry } from '../../../lib/libraryTypes';
import { useLibraryStore } from '../../../state/libraryStore';
import { useUiStore } from '../../../state/uiStore';

// postPrep + postPrepSave + thumbnailUrl werden gemockt: wir wollen prüfen,
// WIE die KI-Vorschau / das Speichern das Backend ruft, nicht den echten
// Roundtrip.
vi.mock('../../../state/sendToHandlers', () => ({
  postPrep: vi.fn(async () => new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' })),
  postPrepSave: vi.fn(async () => ({ saved_path: '/lib/marmor_60x60.png', bytes: 4242 })),
}));
// Der Q-Füll-Render läuft jetzt über den Job-basierten ``runPrepFillJob`` (statt synchronem
// ``postPrep``). Gemockt: liefert direkt das Result-Blob, ohne echten WebSocket. Das Bake
// (``postPrep``) bleibt davon unberührt.
vi.mock('../../../state/prepFillJob', () => ({
  runPrepFillJob: vi.fn(
    async () => new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }),
  ),
}));
vi.mock('../thumbnail_url', () => ({
  thumbnailUrl: vi.fn(async () => 'blob:fake-thumb'),
}));
// Save-Dialog + Rückfrage gemockt (kein Tauri in jsdom). Default: Rückfrage bestätigt,
// Save-Dialog liefert einen Pfad.
vi.mock('../../../lib/save_dialog', () => ({
  confirmOverwrite: vi.fn(async () => true),
  pickSavePathViaTauri: vi.fn(async () => '/chosen/marmor_60x60_prep.png'),
}));
// „Speichern" liest die Library nach dem Überschreiben neu ein.
vi.mock('../open_library', () => ({
  openLibraryAt: vi.fn(async () => ({ folderPath: '/lib', entries: [] })),
}));
// Der separate Render-Button ist weg; der Render wird jetzt vom Füll-Button in der PrepZone via
// ``onRequestRender`` ausgelöst. Die echte PrepZone würde fremde Store-/Effekt-Pfade einziehen —
// darum ein schlanker Stub mit EINEM Test-Button, der ``onRequestRender`` genau wie die echten
// Füll-Buttons aufruft (Modus + Winkel explizit aus dem Store).
vi.mock('../PrepZone', async () => {
  const React = await import('react');
  const store = await import('../../../state/libraryStore');
  return {
    PrepZone: ({
      onRequestRender,
      onApplyFlatten,
    }: {
      onRequestRender?: (r: {
        fillMode: 'lama' | 'mirror' | 'quilting';
        rotateDeg: number;
      }) => void;
      onApplyFlatten?: () => void;
    }) =>
      React.createElement('div', null, [
        // Default-Trigger: Modus + Winkel aus dem Store (wie ein echter Füll-Button).
        React.createElement(
          'button',
          {
            key: 'default',
            type: 'button',
            'data-testid': 'stub-fill-render',
            onClick: () => {
              const ops = store.useLibraryStore.getState().prepOps['/lib/marmor_60x60.png'];
              const mode =
                ops?.fill_voids === 'quilting'
                  ? 'quilting'
                  : ops?.fill_voids === 'mirror'
                    ? 'mirror'
                    : 'lama';
              onRequestRender?.({ fillMode: mode, rotateDeg: ops?.rotate_deg ?? 0 });
            },
          },
          'stub: füllen + render',
        ),
        // Override-Trigger: erzwingt fill_voids='mirror' UNABHÄNGIG vom Store-
        // Stand — bildet die Stale-Closure-Falle ab (Klick direkt nach einem
        // Mode-Wechsel, bevor der DetailPane-State nachzieht).
        React.createElement(
          'button',
          {
            key: 'mirror',
            type: 'button',
            'data-testid': 'stub-fill-render-mirror',
            onClick: () => onRequestRender?.({ fillMode: 'mirror', rotateDeg: 6 }),
          },
          'stub: mirror erzwingen',
        ),
        // „Anwenden (einbacken)"-Trigger.
        React.createElement(
          'button',
          {
            key: 'flatten',
            type: 'button',
            'data-testid': 'stub-apply-flatten',
            onClick: () => onApplyFlatten?.(),
          },
          'stub: einbacken',
        ),
      ]),
  };
});

import { DetailPane } from '../DetailPane';
import { postPrep, postPrepSave } from '../../../state/sendToHandlers';
import { runPrepFillJob } from '../../../state/prepFillJob';
import { confirmOverwrite, pickSavePathViaTauri } from '../../../lib/save_dialog';

// Den Render wie ein Füll-Button auslösen: erst warten, bis ``previewUrl`` gesetzt ist (sonst ist
// ``handleLamaPreviewRender`` ein No-op), dann klicken.
async function triggerFillRender(): Promise<void> {
  await screen.findByAltText('marmor_60x60.png');
  fireEvent.click(screen.getByTestId('stub-fill-render'));
}

// jsdom kennt keinen ResizeObserver — die Live-Vorschau in DetailPane misst die Bühne damit. Ohne
// Stub crasht der Layout-Effect.
class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

const ENTRY: LibraryEntry = {
  absolute_path: '/lib/marmor_60x60.png',
  relative_path: 'marmor_60x60.png',
  filename: 'marmor_60x60.png',
  bytes: 1024,
  mtime: 1700000000,
  ctime: 1700000000,
  parsed_cm: { w: 60, h: 60 },
  status: 'ok',
};

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  vi.stubGlobal('URL', {
    ...URL,
    createObjectURL: vi.fn(() => 'blob:fake-rendered'),
    revokeObjectURL: vi.fn(),
  });
  // ``freshRenderedBlobForSave`` macht ``fetch(blob:…)`` auf die Object-URL der frischen Vorschau;
  // jsdom hat kein fetch → stubben.
  vi.stubGlobal(
    'fetch',
    vi.fn(async () => ({
      blob: async () => new Blob([new Uint8Array([9, 9, 9])], { type: 'image/png' }),
    })),
  );
  useLibraryStore.getState().reset();
  useUiStore.getState().reset();
  // Selektierter Eintrag im LaMa-Modus mit echter Rotation.
  useLibraryStore.getState().setOpenFolderResult('/lib', [ENTRY]);
  useLibraryStore.getState().selectEntry(ENTRY.absolute_path);
  useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
    rotate_deg: 6,
    fill_voids: 'lama',
  });
  useLibraryStore.getState().setPrepRotateDraft(6);
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.mocked(postPrep).mockReset();
  vi.mocked(postPrep).mockResolvedValue(
    new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }),
  );
  vi.mocked(runPrepFillJob).mockReset();
  vi.mocked(runPrepFillJob).mockResolvedValue(
    new Blob([new Uint8Array([1, 2, 3])], { type: 'image/png' }),
  );
  vi.mocked(postPrepSave).mockReset();
  vi.mocked(postPrepSave).mockResolvedValue({
    saved_path: '/lib/marmor_60x60.png',
    bytes: 4242,
  });
  vi.mocked(confirmOverwrite).mockReset();
  vi.mocked(confirmOverwrite).mockResolvedValue(true);
  vi.mocked(pickSavePathViaTauri).mockReset();
  vi.mocked(pickSavePathViaTauri).mockResolvedValue('/chosen/marmor_60x60_prep.png');
  useLibraryStore.getState().reset();
  useUiStore.getState().reset();
});

describe('DetailPane — KI-Vorschau', () => {
  it('ruft runPrepFillJob mit sourcePath == absolute_path (kein Thumbnail-Blob)', async () => {
    render(<DetailPane />);
    // Render via Füll-Button-Trigger (kein separater Button mehr). Der Q-Füll-Render läuft jetzt
    // über den Job (runPrepFillJob).
    await triggerFillRender();

    await waitFor(() => expect(runPrepFillJob).toHaveBeenCalledTimes(1));
    expect(runPrepFillJob).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceBlob: null, // kein Blob-Upload
        sourceFilename: ENTRY.filename,
        sourcePath: ENTRY.absolute_path, // source_path
        ops: expect.objectContaining({ rotate_deg: 6, fill_voids: 'lama' }),
      }),
    );
  });

  it('zeigt nach frischem Render das gebackene KI-Resultat (statt Thumbnail)', async () => {
    render(<DetailPane />);
    await triggerFillRender();

    // Der frühere ``<a download>`` ist weg; das frische Backend-Foto erkennt man am
    // ``(KI-gefuellt)``-Alt-Text der gebackenen Vorschau.
    const baked = await screen.findByAltText(/KI-gefüllt/i);
    expect(baked).toHaveAttribute('src', 'blob:fake-rendered');
  });

  it('Modus-Wechsel lama->mirror veraltet die alte Vorschau', async () => {
    // Regress-Schutz: merkte sich der Vorschau-Cache nur Pfad + Rotation. Ein Wechsel
    // lama<->mirror bei gleichem Pfad + Winkel zeigte den ALTEN Render weiter als „frisch" —
    // sichtbare Naht trotz Spiegel-Auswahl. Jetzt ist fill_voids Teil des Keys.
    render(<DetailPane />);
    // Frischer lama-Render -> gebackenes Foto sichtbar.
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    // Auf Spiegel-Kontext umschalten (gleicher Pfad + Winkel).
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'mirror',
      });
    });

    // Der alte lama-Render gilt nicht mehr als frisch: gebackenes Foto weg,
    // Veraltet-Hinweis da. Kein Stale-Bild mehr sichtbar.
    await waitFor(() =>
      expect(screen.queryByAltText(/KI-gefüllt/i)).toBeNull(),
    );
    expect(screen.getByText(/Vorschau veraltet/i)).toBeInTheDocument();
  });

  it('Fehlerpfad zeigt eine klare Meldung', async () => {
    vi.mocked(runPrepFillJob).mockRejectedValueOnce(new Error('boom'));
    render(<DetailPane />);
    await triggerFillRender();

    expect(await screen.findByText(/KI-Füllung: boom/i)).toBeInTheDocument();
  });

  // --- Quilting-Modus (ohne LaMa) -----------------------------

  it('Quilting-Modus schickt fill_voids=quilting (Trigger am Füll-Button)', async () => {
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'quilting',
      });
    });
    render(<DetailPane />);
    // Kein separater „Quilting-Vorschau anzeigen"-Button mehr; der Render läuft über den
    // Füll-Button-Trigger und schickt fill_voids=quilting.
    await triggerFillRender();

    await waitFor(() => expect(runPrepFillJob).toHaveBeenCalledTimes(1));
    expect(runPrepFillJob).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceBlob: null,
        sourceFilename: ENTRY.filename,
        sourcePath: ENTRY.absolute_path,
        ops: expect.objectContaining({ rotate_deg: 6, fill_voids: 'quilting' }),
      }),
    );

    // Das gebackene Quilting-Foto erscheint (kein Download-Link mehr).
    expect(await screen.findByAltText(/KI-gefüllt/i)).toBeInTheDocument();
  });

  it('Bug-Regress: Q-Füllung mit Crop bleibt frisch (kein „veraltet", Modus bleibt quilting)', async () => {
    // Reproduziert den Bibliotheks-Bug „Vorschau veraltet" nach Lücken füllen (Q)
    // bei großen Texturen (lange Laufzeit → viele interne Re-Renders). Zwei
    // gehärtete Ursachen: (1) die Frische wird gegen das committete ``ops``
    // statt den Roh-Draft geprüft; (2) der Crop-Re-Klamm liest frisches ``ops``
    // und überschreibt ``fill_voids='quilting'`` nicht mehr mit dem Default
    // ``'reflect'``. Hier: Quilting + gesetzter Crop backen, dann eine reine
    // Crop-Änderung (wie sie der Re-Klamm auslöst) — die Vorschau muss frisch
    // bleiben und der Modus quilting.
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'quilting',
        crop: { x: 0.1, y: 0.1, w: 0.8, h: 0.8 },
      });
    });
    render(<DetailPane />);
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    // Reiner Crop-Wechsel (Pfad/Winkel/Modus unverändert) — wie der Re-Klamm.
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'quilting',
        crop: { x: 0.2, y: 0.2, w: 0.5, h: 0.5 },
      });
    });

    expect(screen.queryByAltText(/KI-gefüllt/i)).not.toBeNull();
    expect(screen.queryByText(/Vorschau veraltet/i)).toBeNull();
    // Der Modus darf nicht still auf 'reflect'/'lama' zurückfallen.
    expect(
      useLibraryStore.getState().prepOps[ENTRY.absolute_path]?.fill_voids,
    ).toBe('quilting');
  });

  // --- Kein separater Render-Trigger-Button mehr ---------------

  it('kein separater „Vorschau anzeigen/aktualisieren"-Button mehr', async () => {
    render(<DetailPane />);
    // previewUrl abwarten, damit die (frühere) Render-Zeile gerendert wäre.
    await screen.findByAltText('marmor_60x60.png');
    expect(
      screen.queryByRole('button', { name: /Vorschau (anzeigen|aktualisieren)/i }),
    ).toBeNull();
  });

  it('Render nutzt den übergebenen Modus, NICHT den (stale) State', async () => {
    // Store sagt quilting; der Trigger erzwingt mirror (Stale-Closure-Fall).
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'quilting',
      });
    });
    render(<DetailPane />);
    await screen.findByAltText('marmor_60x60.png');
    fireEvent.click(screen.getByTestId('stub-fill-render-mirror'));

    await waitFor(() => expect(runPrepFillJob).toHaveBeenCalledTimes(1));
    // Der explizit übergebene Modus gewinnt — sonst stünde hier 'quilting'.
    expect(runPrepFillJob).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceBlob: null,
        sourcePath: ENTRY.absolute_path,
        ops: expect.objectContaining({ fill_voids: 'mirror', rotate_deg: 6 }),
      }),
    );
  });
});

// --- Abbrechen (laufenden Render stoppen) + Ergebnis verwerfen ---

describe('DetailPane — Abbrechen + Ergebnis verwerfen', () => {
  it('Abbrechen stoppt den laufenden Render ohne Fehler-Toast', async () => {
    // runPrepFillJob hängt, bis das AbortSignal feuert — so bleibt der Render
    // in ``loading`` und der „Abbrechen"-Button erscheint.
    vi.mocked(runPrepFillJob).mockImplementationOnce(
      ((args: { signal?: AbortSignal }) =>
        new Promise((_resolve, reject) => {
          args.signal?.addEventListener('abort', () => {
            reject(new DOMException('aborted', 'AbortError'));
          });
        })) as never,
    );
    render(<DetailPane />);
    await triggerFillRender();

    // Während des Renders ist „Abbrechen" sichtbar (bleibt erhalten).
    const cancel = await screen.findByRole('button', { name: /Abbrechen/i });
    // Der indeterminate Fortschritts-Balken läuft mit.
    expect(screen.getByRole('progressbar')).toBeInTheDocument();
    fireEvent.click(cancel);

    // Zurück auf idle: „Abbrechen" weg, kein Fehler-Text. Der Füll-Trigger bleibt nutzbar (der
    // separate Render-Button existiert nicht mehr).
    await waitFor(() =>
      expect(screen.queryByRole('button', { name: /Abbrechen/i })).toBeNull(),
    );
    // Nach Abschluss ist der Balken weg.
    expect(screen.queryByRole('progressbar')).toBeNull();
    expect(screen.queryByText(/Fehler:/i)).toBeNull();
    expect(screen.getByTestId('stub-fill-render')).toBeInTheDocument();
  });

  it('zeigt determinierten Fortschritt, wenn der Job Ticks meldet', async () => {
    // runPrepFillJob meldet 3/10 und hängt dann — so bleibt die Bar sichtbar
    // und zeigt den determinierten Stand (value/max + Prozent) statt nur „läuft…".
    vi.mocked(runPrepFillJob).mockImplementationOnce(
      ((args: { onProgress?: (c: number, t: number) => void }) => {
        args.onProgress?.(3, 10);
        return new Promise<Blob>(() => {
          /* hängt absichtlich */
        });
      }) as never,
    );
    render(<DetailPane />);
    await triggerFillRender();

    const bar = await screen.findByRole('progressbar');
    await waitFor(() => expect(bar).toHaveAttribute('value', '3'));
    expect(bar).toHaveAttribute('max', '10');
    expect(screen.getByText(/30\s*%/)).toBeInTheDocument();
  });

  it('„Ergebnis verwerfen" setzt prepOps + fertiges Resultat zurück', async () => {
    render(<DetailPane />);
    // Frisches Resultat erzeugen → gebackenes Foto da.
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    const discard = screen.getByRole('button', { name: /Ergebnis verwerfen/i });
    fireEvent.click(discard);

    // prepOps für den Pfad weg …
    expect(useLibraryStore.getState().prepOps[ENTRY.absolute_path]).toBeUndefined();
    // … und das fertige Resultat (gebackenes Foto) verschwindet.
    await waitFor(() =>
      expect(screen.queryByAltText(/KI-gefüllt/i)).toBeNull(),
    );
  });

  it('„Ergebnis verwerfen" ist versteckt, wenn weder Resultat noch Prep-Ops vorliegen', () => {
    act(() => {
      useLibraryStore.getState().clearPrepOps(ENTRY.absolute_path);
      useLibraryStore.getState().setPrepRotateDraft(0);
    });
    render(<DetailPane />);
    expect(
      screen.queryByRole('button', { name: /Ergebnis verwerfen/i }),
    ).toBeNull();
  });
});

// --- Detail-Pane Maus-Zoom + Pan ------------------------------------

// In jsdom ist ``clientWidth`` 0, daher setzt der Stage-Layout-Effekt
// ``stageLayout`` nie → Zoom bliebe deaktiviert. Dieser RO-Stub feuert beim
// ``observe`` mit einer festen Content-Box, sodass ``stageLayout`` gesetzt
// wird (a=1, weil imageShape vor onLoad null ist — für den Zoom-Pfad egal).
class FiringResizeObserver {
  private cb: ResizeObserverCallback;
  constructor(cb: ResizeObserverCallback) {
    this.cb = cb;
  }
  observe(): void {
    this.cb(
      [{ contentRect: { width: 400, height: 300 } }] as never,
      this as never,
    );
  }
  unobserve(): void {}
  disconnect(): void {}
}

const IDENTITY_TRANSFORM = 'translate(0px, 0px) scale(1)';

describe('DetailPane — Zoom/Pan', () => {
  it('Mausrad zoomt; Doppelklick setzt auf contain zurueck', async () => {
    vi.stubGlobal('ResizeObserver', FiringResizeObserver);
    render(<DetailPane />);
    const layer = await screen.findByTestId('detail-zoom-layer');
    expect(layer.style.transform).toBe(IDENTITY_TRANSFORM);

    const img = screen.getByAltText('marmor_60x60.png');
    fireEvent.wheel(img, { deltaY: -100 }); // hineinzoomen
    await waitFor(() => expect(layer.style.transform).toContain('scale(1.1'));

    // Doppelklick bei gezoomter Ansicht → contain-Reset (nicht Systemviewer).
    fireEvent.doubleClick(img);
    await waitFor(() => expect(layer.style.transform).toBe(IDENTITY_TRANSFORM));
  });

  it('Drag pannt, sobald ueber contain hinaus gezoomt ist', async () => {
    vi.stubGlobal('ResizeObserver', FiringResizeObserver);
    render(<DetailPane />);
    const layer = await screen.findByTestId('detail-zoom-layer');
    const img = screen.getByAltText('marmor_60x60.png');

    fireEvent.wheel(img, { deltaY: -100 });
    await waitFor(() => expect(layer.style.transform).toContain('scale(1.1'));

    fireEvent.mouseDown(img, { button: 0, clientX: 10, clientY: 10 });
    fireEvent.mouseMove(window, { clientX: 40, clientY: 25 });
    fireEvent.mouseUp(window, { clientX: 40, clientY: 25 });

    await waitFor(() =>
      expect(layer.style.transform).toBe('translate(30px, 15px) scale(1.1)'),
    );
  });

  it('Drag bei contain (zoom=1) ist No-op', async () => {
    vi.stubGlobal('ResizeObserver', FiringResizeObserver);
    render(<DetailPane />);
    const layer = await screen.findByTestId('detail-zoom-layer');
    const img = screen.getByAltText('marmor_60x60.png');

    fireEvent.mouseDown(img, { button: 0, clientX: 10, clientY: 10 });
    fireEvent.mouseMove(window, { clientX: 40, clientY: 25 });
    fireEvent.mouseUp(window, { clientX: 40, clientY: 25 });

    expect(layer.style.transform).toBe(IDENTITY_TRANSFORM);
  });

  it('Rotations-Wechsel setzt Zoom/Pan zurueck', async () => {
    vi.stubGlobal('ResizeObserver', FiringResizeObserver);
    render(<DetailPane />);
    const layer = await screen.findByTestId('detail-zoom-layer');
    const img = screen.getByAltText('marmor_60x60.png');

    fireEvent.wheel(img, { deltaY: -100 });
    await waitFor(() => expect(layer.style.transform).toContain('scale(1.1'));

    act(() => useLibraryStore.getState().setPrepRotateDraft(20));
    await waitFor(() => expect(layer.style.transform).toBe(IDENTITY_TRANSFORM));
  });
});

// --- Roh-Metadaten-Zeile --------------------------------------------

describe('DetailPane — Roh-Metadaten', () => {
  it('zeigt Groesse + Format sofort, Pixel nach Bild-Load, getrennt von cm', async () => {
    render(<DetailPane />);
    const meta = await screen.findByTestId('detail-meta');

    // Dateigröße (1024 B = 1.0 kB) + Format (PNG) sofort sichtbar.
    expect(meta).toHaveTextContent('1.0 kB');
    expect(meta).toHaveTextContent('PNG');
    // Pixelmasse: dezenter Platzhalter vor dem Bild-Load.
    expect(meta).toHaveTextContent('… px');
    // Die cm-Angabe lebt getrennt im Header, NICHT in der Meta-Zeile.
    expect(meta).not.toHaveTextContent('cm');

    // Bild-Load simulieren (jsdom liefert naturalWidth sonst 0).
    const img = await screen.findByAltText('marmor_60x60.png');
    Object.defineProperty(img, 'naturalWidth', { value: 4000, configurable: true });
    Object.defineProperty(img, 'naturalHeight', { value: 3000, configurable: true });
    fireEvent.load(img);

    await waitFor(() => expect(meta).toHaveTextContent('4000×3000 px'));
    expect(meta).not.toHaveTextContent('… px');
  });
});

// --- Eigenes Kontextmenü ------------------------------------------

describe('DetailPane — Kontextmenue', () => {
  it('Rechtsklick auf die Vorschau oeffnet das eigene Menue + unterdrueckt den Default', async () => {
    render(<DetailPane />);
    const img = await screen.findByAltText('marmor_60x60.png');
    // Vor dem Rechtsklick ist kein Menü da.
    expect(screen.queryByRole('menu', { name: /Bibliothek-Aktionen/i })).toBeNull();

    const evt = new MouseEvent('contextmenu', { bubbles: true, cancelable: true });
    fireEvent(img, evt);
    // Default unterdrückt (preventDefault) + eigenes Menü offen.
    expect(evt.defaultPrevented).toBe(true);
    const menu = screen.getByRole('menu', { name: /Bibliothek-Aktionen/i });
    expect(menu).toBeInTheDocument();
    expect(
      screen.getByRole('menuitem', { name: /Pfad kopieren/i }),
    ).toBeInTheDocument();
  });
});

// --- Speichern / Speichern unter… --------------------------------

describe('DetailPane — Speichern', () => {
  it('Save-Buttons sind bei Identitäts-Ops disabled', () => {
    act(() => {
      // Ops gesetzt, aber Identität (rotate=0, reflect, kein Crop/Flip).
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 0,
        fill_voids: 'reflect',
      });
      useLibraryStore.getState().setPrepRotateDraft(0);
    });
    render(<DetailPane />);
    expect(screen.getByRole('button', { name: 'Speichern' })).toBeDisabled();
    expect(
      screen.getByRole('button', { name: /Speichern unter/i }),
    ).toBeDisabled();
  });

  it('„Speichern" löst die Sicherheits-Rückfrage aus und ruft /prep-save mit absolute_path', async () => {
    render(<DetailPane />); // beforeEach: rotate=6, lama → non-identity
    const save = await screen.findByRole('button', { name: 'Speichern' });
    expect(save).toBeEnabled();

    fireEvent.click(save);

    await waitFor(() => expect(confirmOverwrite).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    expect(postPrepSave).toHaveBeenCalledWith(
      ENTRY.absolute_path, // savePath = Original überschreiben
      expect.objectContaining({ rotate_deg: 6, fill_voids: 'lama' }),
      ENTRY.absolute_path, // sourcePath
      null, // keine frische Vorschau → Backend rendert
    );
  });

  it('„Speichern" bei abgelehnter Rückfrage ist No-op', async () => {
    vi.mocked(confirmOverwrite).mockResolvedValueOnce(false);
    render(<DetailPane />);
    const save = await screen.findByRole('button', { name: 'Speichern' });

    fireEvent.click(save);

    await waitFor(() => expect(confirmOverwrite).toHaveBeenCalledTimes(1));
    expect(postPrepSave).not.toHaveBeenCalled();
  });

  it('„Speichern unter…" ruft den Save-Dialog und nutzt den zurückgegebenen Pfad', async () => {
    render(<DetailPane />);
    const saveAs = await screen.findByRole('button', { name: /Speichern unter/i });

    fireEvent.click(saveAs);

    await waitFor(() => expect(pickSavePathViaTauri).toHaveBeenCalledTimes(1));
    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    expect(postPrepSave).toHaveBeenCalledWith(
      '/chosen/marmor_60x60_prep.png',
      expect.objectContaining({ rotate_deg: 6, fill_voids: 'lama' }),
      ENTRY.absolute_path,
      null,
    );
  });

  it('„Speichern unter…" bei Dialog-Abbruch (null) ist No-op', async () => {
    vi.mocked(pickSavePathViaTauri).mockResolvedValueOnce(null);
    render(<DetailPane />);
    const saveAs = await screen.findByRole('button', { name: /Speichern unter/i });

    fireEvent.click(saveAs);

    await waitFor(() => expect(pickSavePathViaTauri).toHaveBeenCalledTimes(1));
    expect(postPrepSave).not.toHaveBeenCalled();
  });

  it('verwendet die frische KI-Vorschau-Bytes wieder, statt neu zu rendern', async () => {
    render(<DetailPane />);
    // Frische Vorschau backen → gebackenes Foto erscheint.
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    const saveAs = screen.getByRole('button', { name: /Speichern unter/i });
    fireEvent.click(saveAs);

    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    // 4. Argument ist jetzt ein Blob (hochgeladene Vorschau-Bytes), nicht null.
    expect(postPrepSave).toHaveBeenCalledWith(
      '/chosen/marmor_60x60_prep.png',
      expect.objectContaining({ rotate_deg: 6 }),
      ENTRY.absolute_path,
      expect.any(Blob),
    );
  });
});

// --- Crop-Entkopplung + Overlay über dem gefüllten Render --------------

describe('DetailPane — Crop über Füll-Render', () => {
  it('Füll-Render wird OHNE Crop angefordert (renderOps.crop === null)', async () => {
    // Crop in den Ops setzen — er darf den Füll-Render NICHT mehr schneiden.
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'lama',
        crop: { x: 0.1, y: 0.1, w: 0.8, h: 0.8 },
      });
    });
    render(<DetailPane />);
    await triggerFillRender();

    await waitFor(() => expect(runPrepFillJob).toHaveBeenCalledTimes(1));
    // ``ops`` (renderOps): trotz gesetztem ops.crop wird crop:null gerendert.
    expect(runPrepFillJob).toHaveBeenCalledWith(
      expect.objectContaining({
        sourceBlob: null,
        sourcePath: ENTRY.absolute_path,
        ops: expect.objectContaining({ rotate_deg: 6, fill_voids: 'lama', crop: null }),
      }),
    );
  });

  it('das Crop-Overlay liegt AUCH über dem gefüllten Render (showCropOverlay true)', async () => {
    vi.stubGlobal('ResizeObserver', FiringResizeObserver);
    act(() => {
      useLibraryStore.getState().setCropActive(true);
    });
    render(<DetailPane />);
    // Füll-Render backen → gebackenes Foto erscheint.
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    // War das Overlay bei gezeigtem Render ausgeblendet; jetzt da.
    await waitFor(() =>
      expect(
        screen.queryByRole('button', { name: /Ausschnitt verschieben/i }),
      ).not.toBeNull(),
    );
  });

  it('ein Crop-Wechsel invalidiert den gefüllten Render NICHT mehr', async () => {
    render(<DetailPane />);
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    // Crop nachträglich ändern (gleicher Pfad/Winkel/Modus).
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'lama',
        crop: { x: 0.2, y: 0.2, w: 0.5, h: 0.5 },
      });
    });

    // Anders als beim Modus-Wechsel: der gebackene Render bleibt frisch.
    expect(screen.queryByAltText(/KI-gefüllt/i)).not.toBeNull();
    expect(screen.queryByText(/Vorschau veraltet/i)).toBeNull();
  });

  it('Speichern mit gesetztem Crop rendert neu (Crop fließt mit, kein ungecroppter Blob-Durchschrieb)', async () => {
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'lama',
        crop: { x: 0.1, y: 0.1, w: 0.8, h: 0.8 },
      });
    });
    render(<DetailPane />);
    // Frische (ungeschnittene) Vorschau backen.
    await triggerFillRender();
    await screen.findByAltText(/KI-gefüllt/i);

    const saveAs = screen.getByRole('button', { name: /Speichern unter/i });
    fireEvent.click(saveAs);

    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    const call = vi.mocked(postPrepSave).mock.calls.at(-1);
    // Der ungeschnittene Vorschau-Blob darf NICHT durchgeschrieben werden
    // (sonst ginge der Crop verloren) → 4. Argument null = Backend rendert
    // voll-auflösend aus den Ops inkl. Crop neu.
    expect(call?.[3]).toBeNull();
    // …und der Crop ist Teil der mitgeschickten Ops.
    const sentOps = call?.[1] as { crop?: unknown };
    expect(sentOps.crop).not.toBeNull();
    expect(sentOps.crop).toBeDefined();
  });
});

// --- Destruktives „Anwenden (einbacken)" + Post-Save -------------------

describe('DetailPane — Backen + Post-Save', () => {
  it('„Speichern" (Überschreiben) setzt Ops danach zurück (Datei == Resultat)', async () => {
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'lama',
        crop: { x: 0.1, y: 0.1, w: 0.8, h: 0.8 },
      });
    });
    render(<DetailPane />);
    await screen.findByAltText('marmor_60x60.png');

    const save = await screen.findByRole('button', { name: 'Speichern' });
    fireEvent.click(save);

    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    // Nach dem Überschreiben sind die Prep-Ops weg (kein Doppel-Anwenden über
    // die bereits geschnittene Datei).
    await waitFor(() =>
      expect(
        useLibraryStore.getState().prepOps[ENTRY.absolute_path],
      ).toBeUndefined(),
    );
  });

  it('„Speichern unter…" lässt die Ops stehen (Original unverändert, Weiterarbeiten)', async () => {
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 6,
        fill_voids: 'lama',
        crop: { x: 0.1, y: 0.1, w: 0.8, h: 0.8 },
      });
    });
    render(<DetailPane />);
    const saveAs = await screen.findByRole('button', { name: /Speichern unter/i });
    fireEvent.click(saveAs);

    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    // Anders als beim Überschreiben: die Ops bleiben erhalten.
    expect(
      useLibraryStore.getState().prepOps[ENTRY.absolute_path],
    ).toBeDefined();
  });

  it('Backen setzt Ops zurück und tauscht die Render-Quelle aufs Arbeitsbild (Blob)', async () => {
    // beforeEach: ops = { rotate_deg: 6, fill_voids: 'lama' }, draft 6.
    render(<DetailPane />);
    await screen.findByAltText('marmor_60x60.png');

    // 1. Bake: ohne Arbeitsbild rendert das Backen aus ``source_path``.
    fireEvent.click(screen.getByTestId('stub-apply-flatten'));
    await waitFor(() => expect(postPrep).toHaveBeenCalledTimes(1));
    const firstCall = vi.mocked(postPrep).mock.calls[0]!;
    expect(firstCall[0]).toBeNull(); // kein Blob
    expect(firstCall[4]).toBe(ENTRY.absolute_path); // source_path

    // Ops nach dem Bake vergessen.
    await waitFor(() =>
      expect(
        useLibraryStore.getState().prepOps[ENTRY.absolute_path],
      ).toBeUndefined(),
    );

    // 2. Neue Ops auf dem gebackenen Bild → ein KI/Q-Render nutzt jetzt die
    //    Blob-Quelle (kein source_path mehr).
    act(() => {
      useLibraryStore.getState().setPrepOps(ENTRY.absolute_path, {
        rotate_deg: 3,
        fill_voids: 'mirror',
      });
      useLibraryStore.getState().setPrepRotateDraft(3);
    });
    fireEvent.click(screen.getByTestId('stub-fill-render'));
    // Der Füll-Render läuft jetzt über runPrepFillJob; postPrep bleibt bei 1 (nur der Bake).
    // Die zweite Quelle ist der Arbeitsbild-Blob.
    await waitFor(() => expect(runPrepFillJob).toHaveBeenCalledTimes(1));
    expect(postPrep).toHaveBeenCalledTimes(1);
    const fillArgs = vi.mocked(runPrepFillJob).mock.calls[0]![0];
    expect(fillArgs.sourceBlob).toBeInstanceOf(Blob); // Blob-Quelle
    expect(fillArgs.sourcePath).toBeUndefined(); // kein source_path
  });

  it('Nach dem Backen zeigt das <img> das Arbeitsbild (neuer src)', async () => {
    render(<DetailPane />);
    const imgBefore = await screen.findByAltText('marmor_60x60.png');
    expect(imgBefore).toHaveAttribute('src', 'blob:fake-thumb');

    fireEvent.click(screen.getByTestId('stub-apply-flatten'));

    await waitFor(() =>
      expect(screen.getByAltText('marmor_60x60.png')).toHaveAttribute(
        'src',
        'blob:fake-rendered',
      ),
    );
  });

  it('nach dem Backen folgt die Meta-Zeile dem Arbeitsbild (Blob-Groesse/-Format)', async () => {
    render(<DetailPane />);
    await screen.findByAltText('marmor_60x60.png');
    const meta = screen.getByTestId('detail-meta');
    // Vor dem Bake: Original-Bytes (1024 = 1.0 kB), nicht die 3-B-Blobgröße.
    expect(meta).toHaveTextContent('1.0 kB');
    expect(meta).not.toHaveTextContent('3 B');

    fireEvent.click(screen.getByTestId('stub-apply-flatten'));

    // Nach dem Bake: Arbeitsbild-Blob (3 Bytes, image/png).
    await waitFor(() => expect(meta).toHaveTextContent('3 B'));
    expect(meta).toHaveTextContent('PNG');
    expect(meta).not.toHaveTextContent('1.0 kB');
  });

  it('Speichern aus dem Arbeitsbild reicht den gebackenen Blob durch (nie Original-Quelle)', async () => {
    render(<DetailPane />);
    await screen.findByAltText('marmor_60x60.png');

    // Backen → Ops identisch, Arbeitsbild gesetzt.
    fireEvent.click(screen.getByTestId('stub-apply-flatten'));
    await waitFor(() => expect(postPrep).toHaveBeenCalledTimes(1));
    await waitFor(() =>
      expect(
        useLibraryStore.getState().prepOps[ENTRY.absolute_path],
      ).toBeUndefined(),
    );

    // Trotz Identity-Ops ist „Speichern" aktiv (Arbeitsbild weicht ab).
    const saveAs = await screen.findByRole('button', { name: /Speichern unter/i });
    expect(saveAs).not.toBeDisabled();
    fireEvent.click(saveAs);

    await waitFor(() => expect(postPrepSave).toHaveBeenCalledTimes(1));
    // 4. Argument (rendered) ist der gebackene Blob → Backend rendert NICHT
    //    aus dem Original-source_path.
    const saveCall = vi.mocked(postPrepSave).mock.calls[0]!;
    expect(saveCall[3]).toBeInstanceOf(Blob);
  });

  it('„Ergebnis verwerfen" wirft das Arbeitsbild weg (zurück aufs Original)', async () => {
    render(<DetailPane />);
    await screen.findByAltText('marmor_60x60.png');
    fireEvent.click(screen.getByTestId('stub-apply-flatten'));
    await waitFor(() =>
      expect(screen.getByAltText('marmor_60x60.png')).toHaveAttribute(
        'src',
        'blob:fake-rendered',
      ),
    );

    fireEvent.click(screen.getByRole('button', { name: /Ergebnis verwerfen/i }));
    // Zurück aufs Original-Thumbnail.
    await waitFor(() =>
      expect(screen.getByAltText('marmor_60x60.png')).toHaveAttribute(
        'src',
        'blob:fake-thumb',
      ),
    );
  });
});
