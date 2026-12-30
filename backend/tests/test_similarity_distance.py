"""Distanz- und Score-Properties für :mod:`backend.core.similarity`.

Bit-stabile Properties ohne Hash-Goldens: Self-Distance, Symmetrie, Range, Score-Mapping-Endpunkte,
Float-Rand-Clipping und Gewichts-Validation/Extreme. Die qualitative Ranking-Prüfung liegt in
``test_similarity_ranking.py``, die ``top_n``-API in ``test_similarity_top_n.py``.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.core.fingerprints import (
    Fingerprint,
    compute_fingerprint,
    glcm_distance,
    phash_distance,
)
from backend.core.similarity import (
    SimilarityError,
    combined_distance,
    score_from_distance,
)
from backend.tests._fingerprint_sample_generators import SAMPLE_NAMES
from backend.utils.image_io import load_image

FIXTURES = Path(__file__).parent / "fixtures" / "fingerprint_samples"


@pytest.fixture(scope="module")
def fingerprints() -> dict[str, Fingerprint]:
    """Lädt die vier Samples einmalig pro Modul-Lauf."""
    return {
        name: compute_fingerprint(load_image(FIXTURES / f"{name}.png")) for name in SAMPLE_NAMES
    }


# --- Self-Distance + Symmetrie + Range ---------------------------------------


def test_combined_distance_self_is_zero(fingerprints: dict[str, Fingerprint]) -> None:
    """Identische Fingerprints → exakt 0.0."""
    fp = fingerprints["marble_a"]
    assert combined_distance(fp, fp) == 0.0


def test_combined_distance_symmetric(fingerprints: dict[str, Fingerprint]) -> None:
    """``combined_distance(a, b) == combined_distance(b, a)`` für alle vier Samples."""
    fps = [fingerprints[name] for name in SAMPLE_NAMES]
    for a in fps:
        for b in fps:
            assert combined_distance(a, b) == combined_distance(b, a)


def test_combined_distance_range_in_unit_interval(
    fingerprints: dict[str, Fingerprint],
) -> None:
    """Alle Kreuz-Distanzen liegen in ``[0, 1]``."""
    fps = [fingerprints[name] for name in SAMPLE_NAMES]
    for a in fps:
        for b in fps:
            distance = combined_distance(a, b)
            assert 0.0 <= distance <= 1.0


# --- Score-Mapping-Endpunkte + Clipping --------------------------------------


def test_score_from_distance_endpoints() -> None:
    """Distanz 0 → 100, Distanz 1 → 0, Distanz 0.5 → 50."""
    assert score_from_distance(0.0) == 100.0
    assert score_from_distance(1.0) == 0.0
    assert score_from_distance(0.5) == 50.0


def test_score_from_distance_clips_float_noise() -> None:
    """Float-Rauschen am Rand wird auf [0, 1] geclippt."""
    assert score_from_distance(-1e-12) == 100.0
    assert score_from_distance(1.0 + 1e-12) == 0.0


def test_score_from_distance_rejects_real_violations() -> None:
    """Echte Out-of-Range-Werte hebt :class:`SimilarityError`."""
    with pytest.raises(SimilarityError):
        score_from_distance(-0.5)
    with pytest.raises(SimilarityError):
        score_from_distance(1.5)


# --- Gewichts-Validation ------------------------------------------------------


def test_combined_distance_rejects_weights_not_summing_to_one(
    fingerprints: dict[str, Fingerprint],
) -> None:
    """Gewichte mit Summe ≠ 1 hebt :class:`SimilarityError`."""
    fp_a = fingerprints["marble_a"]
    fp_b = fingerprints["marble_b"]
    with pytest.raises(SimilarityError):
        combined_distance(fp_a, fp_b, weights=(0.7, 0.7))


def test_combined_distance_rejects_negative_weights(
    fingerprints: dict[str, Fingerprint],
) -> None:
    """Negative Einträge hebt :class:`SimilarityError`."""
    fp_a = fingerprints["marble_a"]
    fp_b = fingerprints["marble_b"]
    with pytest.raises(SimilarityError):
        combined_distance(fp_a, fp_b, weights=(-0.1, 1.1))


def test_combined_distance_rejects_wrong_arity(
    fingerprints: dict[str, Fingerprint],
) -> None:
    """3-Tupel statt 2-Tupel hebt :class:`SimilarityError`."""
    fp_a = fingerprints["marble_a"]
    fp_b = fingerprints["marble_b"]
    with pytest.raises(SimilarityError):
        combined_distance(fp_a, fp_b, weights=(0.3, 0.3, 0.4))  # type: ignore[arg-type]


# --- Gewichts-Extreme reproduzieren reine Bausteine --------------------------


def test_weights_pure_phash_reproduces_phash_norm(
    fingerprints: dict[str, Fingerprint],
) -> None:
    """``weights=(1.0, 0.0)`` reduziert auf reine pHash-Distanz / 64."""
    fp_a = fingerprints["marble_a"]
    fp_b = fingerprints["wood_a"]
    expected = phash_distance(fp_a.phash, fp_b.phash) / 64.0
    assert combined_distance(fp_a, fp_b, weights=(1.0, 0.0)) == pytest.approx(expected)


def test_weights_pure_glcm_reproduces_glcm_norm(
    fingerprints: dict[str, Fingerprint],
) -> None:
    """``weights=(0.0, 1.0)`` reduziert auf reine GLCM-Distanz / sqrt(4)."""
    fp_a = fingerprints["marble_a"]
    fp_b = fingerprints["wood_a"]
    expected = glcm_distance(fp_a.glcm, fp_b.glcm) / 2.0
    assert combined_distance(fp_a, fp_b, weights=(0.0, 1.0)) == pytest.approx(expected)
