// PrepZone-Smokes (Rotation-Slider, Füll-Buttons, Zuschneiden). Der „Verwerfen"-Button ist raus
// (Zurücksetzen liegt jetzt im DetailPane-„Ergebnis verwerfen", s. DetailPane.test.tsx). Der
// frühere Vier-Wege-Radio-Block ist Füll-Buttons gewichen. Der KI-/mirror-Button ist entfernt; es
// bleibt „Lücken füllen (Q)" (quilting) + „Ohne Füllung". Q gilt über ±45°. Die Füll-Buttons lösen
// jetzt zusätzlich den Render aus (``onRequestRender``); Re-Klick rendert NEU (kein Toggle-off
// mehr). Der Weg zurück auf ``reflect`` liegt im eigenen „Ohne Füllung"-Button.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useLibraryStore } from '../../../state/libraryStore';
import { PrepZone } from '../PrepZone';

beforeEach(() => {
  useLibraryStore.getState().reset();
  useLibraryStore.getState().selectEntry('/lib/marmor.png');
});

afterEach(() => {
  cleanup();
  useLibraryStore.getState().reset();
});

describe('PrepZone', () => {
  it('zeigt Hinweis, wenn kein Eintrag selektiert', () => {
    useLibraryStore.getState().selectEntry(null);
    render(<PrepZone />);
    expect(screen.getByText(/Kein Eintrag selektiert/i)).toBeInTheDocument();
  });

  it('Rotation-Number-Input triggert prepOps-Schreiben bei Commit (blur)', () => {
    // Der Range-Slider ist durch das Canvas-Overlay ersetzt; der Number-Input bleibt (commit
    // onBlur statt onMouseUp).
    render(<PrepZone />);
    const input = screen.getByLabelText(/Rotation/i, {
      selector: 'input[type=number]',
    });
    fireEvent.change(input, { target: { value: '3' } });
    fireEvent.blur(input);
    const ops = useLibraryStore.getState().prepOps['/lib/marmor.png'];
    expect(ops).toBeDefined();
    expect(ops?.rotate_deg).toBe(3);
    expect(ops?.fill_voids).toBe('reflect');
  });

  // Q gilt über den ganzen ±45°-Bereich.

  const PATH = '/lib/marmor.png';
  const qButton = () =>
    screen.getByRole('button', { name: /Lücken füllen \(Q\)/i });
  const ohneButton = () =>
    screen.getByRole('button', { name: /Ohne Füllung/i });

  it('der KI-/mirror-Füll-Button ist entfernt', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'reflect',
    });
    render(<PrepZone />);
    expect(
      screen.queryByRole('button', { name: /Lücken füllen \(KI\)/i }),
    ).toBeNull();
  });

  it('bei rotate_deg=0 ist der Q-Füll-Button disabled (keine Voids)', () => {
    render(<PrepZone />);
    expect(qButton()).toBeDisabled();
  });

  it('bei 5° ist der Q-Füll-Button aktiv', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'reflect',
    });
    render(<PrepZone />);
    expect(qButton()).toBeEnabled();
  });

  it('bei 30° ist Q weiterhin aktiv (über den ganzen ±45°-Bereich)', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 30,
      fill_voids: 'reflect',
    });
    render(<PrepZone />);
    expect(qButton()).toBeEnabled();
  });

  it('Klick auf Q setzt fill_voids=quilting UND löst den Render aus', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'reflect',
    });
    const onRequestRender = vi.fn();
    render(<PrepZone onRequestRender={onRequestRender} />);
    fireEvent.click(qButton());
    expect(useLibraryStore.getState().prepOps[PATH]?.fill_voids).toBe('quilting');
    // Modus + Winkel explizit (Stale-Closure-Schutz).
    expect(onRequestRender).toHaveBeenCalledTimes(1);
    expect(onRequestRender).toHaveBeenCalledWith({ fillMode: 'quilting', rotateDeg: 5 });
  });

  it('Re-Klick auf den aktiven Füller rendert NEU (kein Toggle-off mehr)', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'quilting',
    });
    const onRequestRender = vi.fn();
    render(<PrepZone onRequestRender={onRequestRender} />);
    // Q ist aktiv (aria-pressed) — erneuter Klick → bleibt quilting + Re-Render.
    expect(qButton()).toHaveAttribute('aria-pressed', 'true');
    fireEvent.click(qButton());
    const ops = useLibraryStore.getState().prepOps[PATH];
    expect(ops?.fill_voids).toBe('quilting');
    expect(ops?.rotate_deg).toBe(5);
    expect(onRequestRender).toHaveBeenCalledWith({ fillMode: 'quilting', rotateDeg: 5 });
  });

  it('„Ohne Füllung" setzt reflect zurück OHNE Render', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'quilting',
    });
    const onRequestRender = vi.fn();
    render(<PrepZone onRequestRender={onRequestRender} />);
    fireEvent.click(ohneButton());
    const ops = useLibraryStore.getState().prepOps[PATH];
    expect(ops?.fill_voids).toBe('reflect');
    expect(ops?.rotate_deg).toBe(5);
    // reflect ist nicht renderbar → kein Render-Trigger.
    expect(onRequestRender).not.toHaveBeenCalled();
    expect(ohneButton()).toHaveAttribute('aria-pressed', 'true');
  });

  it('kein „Erstaufruf ~30 s"-Hint mehr (KI-Füller entfernt)', () => {
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'reflect',
    });
    render(<PrepZone />);
    fireEvent.click(qButton());
    expect(screen.queryByText(/Erstaufruf/i)).toBeNull();
  });

  it('Regress: geladenes mirror fällt über der 10°-Grenze sauber auf reflect zurück', () => {
    // mirror (Altdaten) bei flachem Winkel aktiv …
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'mirror',
    });
    render(<PrepZone />);
    expect(useLibraryStore.getState().prepOps[PATH]?.fill_voids).toBe('mirror');
    // … jetzt über die 10°-Grenze ziehen → kein hängendes mirror.
    const input = screen.getByLabelText(/Rotation/i, {
      selector: 'input[type=number]',
    });
    fireEvent.change(input, { target: { value: '30' } });
    const ops = useLibraryStore.getState().prepOps[PATH];
    expect(ops?.fill_voids).toBe('reflect');
    expect(ops?.fill_voids).not.toBe('mirror');
  });

  // --- Verlustfreie Ausricht-Ops (90°-Schritte + Spiegeln) ---

  it('„90° rechts" setzt rotate_quarter zyklisch (1→2→3→0)', () => {
    render(<PrepZone />);
    const right = screen.getByRole('button', { name: /90° nach rechts/i });
    const path = '/lib/marmor.png';
    fireEvent.click(right);
    expect(useLibraryStore.getState().prepOps[path]?.rotate_quarter).toBe(1);
    fireEvent.click(right);
    expect(useLibraryStore.getState().prepOps[path]?.rotate_quarter).toBe(2);
    fireEvent.click(right);
    expect(useLibraryStore.getState().prepOps[path]?.rotate_quarter).toBe(3);
    // Vierter Klick → 0; sonst alles neutral → Identity-Auto-Clear feuert.
    fireEvent.click(right);
    expect(useLibraryStore.getState().prepOps[path]).toBeUndefined();
  });

  it('„90° links" setzt rotate_quarter rueckwaerts (0→3)', () => {
    render(<PrepZone />);
    const left = screen.getByRole('button', { name: /90° nach links/i });
    fireEvent.click(left);
    expect(
      useLibraryStore.getState().prepOps['/lib/marmor.png']?.rotate_quarter,
    ).toBe(3);
  });

  it('Flip-Toggles setzen flip_h / flip_v und schalten zurueck (Identity-Clear)', () => {
    render(<PrepZone />);
    const path = '/lib/marmor.png';
    const flipH = screen.getByRole('button', { name: /Horizontal spiegeln/i });
    const flipV = screen.getByRole('button', { name: /Vertikal spiegeln/i });

    fireEvent.click(flipH);
    expect(useLibraryStore.getState().prepOps[path]?.flip_h).toBe(true);
    fireEvent.click(flipV);
    expect(useLibraryStore.getState().prepOps[path]?.flip_v).toBe(true);

    // Aktiver Flip ist als gedrückt markiert (aria-pressed).
    expect(flipH).toHaveAttribute('aria-pressed', 'true');

    // Beide wieder aus → alles neutral → Auto-Clear.
    fireEvent.click(flipH);
    expect(useLibraryStore.getState().prepOps[path]?.flip_h).toBe(false);
    fireEvent.click(flipV);
    expect(useLibraryStore.getState().prepOps[path]).toBeUndefined();
  });

  // --- Zuschneiden-Toggle -----------------------------------

  it('Zuschneiden-Toggle aktiviert das Tool und schreibt einen Default-Crop', () => {
    render(<PrepZone />);
    const path = '/lib/marmor.png';
    const toggle = screen.getByRole('button', { name: /Zuschneiden/i });
    // Vorher inaktiv, kein Crop.
    expect(useLibraryStore.getState().cropActive).toBe(false);
    fireEvent.click(toggle);
    // Tool aktiv + zentrierter 80%-Rahmen committed (verfügbar bei rotate=0).
    expect(useLibraryStore.getState().cropActive).toBe(true);
    expect(toggle).toHaveAttribute('aria-pressed', 'true');
    expect(useLibraryStore.getState().prepOps[path]?.crop).toEqual({
      x: 0.1,
      y: 0.1,
      w: 0.8,
      h: 0.8,
    });
    // Draft folgt für das Overlay.
    expect(useLibraryStore.getState().prepCropDraft).toEqual({
      x: 0.1,
      y: 0.1,
      w: 0.8,
      h: 0.8,
    });
  });

  it('Zuschneiden-Toggle aus entfernt den Crop wieder (Identity-Auto-Clear)', () => {
    render(<PrepZone />);
    const path = '/lib/marmor.png';
    const toggle = screen.getByRole('button', { name: /Zuschneiden/i });
    fireEvent.click(toggle); // an
    fireEvent.click(toggle); // aus
    expect(useLibraryStore.getState().cropActive).toBe(false);
    expect(useLibraryStore.getState().prepCropDraft).toBeNull();
    // Crop war die einzige Op → alles neutral → Auto-Clear.
    expect(useLibraryStore.getState().prepOps[path]).toBeUndefined();
  });

  it('Crop bleibt bei aktiver Rotation erhalten (non-identity)', () => {
    const path = '/lib/marmor.png';
    useLibraryStore.getState().setPrepOps(path, {
      rotate_deg: 5,
      fill_voids: 'reflect',
    });
    render(<PrepZone />);
    fireEvent.click(screen.getByRole('button', { name: /Zuschneiden/i }));
    // Crop hinzugefügt, Rotation bleibt.
    const ops = useLibraryStore.getState().prepOps[path];
    expect(ops?.rotate_deg).toBe(5);
    expect(ops?.crop).toEqual({ x: 0.1, y: 0.1, w: 0.8, h: 0.8 });
    // Toggle aus → Crop weg, Rotation bleibt (kein Auto-Clear).
    fireEvent.click(screen.getByRole('button', { name: /Zuschneiden/i }));
    const after = useLibraryStore.getState().prepOps[path];
    expect(after?.rotate_deg).toBe(5);
    expect(after?.crop ?? null).toBeNull();
  });

  // --- „Anwenden (einbacken)"-Knopf --------------------------

  it('„Anwenden (einbacken)" erscheint nur bei nicht-identischen Ops', () => {
    render(<PrepZone />);
    // Identität (frisch): kein Bake-Knopf.
    expect(
      screen.queryByRole('button', { name: /Anwenden \(einbacken\)/i }),
    ).toBeNull();
    // Echte Rotation committen → Knopf erscheint.
    const input = screen.getByLabelText(/Rotation/i, {
      selector: 'input[type=number]',
    });
    fireEvent.change(input, { target: { value: '5' } });
    fireEvent.blur(input);
    expect(
      screen.getByRole('button', { name: /Anwenden \(einbacken\)/i }),
    ).toBeInTheDocument();
  });

  it('„Anwenden (einbacken)" ruft onApplyFlatten', () => {
    const onApplyFlatten = vi.fn();
    useLibraryStore.getState().setPrepOps(PATH, {
      rotate_deg: 5,
      fill_voids: 'reflect',
    });
    render(<PrepZone onApplyFlatten={onApplyFlatten} />);
    fireEvent.click(
      screen.getByRole('button', { name: /Anwenden \(einbacken\)/i }),
    );
    expect(onApplyFlatten).toHaveBeenCalledTimes(1);
  });

  it('Identity-Auto-Clear feuert erst, wenn ALLE vier Ops neutral sind', () => {
    const path = '/lib/marmor.png';
    // Start: nur eine Rotation gesetzt (non-identity).
    useLibraryStore.getState().setPrepOps(path, {
      rotate_deg: 4,
      fill_voids: 'reflect',
      rotate_quarter: 0,
      flip_h: false,
      flip_v: false,
    });
    render(<PrepZone />);
    // 90° rechts dazu → weiterhin non-identity (rotate_deg=4 bleibt).
    fireEvent.click(screen.getByRole('button', { name: /90° nach rechts/i }));
    let ops = useLibraryStore.getState().prepOps[path];
    expect(ops?.rotate_quarter).toBe(1);
    expect(ops?.rotate_deg).toBe(4);
    // Rotation auf 0 zurücksetzen — quarter=1 hält den Eintrag non-identity.
    const input = screen.getByLabelText(/Rotation/i, {
      selector: 'input[type=number]',
    });
    fireEvent.change(input, { target: { value: '0' } });
    fireEvent.blur(input);
    ops = useLibraryStore.getState().prepOps[path];
    expect(ops).toBeDefined();
    expect(ops?.rotate_quarter).toBe(1);
    expect(ops?.rotate_deg).toBe(0);
    // Erst wenn auch quarter neutral wird (3× rechts → 0), greift der Clear.
    const right = screen.getByRole('button', { name: /90° nach rechts/i });
    fireEvent.click(right);
    fireEvent.click(right);
    fireEvent.click(right);
    expect(useLibraryStore.getState().prepOps[path]).toBeUndefined();
  });
});
