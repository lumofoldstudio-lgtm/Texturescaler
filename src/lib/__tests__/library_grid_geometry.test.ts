// Tests für die Window-of-N-Geometrie.

import { describe, expect, it } from 'vitest';

import {
  computeVisibleWindow,
  type GridViewport,
  VIRTUALIZATION_THRESHOLD,
} from '../library_grid_geometry';

function makeViewport(overrides: Partial<GridViewport> = {}): GridViewport {
  return {
    scrollTop: 0,
    height: 800,
    columnCount: 4,
    rowHeight: 208,
    totalEntries: 100,
    ...overrides,
  };
}

describe('computeVisibleWindow', () => {
  it('leerer Grid → leeres Fenster', () => {
    const result = computeVisibleWindow(makeViewport({ totalEntries: 0 }), 2);
    expect(result).toEqual({
      firstIndex: 0,
      lastIndex: -1,
      paddingTop: 0,
      totalHeight: 0,
    });
  });

  it('scrollTop=0 + kleines Grid → Fenster startet bei 0', () => {
    const result = computeVisibleWindow(
      makeViewport({ scrollTop: 0, totalEntries: 20 }),
      2,
    );
    expect(result.firstIndex).toBe(0);
    expect(result.paddingTop).toBe(0);
    // 20 Einträge bei 4 Spalten = 5 Reihen, alle sichtbar (Viewport
    // 800 px bei rowHeight 208 = ~3.8 Reihen + overscan 2).
    expect(result.lastIndex).toBe(19);
  });

  it('scrolltop mittendrin → firstIndex springt entsprechend, paddingTop ist Vielfaches von rowHeight', () => {
    const result = computeVisibleWindow(
      makeViewport({ scrollTop: 1500 }),
      2,
    );
    // floor(1500 / 208) = 7. - overscan 2 = 5. firstRow = 5.
    expect(result.firstIndex).toBe(5 * 4);
    expect(result.paddingTop).toBe(5 * 208);
  });

  it('totalHeight = rowCount * rowHeight', () => {
    const result = computeVisibleWindow(makeViewport(), 2);
    // 100 Einträge bei 4 Spalten = 25 Reihen.
    expect(result.totalHeight).toBe(25 * 208);
  });

  it('overscan vergroessert das Fenster symmetrisch', () => {
    const small = computeVisibleWindow(
      makeViewport({ scrollTop: 1500 }),
      0,
    );
    const big = computeVisibleWindow(
      makeViewport({ scrollTop: 1500 }),
      2,
    );
    expect(big.firstIndex).toBeLessThanOrEqual(small.firstIndex);
    expect(big.lastIndex).toBeGreaterThanOrEqual(small.lastIndex);
  });

  it('Scroll am Ende clampt lastIndex auf totalEntries - 1', () => {
    const result = computeVisibleWindow(
      makeViewport({
        scrollTop: 25 * 208 - 100,
        height: 200,
        totalEntries: 100,
      }),
      2,
    );
    expect(result.lastIndex).toBe(99);
  });
});

describe('VIRTUALIZATION_THRESHOLD', () => {
  it('ist auf 200 gesetzt', () => {
    expect(VIRTUALIZATION_THRESHOLD).toBe(200);
  });
});
