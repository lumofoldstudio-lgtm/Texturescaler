// Pure-Helfer für das Edge-Snapping beim Crop-Frame-Resize.
//
// Wird von allen drei Crop-Canvas-Modulen (Composer / Tiles / TilesQ)
// gerufen, damit der Drag der orangen Kante an die Foto-Kante „magnetisch"
// einrastet. Der Helfer lebt in der Leaf-Schicht (``lib``), damit die
// UI-Schichten ihn ohne Boundary-Verstoss importieren können und die
// Mathematik an genau einer Stelle testbar ist.
//
// Import-Regel: ``lib → lib``.

/** Snap-Radius in CSS-Pixeln. Bewusst großzügig (12 px ~ ein guter
 * Daumenfingerbreit-Bereich auf modernen Mausgeschwindigkeiten), damit
 * der User die Foto-Kante leicht treffen kann, aber durch weiterziehen
 * jenseits des Radius problemlos darüber hinaus kommt. */
export const EDGE_SNAP_PX = 12;

/** Korrigiert das rohe Maus-Delta, sodass die gezogene Crop-Frame-Kante
 * an die Foto-Kante einrastet, wenn sie sich ihr bis auf ``snapPx`` nähert.
 *
 * - ``rawDelta``: ``dx`` (bzw. ``dy``) zwischen ``startMouse{X,Y}`` und
 *   aktuellem ``event.client{X,Y}``.
 * - ``startEdgeScreenPos``: Bildschirm-Position (CSS-Pixel) der gezogenen
 *   Crop-Frame-Kante zum Drag-Start.
 * - ``photoEdgeScreenPos``: Bildschirm-Position der korrespondierenden
 *   Foto-Kante (Sample-Top-Left + sample.{w,h} * zoom).
 *
 * Rückgabe: das *effektive* Delta. Solange die projizierte Edge-Position
 * (``startEdgeScreenPos + rawDelta``) innerhalb ``snapPx`` der Foto-Kante
 * liegt, wird das Delta so korrigiert, dass die Kante exakt auf der Foto-
 * Kante landet. Außerhalb dieser Zone wird ``rawDelta`` durchgereicht —
 * der User kann also durch Weiterziehen problemlos die Foto-Kante
 * überschreiten. */
export function snapEdgeDelta(
  rawDelta: number,
  startEdgeScreenPos: number,
  photoEdgeScreenPos: number,
  snapPx: number = EDGE_SNAP_PX,
): number {
  const projected = startEdgeScreenPos + rawDelta;
  if (Math.abs(projected - photoEdgeScreenPos) <= snapPx) {
    return photoEdgeScreenPos - startEdgeScreenPos;
  }
  return rawDelta;
}
