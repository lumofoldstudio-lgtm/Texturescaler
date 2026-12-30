"""Qualitatives Distanz-Ranking + Perf-Anker.

Hash-Goldens scheiden bewusst aus (skimage/imagehash sind nicht zwingend bit-stabil über
Versions-Bumps; Memory-Feedback „Sanity-Tests statt Hash-Goldens").

Der Wall-Clock-Anker liegt unter ``@pytest.mark.bench`` — abschaltbar via ``-m 'not bench'``. Bei
einer Schwellen-Verletzung **kein** Numba/Cython einbauen, sondern den Eskalations-Pfad aus
:doc:`/Schichtregeln` befolgen.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest

from backend.core.fingerprints import (
    Fingerprint,
    compute_fingerprint,
    glcm_distance,
    phash_distance,
)
from backend.tests._fingerprint_sample_generators import SAMPLE_NAMES
from backend.utils.image_io import load_image

FIXTURES = Path(__file__).parent / "fixtures" / "fingerprint_samples"

PERF_IMAGE_PX = 1024
PERF_TIME_LIMIT_S = 2.0


@pytest.fixture(scope="module")
def fingerprints() -> dict[str, Fingerprint]:
    """Berechnet die vier Sample-Fingerprints einmalig pro Modul-Lauf."""
    return {
        name: compute_fingerprint(load_image(FIXTURES / f"{name}.png")) for name in SAMPLE_NAMES
    }


def _same_class_pairs() -> Iterator[tuple[str, str, str]]:
    """Liefert ``(near_a, near_b, far)``-Tripel für die sechs Ungleichungen.

    Erwartung: ``distance(near_a, near_b) < distance(near_a, far)`` —
    „Gleiche Klasse näher als andere Klasse" für jede der sechs
    Marmor↔Holz-Kombinationen (vier Cross-Klasse-Distanzen × zwei
    Same-Klasse-Anker).
    """
    yield ("marble_a", "marble_b", "wood_a")
    yield ("marble_a", "marble_b", "wood_b")
    yield ("wood_a", "wood_b", "marble_a")
    yield ("wood_a", "wood_b", "marble_b")
    yield ("marble_b", "marble_a", "wood_a")
    yield ("wood_b", "wood_a", "marble_a")


@pytest.mark.parametrize(("near_a", "near_b", "far"), list(_same_class_pairs()))
def test_phash_ranking_same_class_closer(
    fingerprints: dict[str, Fingerprint], near_a: str, near_b: str, far: str
) -> None:
    """pHash-Hamming: gleiche Klasse näher als andere Klasse."""
    near = phash_distance(fingerprints[near_a].phash, fingerprints[near_b].phash)
    cross = phash_distance(fingerprints[near_a].phash, fingerprints[far].phash)
    assert near < cross, (
        f"pHash-Ranking verletzt: phash_distance({near_a}, {near_b})={near} "
        f"≥ phash_distance({near_a}, {far})={cross}"
    )


@pytest.mark.parametrize(("near_a", "near_b", "far"), list(_same_class_pairs()))
def test_glcm_ranking_same_class_closer(
    fingerprints: dict[str, Fingerprint], near_a: str, near_b: str, far: str
) -> None:
    """GLCM-Euclid (normiert): gleiche Klasse näher als andere Klasse."""
    near = glcm_distance(fingerprints[near_a].glcm, fingerprints[near_b].glcm)
    cross = glcm_distance(fingerprints[near_a].glcm, fingerprints[far].glcm)
    assert near < cross, (
        f"GLCM-Ranking verletzt: glcm_distance({near_a}, {near_b})={near:.4f} "
        f"≥ glcm_distance({near_a}, {far})={cross:.4f}"
    )


# --- Wall-Clock-Anker ---------------------------------------------------


@pytest.mark.bench
def test_compute_fingerprint_1024_under_2s() -> None:
    """1024² uint8-RGB → :func:`compute_fingerprint` in < 2 s.

    Greift die Schwelle, **kein** Numba/Cython einbauen — erst py-spy-Profil ziehen, prüfen ob
    ``graycomatrix`` oder ``_to_grayscale_reduced`` Hot-Spot ist.
    """
    rng = np.random.default_rng(seed=0)
    image = rng.integers(0, 256, (PERF_IMAGE_PX, PERF_IMAGE_PX, 3), dtype=np.uint8)

    start = time.perf_counter()
    fp = compute_fingerprint(image)
    duration = time.perf_counter() - start

    assert isinstance(fp, Fingerprint)
    assert duration < PERF_TIME_LIMIT_S, (
        f"compute_fingerprint(1024²) dauerte {duration:.2f} s "
        f"(Limit {PERF_TIME_LIMIT_S:.1f} s). "
        "Vor Numba/Cython erst py-spy-Profil."
    )
