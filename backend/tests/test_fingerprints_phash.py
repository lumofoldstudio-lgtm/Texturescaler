"""Tests für :func:`backend.core.fingerprints.phash` und :func:`phash_distance`.

Strategie: keine Hash-Goldens — ``imagehash`` ist nicht zwingend bit-stabil über Versions-Bumps.
Stattdessen Sanity-Properties: Wertebereich, Determinismus, Selbst-Distanz, Inversion (große
Distanz), Lateral-Shift (kleine Distanz).
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.fingerprints import (
    PHASH_HASH_SIZE,
    FingerprintError,
    phash,
    phash_distance,
)


@pytest.fixture
def random_image() -> np.ndarray:
    """Deterministisches uint8-RGB-Bild (256² für realistische DCT-Eingabe)."""
    rng = np.random.default_rng(seed=20260510)
    return rng.integers(0, 256, size=(256, 256, 3), dtype=np.uint8)


# --- phash ---------------------------------------------------------------------


def test_phash_returns_nonneg_64bit_int(random_image: np.ndarray) -> None:
    h = phash(random_image)
    assert isinstance(h, int)
    assert h >= 0
    # Default hash_size=8 → 64-bit-Hash.
    assert h < 2 ** (PHASH_HASH_SIZE * PHASH_HASH_SIZE)


def test_phash_is_deterministic(random_image: np.ndarray) -> None:
    assert phash(random_image) == phash(random_image)


def test_phash_validates_dtype() -> None:
    bad = np.zeros((32, 32, 3), dtype=np.float32)
    with pytest.raises(FingerprintError, match="uint8"):
        phash(bad)


def test_phash_validates_shape() -> None:
    bad = np.zeros((32, 32), dtype=np.uint8)  # Grayscale, nicht (H, W, 3).
    with pytest.raises(FingerprintError, match=r"\(H, W, 3\)"):
        phash(bad)


def test_phash_validates_type() -> None:
    with pytest.raises(FingerprintError, match="np.ndarray"):
        phash("not an array")  # type: ignore[arg-type]


# --- phash_distance ------------------------------------------------------------


def test_self_distance_is_zero(random_image: np.ndarray) -> None:
    h = phash(random_image)
    assert phash_distance(h, h) == 0


def test_distance_is_in_valid_range(random_image: np.ndarray) -> None:
    rng = np.random.default_rng(seed=999)
    other = rng.integers(0, 256, size=(256, 256, 3), dtype=np.uint8)
    d = phash_distance(phash(random_image), phash(other))
    assert 0 <= d <= PHASH_HASH_SIZE * PHASH_HASH_SIZE


def test_inversion_yields_large_distance(random_image: np.ndarray) -> None:
    """Invertiertes Bild → mehr als die Hälfte der Bits unterschiedlich."""
    inverted = (255 - random_image).astype(np.uint8)
    d = phash_distance(phash(random_image), phash(inverted))
    assert d > 32, f"erwartete > 32 für Inversion, war {d}"


def test_lateral_shift_yields_small_distance(random_image: np.ndarray) -> None:
    """1-px-Shift → kleine, aber meist positive Distanz (< 16, also < ¼ max).

    pHash ist nicht translations-invariant; benachbarte Verschiebungen sollen aber ähnlich bleiben.
    """
    shifted = np.roll(random_image, shift=1, axis=1)
    d = phash_distance(phash(random_image), phash(shifted))
    assert d < 16, f"erwartete < 16 für 1-px-Shift, war {d}"
