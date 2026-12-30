// Pure-Tests für ``snapEdgeDelta``.

import { describe, expect, it } from 'vitest';

import { EDGE_SNAP_PX, snapEdgeDelta } from '../edge_snap';

describe('snapEdgeDelta', () => {
  it('weit weg von der Foto-Kante → rawDelta unveraendert', () => {
    // startEdge=100, photoEdge=400. rawDelta=50 → projizierte 150,
    // 250 px von der Foto-Kante entfernt → kein Snap.
    expect(snapEdgeDelta(50, 100, 400)).toBe(50);
  });

  it('innerhalb des Snap-Radius → effektives Delta zieht auf Foto-Kante', () => {
    // startEdge=100, photoEdge=400. rawDelta=298 → projizierte 398,
    // 2 px von Foto-Kante entfernt → Snap auf 400 → effektives Delta 300.
    expect(snapEdgeDelta(298, 100, 400)).toBe(300);
  });

  it('genau auf Snap-Radius-Grenze → noch Snap (inklusiv)', () => {
    expect(snapEdgeDelta(100 + EDGE_SNAP_PX, 0, 100)).toBe(100);
    expect(snapEdgeDelta(100 - EDGE_SNAP_PX, 0, 100)).toBe(100);
  });

  it('knapp jenseits Snap-Radius → rawDelta unveraendert (User „durchbricht")', () => {
    // photoEdge=100, startEdge=0, rawDelta = 100 + SNAP_PX + 1 → projizierte
    // liegt 13 px hinter Foto-Kante → kein Snap mehr.
    const past = 100 + EDGE_SNAP_PX + 1;
    expect(snapEdgeDelta(past, 0, 100)).toBe(past);
  });

  it('negatives Delta (Kante wird kleiner) snappt ebenfalls', () => {
    // startEdge=300, photoEdge=200. rawDelta=-95 → projizierte 205,
    // 5 px von Foto-Kante → Snap → Delta -100.
    expect(snapEdgeDelta(-95, 300, 200)).toBe(-100);
  });

  it('benutzerdefinierter Snap-Radius wird respektiert', () => {
    // Mit snapPx=5: rawDelta=298 → 2 px Abstand → Snap.
    expect(snapEdgeDelta(298, 100, 400, 5)).toBe(300);
    // rawDelta=290 → 10 px Abstand → kein Snap (> 5).
    expect(snapEdgeDelta(290, 100, 400, 5)).toBe(290);
  });
});
