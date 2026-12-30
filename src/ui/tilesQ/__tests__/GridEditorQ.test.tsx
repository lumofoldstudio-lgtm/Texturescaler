// GridEditorQ-Render-Tests.

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesQStore } from '../../../state/tilesQStore';
import { GridEditorQ } from '../GridEditorQ';

const VIEWPORT = { w: 800, h: 600 };

// GridEditorQ misst die Vorschau-Box per ResizeObserver (jsdom kennt die API nicht); Stub wie im
// KI-GridEditor-Test.
class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  useTilesQStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useTilesQStore.getState().reset();
});

describe('GridEditorQ', () => {
  it('rendert 1x1-Grid mit Default und zeigt Edge-Add-Pfeile', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    expect(screen.getByLabelText(/Grid-Editor \(Nahtlos-Q\)/i)).toBeInTheDocument();
    // Default 1x1-Layout.
    expect(screen.getByText(/Grid 1×1/i)).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Spalte rechts anfügen/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Reihe unten anfügen/i })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Eck-Zelle/i })).toBeInTheDocument();
  });

  it('Spalten-Pfeil fuegt eine Zelle hinzu', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    const before = useTilesQStore.getState().grid.length;
    fireEvent.click(screen.getByRole('button', { name: /Spalte rechts anfügen/i }));
    const after = useTilesQStore.getState().grid.length;
    expect(after).toBe(before + 1);
  });

  it('disabled-Prop deaktiviert alle Edge-Buttons', () => {
    render(<GridEditorQ viewport={VIEWPORT} disabled />);
    expect(screen.getByRole('button', { name: /Spalte rechts anfügen/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Reihe unten anfügen/i })).toBeDisabled();
    expect(screen.getByRole('button', { name: /Eck-Zelle/i })).toBeDisabled();
  });

  it('Shape-Preset 3 × 2 setzt das Grid auf 3 Spalten × 2 Zeilen', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(screen.getByRole('button', { name: /Preset 3 × 2/i }));
    expect(useTilesQStore.getState().grid).toHaveLength(6);
    expect(screen.getByText(/Grid 3×2/i)).toBeInTheDocument();
  });

  it('Shape-Preset 1 × 1 setzt ein gewachsenes Grid zurueck', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(screen.getByRole('button', { name: /Preset 3 × 2/i }));
    expect(useTilesQStore.getState().grid).toHaveLength(6);
    fireEvent.click(screen.getByRole('button', { name: /Preset 1 × 1/i }));
    expect(useTilesQStore.getState().grid).toHaveLength(1);
    expect(screen.getByText(/Grid 1×1/i)).toBeInTheDocument();
  });

  it('Spalten-Input aendert die Grid-Breite', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.change(screen.getByLabelText('Anzahl Spalten'), {
      target: { value: '3' },
    });
    const { grid } = useTilesQStore.getState();
    const cols = Math.max(...grid.map((c) => c.col)) + 1;
    expect(cols).toBe(3);
  });

  it('Auto-Mirror: neue Preset-Zelle (0,1) spiegelt flip_x', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(screen.getByRole('button', { name: /Preset 2 × 1/i }));
    const grid = useTilesQStore.getState().grid;
    const c01 = grid.find((c) => c.row === 0 && c.col === 1);
    expect(c01?.flip_x).toBe(true);
  });

  it('Per-Zell-Zoom: Hineinzoomen setzt cell.zoom > 1', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(
      screen.getByRole('button', { name: /Zelle \(0, 0\) hineinzoomen/i }),
    );
    const c00 = useTilesQStore.getState().grid.find(
      (c) => c.row === 0 && c.col === 0,
    );
    expect(c00?.zoom).toBeGreaterThan(1);
  });

  it('Per-Zell-Fein-Drehung: gegen Uhrzeigersinn setzt fine_angle_deg > 0', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(
      screen.getByRole('button', {
        name: /Zelle \(0, 0\) gegen den Uhrzeigersinn fein drehen/i,
      }),
    );
    const c00 = useTilesQStore.getState().grid.find(
      (c) => c.row === 0 && c.col === 0,
    );
    expect(c00?.fine_angle_deg).toBe(1);
  });

  it('disabled-Prop sperrt Zoom-/Fein-Dreh-Buttons', () => {
    render(<GridEditorQ viewport={VIEWPORT} disabled />);
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) hineinzoomen/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole('button', {
        name: /Zelle \(0, 0\) im Uhrzeigersinn fein drehen/i,
      }),
    ).toBeDisabled();
  });

  it('„Ecken füllen" ist bei Identitaets-Zelle gesperrt, nach Zoom aktiv', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) Ecken füllen/i }),
    ).toBeDisabled();
    fireEvent.click(
      screen.getByRole('button', { name: /Zelle \(0, 0\) hineinzoomen/i }),
    );
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) Ecken füllen/i }),
    ).toBeEnabled();
  });

  it('zeigt das gebackene Raster als <img>, wenn ein Bake im Store liegt', () => {
    useTilesQStore.getState().setCellBake(0, 0, {
      cellId: 'a'.repeat(32),
      previewObjectUrl: 'blob:baked',
    });
    render(<GridEditorQ viewport={VIEWPORT} />);
    const img = screen.getByAltText(/Gefülltes Raster Zelle \(0, 0\)/i);
    expect(img).toHaveAttribute('src', 'blob:baked');
  });
});

describe('GridEditorQ — Remove (Einzel-Zelle, 1:1 zur KI-Seite)', () => {
  it('Remove disabled bei einzelner Zelle (Grid darf nicht leer werden)', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) entfernen/i }),
    ).toBeDisabled();
  });

  it('jede Zelle eines 2x2-Grids ist entfernbar (kein Rechteck-Zwang mehr)', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(screen.getByRole('button', { name: /Eck-Zelle/i }));
    expect(useTilesQStore.getState().grid.length).toBe(4);
    const btn = screen.getByRole('button', {
      name: /Zelle \(0, 0\) entfernen/i,
    });
    expect(btn).not.toBeDisabled();
    // Klick entfernt **nur** diese eine Zelle (Loch erlaubt) → 3 Zellen.
    fireEvent.click(btn);
    const grid = useTilesQStore.getState().grid;
    expect(grid.length).toBe(3);
    expect(grid.find((c) => c.row === 0 && c.col === 0)).toBeUndefined();
  });

  it('Regress: eine per Reihe-Add angefuegte Zelle laesst sich direkt entfernen', () => {
    render(<GridEditorQ viewport={VIEWPORT} />);
    fireEvent.click(
      screen.getByRole('button', { name: /Reihe unten anfügen/i }),
    );
    expect(useTilesQStore.getState().grid.length).toBe(2);
    fireEvent.click(
      screen.getByRole('button', { name: /Zelle \(1, 0\) entfernen/i }),
    );
    expect(useTilesQStore.getState().grid.length).toBe(1);
    expect(useTilesQStore.getState().grid[0]).toMatchObject({ row: 0, col: 0 });
  });
});
