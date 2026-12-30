"""Qualitatives Top-N-Ranking auf Samples.

Indexiert die vier prozeduralen Samples (``marble_a``, ``marble_b``, ``wood_a``, ``wood_b``) per
:func:`backend.core.fingerprints.compute_fingerprint` und ein hand-gebautes
:class:`backend.core.index_store.TextureIndex`. Prüft, dass für eine Marmor-Query der nächste
*fremde* Treffer ``marble_b`` ist (und nicht ``wood_a``/``wood_b``); symmetrisch für eine
Holz-Query.

Keine Hash-Goldens auf konkreten Score-Werten — skimage/imagehash sind nicht zwingend bit-stabil
über Versions-Bumps; Score-Werte landen nur in der Assertion-Message als Diff-Hilfe.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.core.fingerprints import Fingerprint, compute_fingerprint
from backend.core.index_store import INDEX_SCHEMA_VERSION, IndexEntry, TextureIndex
from backend.core.similarity import SearchHit, top_n
from backend.tests._fingerprint_sample_generators import SAMPLE_NAMES
from backend.utils.image_io import load_image

FIXTURES = Path(__file__).parent / "fixtures" / "fingerprint_samples"


@pytest.fixture(scope="module")
def fingerprints() -> dict[str, Fingerprint]:
    """Berechnet die vier Sample-Fingerprints einmalig pro Modul-Lauf."""
    return {
        name: compute_fingerprint(load_image(FIXTURES / f"{name}.png")) for name in SAMPLE_NAMES
    }


@pytest.fixture(scope="module")
def sample_index(fingerprints: dict[str, Fingerprint]) -> TextureIndex:
    """Verpackt die vier Fingerprints als minimalen :class:`TextureIndex`."""
    entries = {
        name: IndexEntry(
            relative_path=f"{name}.png",
            mtime_ns=0,
            size_bytes=0,
            fingerprint=fp,
        )
        for name, fp in fingerprints.items()
    }
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T00:00:00Z",
        root=".",
        entries=entries,
    )


def _format_hits(hits: list[SearchHit]) -> str:
    """Schreibt die volle Trefferliste für Assertion-Diff-Hilfe."""
    return "\n".join(
        f"  {hit.relative_path}: score={hit.score:.2f}% distance={hit.distance:.4f}" for hit in hits
    )


def test_top_n_marble_query_finds_marble_b_after_self(
    fingerprints: dict[str, Fingerprint], sample_index: TextureIndex
) -> None:
    """Query ``marble_a`` → Top-1 ist Self, Top-2 ist ``marble_b``."""
    hits = top_n(fingerprints["marble_a"], sample_index, n=4)
    assert hits[0].relative_path == "marble_a.png", (
        f"Self-Treffer fehlt auf Rang 1:\n{_format_hits(hits)}"
    )
    assert hits[1].relative_path == "marble_b.png", (
        f"marble_b nicht auf Rang 2 (nach Self):\n{_format_hits(hits)}"
    )


def test_top_n_wood_query_finds_wood_b_after_self(
    fingerprints: dict[str, Fingerprint], sample_index: TextureIndex
) -> None:
    """Query ``wood_a`` → Top-1 ist Self, Top-2 ist ``wood_b``."""
    hits = top_n(fingerprints["wood_a"], sample_index, n=4)
    assert hits[0].relative_path == "wood_a.png", (
        f"Self-Treffer fehlt auf Rang 1:\n{_format_hits(hits)}"
    )
    assert hits[1].relative_path == "wood_b.png", (
        f"wood_b nicht auf Rang 2 (nach Self):\n{_format_hits(hits)}"
    )
