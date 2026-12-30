"""``top_n``-API-Verhalten für :mod:`backend.core.similarity`.

Hand-konstruierte :class:`backend.core.index_store.TextureIndex`-Mini-Instanzen — kein File-Walk,
kein echtes Bild. Nur Sortier-, Slice- und Tie-Break-Semantik. Qualitatives Ranking auf Samples
liegt in ``test_similarity_ranking.py``.
"""

from __future__ import annotations

import pytest

from backend.core.fingerprints import Fingerprint
from backend.core.index_store import INDEX_SCHEMA_VERSION, IndexEntry, TextureIndex
from backend.core.similarity import SearchHit, SimilarityError, top_n


def _fp(phash: int, glcm: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)) -> Fingerprint:
    """Komfort-Konstruktor für Test-Fingerprints."""
    return Fingerprint(phash=phash, glcm=glcm)


def _entry(path: str, fp: Fingerprint) -> IndexEntry:
    """Komfort-Konstruktor für Test-Einträge."""
    return IndexEntry(relative_path=path, mtime_ns=0, size_bytes=0, fingerprint=fp)


def _index(entries: list[IndexEntry]) -> TextureIndex:
    """Verpackt eine Eintrags-Liste in einen minimalen :class:`TextureIndex`."""
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T00:00:00Z",
        root=".",
        entries={entry.relative_path: entry for entry in entries},
    )


# --- Längen-Verhalten --------------------------------------------------------


def test_top_n_n_greater_than_index_returns_all() -> None:
    """``n > len(index)`` liefert die komplette Liste, kein Fehler."""
    query = _fp(0)
    idx = _index(
        [
            _entry("a.png", _fp(1)),
            _entry("b.png", _fp(2)),
            _entry("c.png", _fp(3)),
        ]
    )
    hits = top_n(query, idx, n=100)
    assert len(hits) == 3


def test_top_n_n_zero_returns_empty() -> None:
    """``n == 0`` liefert eine leere Liste, kein Sonderfall."""
    query = _fp(0)
    idx = _index([_entry("a.png", _fp(1))])
    assert top_n(query, idx, n=0) == []


def test_top_n_n_equals_index_length() -> None:
    """``n == len(index)`` liefert die komplette sortierte Liste."""
    query = _fp(0)
    idx = _index(
        [
            _entry("a.png", _fp(1)),
            _entry("b.png", _fp(2)),
            _entry("c.png", _fp(3)),
        ]
    )
    hits = top_n(query, idx, n=3)
    assert len(hits) == 3


def test_top_n_negative_n_raises() -> None:
    """``n < 0`` hebt :class:`SimilarityError`."""
    idx = _index([_entry("a.png", _fp(1))])
    with pytest.raises(SimilarityError):
        top_n(_fp(0), idx, n=-1)


def test_top_n_on_empty_index_returns_empty() -> None:
    """Leerer Index → leere Liste, kein Fehler (auch nicht bei ``n > 0``)."""
    idx = _index([])
    assert top_n(_fp(0), idx, n=5) == []


# --- Sortierung + Tie-Break --------------------------------------------------


def test_top_n_orders_highest_score_first() -> None:
    """Höchster Score zuerst (= geringste Distanz zur Query)."""
    query = _fp(0)
    idx = _index(
        [
            _entry("far.png", _fp(0xFFFFFFFFFFFFFFFF)),  # max Hamming-Distanz
            _entry("near.png", _fp(0)),  # identisch zur Query
            _entry("mid.png", _fp(0x0F)),
        ]
    )
    hits = top_n(query, idx, n=3)
    assert [hit.relative_path for hit in hits] == ["near.png", "mid.png", "far.png"]
    assert hits[0].score >= hits[1].score >= hits[2].score


def test_top_n_tie_breaks_alphabetically() -> None:
    """Score-Gleichstand → alphabetisch nach ``relative_path``."""
    query = _fp(0)
    same_fp = _fp(42, glcm=(0.1, 0.2, 0.3, 0.4))
    idx = _index(
        [
            _entry("b.png", same_fp),
            _entry("a.png", same_fp),
            _entry("c.png", same_fp),
        ]
    )
    hits = top_n(query, idx, n=3)
    assert [hit.relative_path for hit in hits] == ["a.png", "b.png", "c.png"]


def test_top_n_returns_search_hit_dataclass() -> None:
    """Rückgabe-Typ ist :class:`SearchHit` mit Path + Score + Distance."""
    query = _fp(0)
    idx = _index([_entry("a.png", _fp(0))])
    hits = top_n(query, idx, n=1)
    assert isinstance(hits[0], SearchHit)
    assert hits[0].relative_path == "a.png"
    assert hits[0].score == 100.0
    assert hits[0].distance == 0.0


def test_top_n_validates_weights() -> None:
    """Ungültige Gewichte propagieren als :class:`SimilarityError` auch durch ``top_n``."""
    idx = _index([_entry("a.png", _fp(0))])
    with pytest.raises(SimilarityError):
        top_n(_fp(0), idx, n=1, weights=(0.3, 0.3))
