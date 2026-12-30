"""Tests für :func:`backend.core.fingerprints.glcm_features` / ``glcm_distance``.

Strategie: keine Hash-Goldens — ``skimage`` ist nicht zwingend bit-stabil über Versions-Bumps
(``correlation`` auf Solid-Color liefert in 0.22 NaN, in 0.26 1.0). Wir prüfen Sanity-Properties:
Wertebereiche, Determinismus, qualitative Monotonie (Solid vs. Checkerboard) und Validierung.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from backend.core.fingerprints import (
    FingerprintError,
    glcm_distance,
    glcm_features,
)
from backend.tests._fingerprint_sample_generators import SAMPLE_NAMES
from backend.utils.image_io import load_image

FIXTURES = Path(__file__).parent / "fixtures" / "fingerprint_samples"


# --- Hilfen --------------------------------------------------------------------


def _solid(value: int = 128, size: int = 64) -> np.ndarray:
    return np.full((size, size, 3), value, dtype=np.uint8)


def _checkerboard(size: int = 64, cell: int = 1) -> np.ndarray:
    """1-px-Checker als Default: maximaler Pair-Kontrast bei distance=1.

    Bei größeren Cells liegen die meisten Nachbar-Paare innerhalb derselben
    Zelle (hohe Homogenität) — das Signal verwässert qualitativ. Die
    1-px-Variante ist die schärfste Anti-Solid-Probe.
    """
    yy, xx = np.indices((size, size))
    field = ((yy // cell) + (xx // cell)) % 2
    gray = (field * 255).astype(np.uint8)
    return np.stack([gray, gray, gray], axis=-1)


# --- Validierung ---------------------------------------------------------------


def test_glcm_features_validates_dtype() -> None:
    bad = np.zeros((32, 32, 3), dtype=np.float32)
    with pytest.raises(FingerprintError, match="uint8"):
        glcm_features(bad)


def test_glcm_features_validates_shape() -> None:
    bad = np.zeros((32, 32), dtype=np.uint8)
    with pytest.raises(FingerprintError, match=r"\(H, W, 3\)"):
        glcm_features(bad)


def test_glcm_features_validates_type() -> None:
    with pytest.raises(FingerprintError, match="np.ndarray"):
        glcm_features("not an array")  # type: ignore[arg-type]


# --- Solid-Color (NaN-Edge-Case + Wertebereich) -------------------------------


def test_solid_color_contrast_is_zero() -> None:
    contrast, _energy, _hom, _corr = glcm_features(_solid())
    assert contrast == pytest.approx(0.0, abs=1e-9)


def test_solid_color_energy_is_one() -> None:
    _contrast, energy, _hom, _corr = glcm_features(_solid())
    assert energy == pytest.approx(1.0, abs=1e-9)


def test_solid_color_homogeneity_is_one() -> None:
    _contrast, _energy, hom, _corr = glcm_features(_solid())
    assert hom == pytest.approx(1.0, abs=1e-9)


def test_solid_color_correlation_is_finite() -> None:
    """``correlation`` auf konstanten Patches: skimage 0.22 → NaN, 0.26 → 1.0.

    Wichtig ist nur, dass unser ``nan_to_num``-Pfad keinen NaN durchlässt; der konkrete Wert ist
    Versions-abhängig (keine Hash-Goldens).
    """
    _c, _e, _h, corr = glcm_features(_solid())
    assert np.isfinite(corr)
    assert -1.0 <= corr <= 1.0


# --- Checkerboard vs. Solid: qualitative Monotonie -----------------------------


def test_checkerboard_has_higher_contrast_than_solid() -> None:
    solid_contrast = glcm_features(_solid())[0]
    check_contrast = glcm_features(_checkerboard())[0]
    assert check_contrast > solid_contrast + 1.0
    # "deutlich höher" — auf 5-bit-reduziertem 64²-Checkerboard liegt contrast typisch im hohen
    # dreistelligen Bereich, also weit > Solid.
    assert check_contrast > 100.0


def test_checkerboard_has_lower_homogeneity_than_solid() -> None:
    """``homogeneity`` fällt vom Solid-Maximum 1.0 auf die Hälfte oder weniger.

    Auf einem 1-px-Checker sind alle Distance-1-Paare zwischen 0 und Max-
    Level → ``homogeneity`` läuft formelbedingt gegen ~0.5 (jeder zweite
    Beitrag ist ``1/(1+|i-j|²)`` mit großer Differenz). Wir prüfen
    qualitative Halbierung, kein versionsfester Exakt-Wert.
    """
    solid_hom = glcm_features(_solid())[2]
    check_hom = glcm_features(_checkerboard())[2]
    assert check_hom <= solid_hom - 0.3


# --- Wertebereich auf realen Samples ------------------------------------------


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_value_ranges_on_samples(name: str) -> None:
    image = load_image(FIXTURES / f"{name}.png")
    contrast, energy, homogeneity, correlation = glcm_features(image)
    assert 0.0 <= contrast <= 5000.0
    assert 0.0 <= energy <= 1.0
    assert 0.0 <= homogeneity <= 1.0
    assert -1.0 <= correlation <= 1.0


# --- Determinismus ------------------------------------------------------------


def test_glcm_features_is_deterministic() -> None:
    image = load_image(FIXTURES / "marble_a.png")
    assert glcm_features(image) == glcm_features(image)


# --- glcm_distance ------------------------------------------------------------


def test_glcm_self_distance_is_zero() -> None:
    image = load_image(FIXTURES / "marble_a.png")
    features = glcm_features(image)
    assert glcm_distance(features, features) == pytest.approx(0.0, abs=1e-9)


def test_glcm_distance_solid_vs_checker_is_significant() -> None:
    """Solid → Checkerboard: contrast-Achse alleine schiebt das deutlich > 0.5.

    Die contrast-Achse ist auf ``[0, 5000]`` normiert; ein 5-bit-Checker
    liegt in der GLCM bei ~hunderten contrast → normiert ein nicht-trivialer
    Bruchteil. Plus die homogeneity-Achse kippt auf nahe 0. Reicht für
    ``> 0.5`` Euclid-Distanz auf vier ``[0, 1]``-Achsen.
    """
    solid = glcm_features(_solid())
    check = glcm_features(_checkerboard())
    assert glcm_distance(solid, check) > 0.5


def test_glcm_distance_clips_out_of_range_values() -> None:
    """Werte außerhalb des Referenz-Bereichs werden geclippt, kein Crash."""
    far_high = (10_000.0, 5.0, 5.0, 5.0)
    far_low = (-1.0, -5.0, -5.0, -5.0)
    # Beide werden auf die Range-Grenzen geclippt; Distanz bleibt endlich.
    d = glcm_distance(far_high, far_low)
    assert np.isfinite(d)
    # Maximaler Euclid auf vier ``[0, 1]``-Achsen ist 2.0.
    assert 0.0 <= d <= 2.0


def test_glcm_distance_validates_tuple_length() -> None:
    with pytest.raises(FingerprintError, match="4-Tupel"):
        glcm_distance((0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0))
    with pytest.raises(FingerprintError, match="4-Tupel"):
        glcm_distance((0.0, 0.0, 0.0, 0.0), (0.0, 0.0, 0.0, 0.0, 0.0))
