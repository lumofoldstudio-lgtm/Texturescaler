// Window-of-N-Berechnung für das virtualisierte Thumbnail-Grid.
//
// Die Funktion ist pur und numerisch — sie macht keine DOM-Reads. Der UI-Layer
// (``ThumbnailGrid.tsx``) liest den ``scrollTop`` aus dem Container-Element und ruft uns mit den
// gemessenen Werten.
//
// Import-Regel: ``lib → lib``.

export interface GridViewport {
  /** Sichtbare Scroll-Position im virtuellen Container (px). */
  scrollTop: number;
  /** Höhe des Viewport-Fensters (px). */
  height: number;
  /** Anzahl Kacheln pro Reihe (≥ 1). */
  columnCount: number;
  /** Höhe einer Reihe in Pixeln (≥ 1). Inkl. Vertical-Gap. */
  rowHeight: number;
  /** Gesamtanzahl Library-Einträge (≥ 0). */
  totalEntries: number;
}

export interface VisibleWindow {
  /** Index des ersten zu rendernden Eintrags (inklusive). */
  firstIndex: number;
  /** Index des letzten zu rendernden Eintrags (inklusive). */
  lastIndex: number;
  /** ``transform: translateY(...)``-Offset des Render-Containers (px). */
  paddingTop: number;
  /** Gesamthöhe des virtuellen Containers (px) — für Scrollbar-
   * Geometrie. */
  totalHeight: number;
}

/** Schwelle, unterhalb der das Grid ungvirtualisiert rendert. Hat zwei Effekte: kleinere
 * Kataloge sparen sich die Sentinel-DOM-Akrobatik, und der Test für „Grid mit 100 Einträgen
 * rendert alle" trifft die Bypass-Logik. */
export const VIRTUALIZATION_THRESHOLD = 200;

/** Berechnet das ``[firstIndex, lastIndex]``-Fenster für die
 * Virtualisierung.
 *
 * Algorithmus:
 *
 * 1. ``rowCount = ceil(totalEntries / columnCount)``.
 * 2. ``totalHeight = rowCount * rowHeight``.
 * 3. ``firstRow = max(0, floor(scrollTop / rowHeight) - overscan)``.
 * 4. ``lastRow  = min(rowCount - 1, ceil((scrollTop + height) /
 *    rowHeight) + overscan)``.
 * 5. ``firstIndex = firstRow * columnCount``.
 * 6. ``lastIndex  = min(totalEntries - 1, (lastRow + 1) * columnCount -
 *    1)``.
 *
 * Bei leerem Grid (``totalEntries === 0``) liefert die Funktion
 * ``firstIndex=0``, ``lastIndex=-1`` — der UI-Layer rendert dann nichts.
 *
 * Unter der :data:`VIRTUALIZATION_THRESHOLD` rendert das Grid alles
 * auf einmal — Aufrufer-Konvention, nicht hier durchgesetzt. */
export function computeVisibleWindow(
  viewport: GridViewport,
  overscanRows: number,
): VisibleWindow {
  const { scrollTop, height, columnCount, rowHeight, totalEntries } = viewport;
  if (totalEntries <= 0 || columnCount <= 0 || rowHeight <= 0) {
    return { firstIndex: 0, lastIndex: -1, paddingTop: 0, totalHeight: 0 };
  }

  const rowCount = Math.ceil(totalEntries / columnCount);
  const totalHeight = rowCount * rowHeight;

  const visibleFirstRow = Math.max(0, Math.floor(scrollTop / rowHeight) - overscanRows);
  const visibleLastRow = Math.min(
    rowCount - 1,
    Math.ceil((scrollTop + height) / rowHeight) + overscanRows,
  );

  const firstIndex = visibleFirstRow * columnCount;
  const lastIndex = Math.min(totalEntries - 1, (visibleLastRow + 1) * columnCount - 1);
  const paddingTop = visibleFirstRow * rowHeight;

  return { firstIndex, lastIndex, paddingTop, totalHeight };
}
