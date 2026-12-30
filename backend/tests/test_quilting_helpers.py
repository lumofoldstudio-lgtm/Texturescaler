"""Tests für :func:`backend.core.quilting.default_patch_px`.

Tabellen-Tests für die DPI→Pixel-Heuristik plus Negativ-Tests für die Eingabe-Validierung.
Konsistent zur Rundungsstrategie in :func:`backend.utils.units.cm_to_px`.
"""

from __future__ import annotations

import pytest

from backend.core.quilting import default_patch_px

# --- Tabellen-Tests -----------------------------------------------------------


# Werte deterministisch über round(patch_cm * dpi / 2.54).
# 6 cm × 300 dpi / 2.54 = 708.66… → 709 ; 6 cm × 600 dpi / 2.54 = 1417.32… → 1417
@pytest.mark.parametrize(
    ("dpi", "expected_px"),
    [
        (72, 170),
        (96, 227),
        (150, 354),
        (300, 709),
        (600, 1417),
        (1200, 2835),
    ],
)
def test_default_patch_px_table(dpi: int, expected_px: int) -> None:
    assert default_patch_px(dpi) == expected_px


def test_default_patch_px_returns_int() -> None:
    result = default_patch_px(300)
    assert isinstance(result, int)
    assert not isinstance(result, bool)


# --- patch_cm-Override --------------------------------------------------------


@pytest.mark.parametrize(
    ("dpi", "patch_cm", "expected_px"),
    [
        # 4 cm × 300 dpi / 2.54 = 472.44… → 472
        (300, 4.0, 472),
        # 8 cm × 300 dpi / 2.54 = 944.88… → 945
        (300, 8.0, 945),
        # 1 cm × 300 dpi / 2.54 = 118.11… → 118 (deckt sich mit cm_to_px(1, 300))
        (300, 1.0, 118),
    ],
)
def test_default_patch_px_with_patch_cm_override(
    dpi: int, patch_cm: float, expected_px: int
) -> None:
    assert default_patch_px(dpi, patch_cm=patch_cm) == expected_px


# --- Negativ-Tests ------------------------------------------------------------


@pytest.mark.parametrize("invalid_dpi", [0, -1, -300])
def test_default_patch_px_rejects_non_positive_dpi(invalid_dpi: int) -> None:
    with pytest.raises(ValueError, match="dpi muss"):
        default_patch_px(invalid_dpi)


@pytest.mark.parametrize("invalid_patch_cm", [0.0, -0.001, -6.0])
def test_default_patch_px_rejects_non_positive_patch_cm(invalid_patch_cm: float) -> None:
    with pytest.raises(ValueError, match="patch_cm muss"):
        default_patch_px(300, patch_cm=invalid_patch_cm)
