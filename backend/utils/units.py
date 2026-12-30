"""Maßeinheiten-Konvertierung zwischen cm, px und dpi.

Rundungs-Strategie: Die Umrechnung cm → px verwendet ``round`` (Pythons eingebautes
Banker-Rounding, *Round half to even*). Damit ergibt 60 cm @ 300 dpi exakt 7087 px:

    round(60 × 300 / 2.54) = round(7086.6141…) = 7087

Banker-Rounding ist nur bei exakten ½-Grenzfällen unanschaulich (``round(0.5)``
liefert ``0``, nicht ``1``). Für die in der Praxis relevanten Maße ist das
ohne Auswirkung, weil Produkte ``cm × dpi / 2.54`` selten exakt auf ``…+0.5``
landen.

Round-Trip-Eigenschaft: ``|cm - px_to_cm(cm_to_px(cm, dpi), dpi)|`` bleibt
unter ``2.54 / dpi`` cm (eine Pixel-Quantisierung).
"""

from __future__ import annotations

CM_PER_INCH = 2.54


def cm_to_px(cm: float, dpi: int) -> int:
    """Wandelt Zentimeter in Pixel bei gegebener DPI um.

    Rundung über Pythons Banker-Rounding. Beispiel: 60 cm @ 300 dpi → 7087 px.

    Wirft ``ValueError`` bei ``cm <= 0`` oder ``dpi <= 0``.
    """
    if cm <= 0:
        raise ValueError(f"cm muss > 0 sein, war {cm}")
    if dpi <= 0:
        raise ValueError(f"dpi muss > 0 sein, war {dpi}")
    return round(cm * dpi / CM_PER_INCH)


def px_to_cm(px: int, dpi: int) -> float:
    """Wandelt Pixel in Zentimeter bei gegebener DPI um.

    Umkehr-Funktion zu :func:`cm_to_px`. Wegen der Rundungs-Quantisierung
    in :func:`cm_to_px` gilt
    ``|cm - px_to_cm(cm_to_px(cm, dpi), dpi)| < 2.54 / dpi`` cm.

    ``px = 0`` ist erlaubt (Edge-Case bei Iteration über Bildkanten).
    Wirft ``ValueError`` bei ``px < 0`` oder ``dpi <= 0``.
    """
    if px < 0:
        raise ValueError(f"px muss >= 0 sein, war {px}")
    if dpi <= 0:
        raise ValueError(f"dpi muss > 0 sein, war {dpi}")
    return px * CM_PER_INCH / dpi


def target_resolution(cm_w: float, cm_h: float, dpi: int) -> tuple[int, int]:
    """Bequemer Wrapper für Breite und Höhe in Pixel.

    Beispiel: ``target_resolution(60.0, 60.0, 300)`` → ``(7087, 7087)``.

    Validierung wird an :func:`cm_to_px` delegiert; entsprechend wirft die
    Funktion ``ValueError`` bei ``cm_w <= 0``, ``cm_h <= 0`` oder ``dpi <= 0``.
    """
    return cm_to_px(cm_w, dpi), cm_to_px(cm_h, dpi)
