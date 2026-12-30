"""Tests für :mod:`backend.utils.units`."""

from __future__ import annotations

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from backend.utils.units import CM_PER_INCH, cm_to_px, px_to_cm, target_resolution

# --- Tabellen-Tests cm → px ---------------------------------------------------


# DPI-Set 72/96/150/300/600 + cm-Set 1/10/60/80/360 abgedeckt.
# Werte deterministisch über round(cm * dpi / 2.54), siehe units.py.
@pytest.mark.parametrize(
    ("cm", "dpi", "expected_px"),
    [
        (60.0, 300, 7087),
        (1.0, 300, 118),
        (10.0, 300, 1181),
        (80.0, 300, 9449),
        (360.0, 300, 42520),
        (60.0, 72, 1701),
        (60.0, 96, 2268),
        (60.0, 150, 3543),
        (60.0, 600, 14173),
        (1.0, 96, 38),
        (10.0, 600, 2362),
        (0.5, 300, 59),
    ],
)
def test_cm_to_px_table(cm: float, dpi: int, expected_px: int) -> None:
    assert cm_to_px(cm, dpi) == expected_px


def test_cm_to_px_returns_int() -> None:
    result = cm_to_px(60.0, 300)
    assert isinstance(result, int)
    assert not isinstance(result, bool)


# --- target_resolution --------------------------------------------------------


def test_target_resolution_quadratisch() -> None:
    assert target_resolution(60.0, 60.0, 300) == (7087, 7087)


def test_target_resolution_rechteckig() -> None:
    assert target_resolution(80.0, 360.0, 300) == (9449, 42520)


def test_target_resolution_unterschiedliche_dpi() -> None:
    assert target_resolution(60.0, 60.0, 72) == (1701, 1701)
    assert target_resolution(60.0, 60.0, 600) == (14173, 14173)


# --- px_to_cm -----------------------------------------------------------------


def test_px_to_cm_inverse_at_exact_inch() -> None:
    # 1 Inch = 2.54 cm, also 300 px @ 300 dpi = 2.54 cm exakt
    assert px_to_cm(300, 300) == pytest.approx(CM_PER_INCH)


def test_px_to_cm_zero_px_is_zero() -> None:
    # px = 0 ist gültig (z. B. nullte Zeile bei Iteration)
    assert px_to_cm(0, 300) == 0.0


# --- Round-Trip cm → px → cm --------------------------------------------------


@pytest.mark.parametrize("dpi", [72, 96, 150, 300, 600])
@pytest.mark.parametrize("cm", [1.0, 10.0, 60.0, 80.0, 360.0])
def test_round_trip_within_one_pixel(cm: float, dpi: int) -> None:
    """Round-Trip cm → px → cm bleibt unter einer Pixel-Quantisierung."""
    px = cm_to_px(cm, dpi)
    cm_back = px_to_cm(px, dpi)
    tolerance_cm = CM_PER_INCH / dpi
    assert abs(cm - cm_back) < tolerance_cm


# --- Negative-Tests cm_to_px --------------------------------------------------


@pytest.mark.parametrize("invalid_cm", [0.0, -0.001, -1.0, -60.0])
def test_cm_to_px_rejects_non_positive_cm(invalid_cm: float) -> None:
    with pytest.raises(ValueError, match="cm muss"):
        cm_to_px(invalid_cm, 300)


@pytest.mark.parametrize("invalid_dpi", [0, -1, -300])
def test_cm_to_px_rejects_non_positive_dpi(invalid_dpi: int) -> None:
    with pytest.raises(ValueError, match="dpi muss"):
        cm_to_px(60.0, invalid_dpi)


# --- Negative-Tests px_to_cm --------------------------------------------------


@pytest.mark.parametrize("invalid_px", [-1, -100])
def test_px_to_cm_rejects_negative_px(invalid_px: int) -> None:
    with pytest.raises(ValueError, match="px muss"):
        px_to_cm(invalid_px, 300)


@pytest.mark.parametrize("invalid_dpi", [0, -1, -300])
def test_px_to_cm_rejects_non_positive_dpi(invalid_dpi: int) -> None:
    with pytest.raises(ValueError, match="dpi muss"):
        px_to_cm(100, invalid_dpi)


# --- Negative-Tests target_resolution -----------------------------------------


def test_target_resolution_rejects_zero_cm_w() -> None:
    with pytest.raises(ValueError, match="cm muss"):
        target_resolution(0.0, 60.0, 300)


def test_target_resolution_rejects_zero_cm_h() -> None:
    with pytest.raises(ValueError, match="cm muss"):
        target_resolution(60.0, 0.0, 300)


def test_target_resolution_rejects_zero_dpi() -> None:
    with pytest.raises(ValueError, match="dpi muss"):
        target_resolution(60.0, 60.0, 0)


# --- Property-Test: Round-Trip-Toleranz ---------------------------------------


@given(
    cm=st.floats(min_value=0.01, max_value=1000.0, allow_nan=False, allow_infinity=False),
    dpi=st.integers(min_value=50, max_value=1200),
)
@settings(max_examples=300)
def test_round_trip_property(cm: float, dpi: int) -> None:
    """Für DPI ∈ [50, 1200] und cm ∈ [0.01, 1000] gilt Round-Trip ≤ 1 px."""
    px = cm_to_px(cm, dpi)
    assert px >= 0
    cm_back = px_to_cm(px, dpi)
    assert abs(cm - cm_back) < CM_PER_INCH / dpi
