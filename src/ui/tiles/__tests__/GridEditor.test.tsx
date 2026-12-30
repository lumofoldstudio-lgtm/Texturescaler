// GridEditor-Render-Tests.
//
// Schwerpunkte:
//   - Edge-Add-Pfeile fügen neue Reihen/Spalten mit korrekter Auto-
//     Spiegelung in den Store.
//   - Per-Cell-Toolbar: Rotate cycelt korrekt (quadratisch und
//     rechteckig), Flip-Toggles wirken.
//   - Limit-Disabled: bei Tile-Pixelmaßen, die die nächste Spalte/Reihe
//     über 4096 px schicken, sind die Add-Pfeile disabled.
//   - Remove: 🗑 entfernt **nur** die geklickte Zelle und ist aktiv,
//     sobald das Grid mehr als eine Zelle hat; nur die letzte Zelle bleibt
//     gesperrt (Grid darf nie leer werden).

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';

import { useTilesStore } from '../../../state/tilesStore';
import { GridEditor } from '../GridEditor';

class StubResizeObserver {
  observe(): void {}
  unobserve(): void {}
  disconnect(): void {}
}

beforeEach(() => {
  vi.stubGlobal('ResizeObserver', StubResizeObserver);
  if (typeof URL.createObjectURL !== 'function') {
    vi.stubGlobal('URL', {
      ...URL,
      createObjectURL: () => 'blob:stub',
      revokeObjectURL: () => undefined,
    });
  }
  useTilesStore.getState().reset();
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  useTilesStore.getState().reset();
});

describe('GridEditor — Edge-Add', () => {
  it('Spalte rechts: 1x1 -> 1x2 mit flip_x getoggelt', () => {
    render(<GridEditor />);
    fireEvent.click(screen.getByRole('button', { name: /Spalte rechts/i }));
    const grid = useTilesStore.getState().grid;
    expect(grid.length).toBe(2);
    const newCell = grid.find((c) => c.row === 0 && c.col === 1);
    expect(newCell).toEqual({
      row: 0,
      col: 1,
      rot90: 0,
      flip_x: true,
      flip_y: false,
    });
  });

  it('Reihe unten: 1x1 -> 2x1 mit flip_y getoggelt', () => {
    render(<GridEditor />);
    fireEvent.click(screen.getByRole('button', { name: /Reihe unten/i }));
    const grid = useTilesStore.getState().grid;
    expect(grid.length).toBe(2);
    const newCell = grid.find((c) => c.row === 1 && c.col === 0);
    expect(newCell).toEqual({
      row: 1,
      col: 0,
      rot90: 0,
      flip_x: false,
      flip_y: true,
    });
  });

  it('Ecke unten-rechts: 1x1 -> 2x2 mit konsistenter Spiegelung', () => {
    render(<GridEditor />);
    fireEvent.click(
      screen.getByRole('button', { name: /Eck-Zelle unten-rechts/i }),
    );
    const grid = useTilesStore.getState().grid;
    expect(grid.length).toBe(4);
    expect(grid).toContainEqual({
      row: 0,
      col: 0,
      rot90: 0,
      flip_x: false,
      flip_y: false,
    });
    expect(grid).toContainEqual({
      row: 0,
      col: 1,
      rot90: 0,
      flip_x: true,
      flip_y: false,
    });
    expect(grid).toContainEqual({
      row: 1,
      col: 0,
      rot90: 0,
      flip_x: false,
      flip_y: true,
    });
    expect(grid).toContainEqual({
      row: 1,
      col: 1,
      rot90: 0,
      flip_x: true,
      flip_y: true,
    });
  });
});

describe('GridEditor — Limit-Disabled', () => {
  it('Add-Pfeil rechts disabled, wenn (cols+1)*tileWPx > 4096', () => {
    // 1x1-Grid mit tileWPx=2500 → nächste Spalte wäre 5000 px → über 4096.
    useTilesStore.getState().setTileSize(2500, 512);
    render(<GridEditor />);
    expect(
      screen.getByRole('button', { name: /Spalte rechts/i }),
    ).toBeDisabled();
    // Reihe unten ist ok (2*512=1024 ≤ 4096).
    expect(
      screen.getByRole('button', { name: /Reihe unten/i }),
    ).not.toBeDisabled();
  });

  it('Add-Pfeil unten disabled, wenn (rows+1)*tileHPx > 4096', () => {
    useTilesStore.getState().setTileSize(512, 3000);
    render(<GridEditor />);
    expect(
      screen.getByRole('button', { name: /Reihe unten/i }),
    ).toBeDisabled();
  });
});

describe('GridEditor — Per-Cell-Toolbar', () => {
  it('Rotate-Button cyclet rot90: 0->1->2->3->0 bei quadratischer Kachel', () => {
    // Default tileWPx=tileHPx=512 → quadratisch.
    render(<GridEditor />);
    const btn = screen.getByRole('button', { name: /Zelle \(0, 0\) drehen/i });
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.rot90).toBe(1);
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.rot90).toBe(2);
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.rot90).toBe(3);
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.rot90).toBe(0);
  });

  it('Rotate cycelt nur 0<->2 bei rechteckiger Kachel', () => {
    useTilesStore.getState().setTileSize(800, 400);
    render(<GridEditor />);
    const btn = screen.getByRole('button', { name: /Zelle \(0, 0\) drehen/i });
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.rot90).toBe(2);
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.rot90).toBe(0);
  });

  it('Flip-X-Button toggelt flip_x', () => {
    render(<GridEditor />);
    const btn = screen.getByRole('button', {
      name: /Zelle \(0, 0\) horizontal spiegeln/i,
    });
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.flip_x).toBe(true);
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.flip_x).toBe(false);
  });

  it('Flip-Y-Button toggelt flip_y', () => {
    render(<GridEditor />);
    const btn = screen.getByRole('button', {
      name: /Zelle \(0, 0\) vertikal spiegeln/i,
    });
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid[0]?.flip_y).toBe(true);
  });
});

