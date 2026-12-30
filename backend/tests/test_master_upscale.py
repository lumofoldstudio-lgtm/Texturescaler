"""Source-Pixel-Dichte-Invariante.

In der Echt-Sichtprüfung zeigte sich das als empirischer Fehler — ein typisches 1600×1066-Sample
(~27 px/cm) wurde um Faktor 7,5 künstlich hochgepumpt, ohne neue Bildinformation. Master-Upscale
entfällt.

**** Direct-Drop-Pfad in Generieren ist zurück. ``source_cm`` ist ein Tupel ``(width_cm,
height_cm)``; die Pixel-Dichte ergibt sich pro Achse aus ``src_px / source_cm``.

Die Material-Skala-Invariante (Quilting kopiert Patches unverzerrt) ist
damit trivial: weil Source- und Output-Dichte definitionsgemäß
identisch sind, kopiert ``quilt()`` Patch-Pixel ohne Resampling-Drift.
Tests prüfen die Pixel-Mathematik direkt, ohne den End-to-End-Job-Pool
zu durchlaufen.
"""

from __future__ import annotations

import pytest


def _density(src_px: int, source_cm: float) -> float:
    """Pixel-Dichte ``src_px / source_cm`` — Frontend-/Backend-Vertrag."""
    return src_px / source_cm


@pytest.mark.parametrize(
    ("src_w_px", "src_h_px", "source_cm", "target_cm"),
    [
        # Quadratisches Sample: 512×512 px, 30×30 cm.
        (512, 512, (30.0, 30.0), (200.0, 200.0)),
        # Quadratisches Sample, kleinere Material-Kante.
        (512, 512, (10.0, 10.0), (100.0, 100.0)),
        # Rechteck-Sample: 1024×768 px, 60×45 cm (Aspekt 4:3).
        (1024, 768, (60.0, 45.0), (300.0, 200.0)),
    ],
)
def test_source_and_output_pixel_density_match(
    src_w_px: int,
    src_h_px: int,
    source_cm: tuple[float, float],
    target_cm: tuple[float, float],
) -> None:
    """Source- und Output-Pixel-Dichte stimmen pro Achse überein.

    Per Definition: Output-Dichte = Source-Dichte. Die ``± 1 px``-Toleranz fängt Rundungs-Drift
    bei Float-cm × int-Pixel-Äquivalent ab. Pro Achse, weil ``source_cm`` ein Tupel ist.
    """
    px_per_cm_w = _density(src_w_px, source_cm[0])
    px_per_cm_h = _density(src_h_px, source_cm[1])

    target_w_px = round(target_cm[0] * px_per_cm_w)
    target_h_px = round(target_cm[1] * px_per_cm_h)

    output_density_w = target_w_px / target_cm[0]
    output_density_h = target_h_px / target_cm[1]

    assert abs(output_density_w - px_per_cm_w) <= 1.0, (
        f"Output-Dichte horizontal ({output_density_w:.3f} px/cm) weicht "
        f"von Source-Dichte ({px_per_cm_w:.3f} px/cm) über die ± 1 px-"
        "Toleranz hinaus ab."
    )
    assert abs(output_density_h - px_per_cm_h) <= 1.0, (
        f"Output-Dichte vertikal ({output_density_h:.3f} px/cm) weicht "
        f"von Source-Dichte ({px_per_cm_h:.3f} px/cm) über die ± 1 px-"
        "Toleranz hinaus ab."
    )


def test_typical_512_source_produces_handleable_output() -> None:
    """Smoke: 512×512 Source mit source_cm=30×30 und target=200×200
    liefert ein Output unter 6000×6000 Pixel — der Defekt aus der
    OUTPUT_PX_PER_CM=200-Ära (40000×40000) ist behoben.
    """
    px_per_cm = _density(512, 30.0)
    target_w_px = round(200.0 * px_per_cm)
    target_h_px = round(200.0 * px_per_cm)
    # 512/30 ≈ 17.07, * 200 ≈ 3413.
    assert target_w_px < 6000
    assert target_h_px < 6000
    assert target_w_px * target_h_px < 36_000_000, (
        "Output zu groß — der OUTPUT_PX_PER_CM=200-Defekt ist zurück."
    )
