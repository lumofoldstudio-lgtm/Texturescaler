"""Tests für :func:`backend.core.fingerprints.compute_fingerprint` (Voll-Pfad).

Ist :func:`compute_fingerprint` kein Stub mehr — der GLCM-Anteil muss für nicht-konstante Bilder
echt besetzt sein und der JSON-Round-Trip muss inklusive der echten GLCM-Floats verlustfrei laufen.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from backend.core.fingerprints import (
    Fingerprint,
    compute_fingerprint,
)
from backend.tests._fingerprint_sample_generators import SAMPLE_NAMES
from backend.utils.image_io import load_image

FIXTURES = Path(__file__).parent / "fixtures" / "fingerprint_samples"


@pytest.mark.parametrize("name", SAMPLE_NAMES)
def test_compute_fingerprint_glcm_is_non_trivial(name: str) -> None:
    """Auf nicht-konstantem Bild darf der ``glcm``-Anteil nicht der Stub sein."""
    image = load_image(FIXTURES / f"{name}.png")
    fp = compute_fingerprint(image)
    assert fp.glcm != (0.0, 0.0, 0.0, 0.0)


def test_compute_fingerprint_returns_fingerprint_with_default_schema() -> None:
    image = load_image(FIXTURES / "marble_a.png")
    fp = compute_fingerprint(image)
    assert isinstance(fp, Fingerprint)
    assert fp.schema_version == 1


def test_compute_fingerprint_is_deterministic() -> None:
    image = load_image(FIXTURES / "wood_a.png")
    assert compute_fingerprint(image) == compute_fingerprint(image)


def test_compute_fingerprint_round_trip_with_glcm() -> None:
    """JSON-Round-Trip auf voll besetztem Fingerprint, inkl. echter GLCM-Werte."""
    image = load_image(FIXTURES / "marble_b.png")
    fp = compute_fingerprint(image)
    assert Fingerprint.from_dict(fp.to_dict()) == fp


def test_compute_fingerprint_phash_is_64bit_int() -> None:
    image = load_image(FIXTURES / "wood_b.png")
    fp = compute_fingerprint(image)
    assert isinstance(fp.phash, int)
    assert 0 <= fp.phash < 2**64


def test_compute_fingerprint_glcm_in_documented_ranges() -> None:
    rng = np.random.default_rng(20260510)
    image = rng.integers(0, 256, size=(128, 128, 3), dtype=np.uint8)
    contrast, energy, homogeneity, correlation = compute_fingerprint(image).glcm
    assert 0.0 <= contrast <= 5000.0
    assert 0.0 <= energy <= 1.0
    assert 0.0 <= homogeneity <= 1.0
    assert -1.0 <= correlation <= 1.0