describe('GridEditor — Remove (Einzel-Zelle)', () => {
  it('Remove disabled bei einzelner Zelle (Grid darf nicht leer werden)', () => {
    render(<GridEditor />);
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) entfernen/i }),
    ).toBeDisabled();
  });

  it('Remove erlaubt bei 1x2-Grid fuer letzte Zelle', () => {
    useTilesStore.getState().addCell({
      row: 0,
      col: 1,
      rot90: 0,
      flip_x: true,
      flip_y: false,
    });
    render(<GridEditor />);
    const btn = screen.getByRole('button', {
      name: /Zelle \(0, 1\) entfernen/i,
    });
    expect(btn).not.toBeDisabled();
    fireEvent.click(btn);
    expect(useTilesStore.getState().grid.length).toBe(1);
  });

  it('jede Zelle eines 2x2-Grids ist entfernbar (kein Rechteck-Zwang mehr)', () => {
    // 2x2 über die Add-Pfeile aufbauen (Eck-Add), dann prüfen, dass auch
    // die frühere „nicht entfernbare" Zelle (0, 0) jetzt aktiv ist.
    render(<GridEditor />);
    fireEvent.click(
      screen.getByRole('button', { name: /Eck-Zelle unten-rechts/i }),
    );
    expect(useTilesStore.getState().grid.length).toBe(4);
    const btn = screen.getByRole('button', {
      name: /Zelle \(0, 0\) entfernen/i,
    });
    expect(btn).not.toBeDisabled();
    // Klick entfernt **nur** diese eine Zelle (Loch erlaubt) → 3 Zellen.
    fireEvent.click(btn);
    const grid = useTilesStore.getState().grid;
    expect(grid.length).toBe(3);
    expect(grid.find((c) => c.row === 0 && c.col === 0)).toBeUndefined();
  });

  it('eine per Edge-Add angefuegte Reihe laesst sich wieder entfernen', () => {
    // 1x1 → Reihe unten anfügen (2x1). Früher war die neue Zelle (1, 0)
    // nur als „letzte" entfernbar; jetzt direkt per 🗑 → zurück auf 1x1.
    render(<GridEditor />);
    fireEvent.click(screen.getByRole('button', { name: /Reihe unten/i }));
    expect(useTilesStore.getState().grid.length).toBe(2);
    fireEvent.click(
      screen.getByRole('button', { name: /Zelle \(1, 0\) entfernen/i }),
    );
    expect(useTilesStore.getState().grid.length).toBe(1);
    expect(useTilesStore.getState().grid[0]).toMatchObject({ row: 0, col: 0 });
  });
});

describe('GridEditor — disabled-Prop', () => {
  it('disabled=true sperrt alle Add- und Cell-Buttons', () => {
    render(<GridEditor disabled />);
    expect(
      screen.getByRole('button', { name: /Spalte rechts/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole('button', { name: /Reihe unten/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) drehen/i }),
    ).toBeDisabled();
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) Ecken füllen/i }),
    ).toBeDisabled();
  });
});

describe('GridEditor — Ecken füllen', () => {
  it('Backe-Button ist bei Identitaets-Zelle disabled (keine Voids)', () => {
    render(<GridEditor />);
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) Ecken füllen/i }),
    ).toBeDisabled();
  });

  it('Backe-Button wird nach Zoom aktiv (Voids vorhanden)', () => {
    useTilesStore.getState().updateCell(0, 0, { zoom: 2 });
    render(<GridEditor />);
    expect(
      screen.getByRole('button', { name: /Zelle \(0, 0\) Ecken füllen/i }),
    ).not.toBeDisabled();
  });

  it('zeigt das gebackene Raster (<img>) statt der CSS-Void-Zelle', () => {
    // Bake direkt in den Store legen (POST wird hier nicht ausgeführt).
    useTilesStore.getState().updateCell(0, 0, { zoom: 2 });
    useTilesStore.getState().setCellBake(0, 0, {
      cellId: 'a'.repeat(32),
      previewObjectUrl: 'blob:baked-0-0',
    });
    render(<GridEditor />);
    const img = screen.getByRole('img', {
      name: /Gefülltes Raster Zelle \(0, 0\)/i,
    });
    expect(img).toHaveAttribute('src', 'blob:baked-0-0');
  });

  it('Backe-Button traegt nach Bake die Aktiv-Markierung (erneut backbar)', () => {
    useTilesStore.getState().updateCell(0, 0, { zoom: 2 });
    useTilesStore.getState().setCellBake(0, 0, {
      cellId: 'a'.repeat(32),
      previewObjectUrl: 'blob:baked-0-0',
    });
    render(<GridEditor />);
    const btn = screen.getByRole('button', {
      name: /Zelle \(0, 0\) Ecken füllen/i,
    });
    // Nach dem Backen bleibt der Button aktiv (Re-Bake erlaubt).
    expect(btn).not.toBeDisabled();
    expect(btn.getAttribute('title')).toMatch(/gefüllt/i);
  });
});
