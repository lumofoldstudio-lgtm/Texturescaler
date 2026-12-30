"""Verhalten und Performance von :mod:`backend.core.duplicates`.

Hand-konstruierte :class:`backend.core.index_store.TextureIndex`-Mini-
Instanzen mit synthetischen pHashes — kein File-Walk, kein echtes Bild.
Nur Union-Find-, Sortier-, Centroid- und Determinismus-Semantik.

Performance-Sanity läuft mit ``@pytest.mark.bench`` analog :mod:`test_similarity_perf`;
abschaltbar via ``pytest -m "not
bench"``.
"""

from __future__ import annotations

import random
import time

import pytest

from backend.core.duplicates import (
    ClusterMember,
    DuplicateResult,
    DuplicatesError,
    find_duplicate_clusters,
)
from backend.core.fingerprints import Fingerprint, phash_distance
from backend.core.index_store import INDEX_SCHEMA_VERSION, IndexEntry, TextureIndex


def _fp(phash: int) -> Fingerprint:
    """Komfort-Konstruktor: Fingerprint mit gegebenem pHash, GLCM = Null-Tupel."""
    return Fingerprint(phash=phash)


def _entry(path: str, phash: int) -> IndexEntry:
    """Komfort-Konstruktor: IndexEntry mit synthetischem pHash (mtime/size irrelevant)."""
    return IndexEntry(relative_path=path, mtime_ns=0, size_bytes=0, fingerprint=_fp(phash))


def _index(entries: list[IndexEntry]) -> TextureIndex:
    """Verpackt eine Eintrags-Liste in einen minimalen :class:`TextureIndex`."""
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-24T00:00:00Z",
        root=".",
        entries={entry.relative_path: entry for entry in entries},
    )


# --- Basis-Verhalten ---------------------------------------------------------


def test_empty_index_returns_empty_result() -> None:
    """Leerer Index → 0 Cluster, 0 Singletons, ``total_compared = 0``."""
    result = find_duplicate_clusters(_index([]))
    assert result == DuplicateResult(
        clusters=(),
        singletons=(),
        hamming_threshold=5,
        total_compared=0,
    )


def test_single_entry_is_singleton() -> None:
    """Ein Eintrag → 0 Cluster, 1 Singleton."""
    result = find_duplicate_clusters(_index([_entry("a.png", 0)]))
    assert result.clusters == ()
    assert result.singletons == ("a.png",)
    assert result.total_compared == 1


def test_two_identical_form_cluster() -> None:
    """Zwei identische pHashes → 1 Cluster (2 Member, beide Hamming 0)."""
    result = find_duplicate_clusters(_index([_entry("a.png", 0xABCD), _entry("b.png", 0xABCD)]))
    assert len(result.clusters) == 1
    cluster = result.clusters[0]
    assert cluster.cluster_id == 0
    assert cluster.members == (
        ClusterMember(relative_path="a.png", hamming_to_centroid=0),
        ClusterMember(relative_path="b.png", hamming_to_centroid=0),
    )
    assert result.singletons == ()


def test_distinct_entries_are_singletons() -> None:
    """Drei paarweise Hamming > Threshold → 3 Singletons, 0 Cluster."""
    # 0x00 vs 0xFF → 8 bits; 0x00 vs 0xFFFF → 16 bits; 0xFF vs 0xFFFF → 8 bits.
    # Alle > 5.
    result = find_duplicate_clusters(
        _index([_entry("a.png", 0x00), _entry("b.png", 0xFF), _entry("c.png", 0xFFFF)])
    )
    assert result.clusters == ()
    assert result.singletons == ("a.png", "b.png", "c.png")


# Hashes für Transitivitäts-/Strictness-Tests. Konstruktion absichtlich
# explizit, damit die paarweisen Hamming-Distanzen sofort ablesbar sind:
#   A = 0b0000_0000_0000  →                 0
#   B = 0b0000_0000_0111  →  3 bits zu A
#   C = 0b1110_0000_0111  →  3 bits zu B, 6 bits zu A
_CHAIN_A = 0x000
_CHAIN_B = 0x007
_CHAIN_C = 0xE07  # = _CHAIN_B XOR 0xE00


def test_chain_links_via_transitive_union() -> None:
    """A↔B = 3, B↔C = 3, A↔C = 6 — bei Threshold 5 verbindet Union-Find alle drei."""
    # Sanity-Check der Konstruktion (defensiv, damit der Test nicht
    # versehentlich auf falschen Hashes operiert):
    assert phash_distance(_CHAIN_A, _CHAIN_B) == 3
    assert phash_distance(_CHAIN_B, _CHAIN_C) == 3
    assert phash_distance(_CHAIN_A, _CHAIN_C) == 6

    result = find_duplicate_clusters(
        _index(
            [
                _entry("a.png", _CHAIN_A),
                _entry("b.png", _CHAIN_B),
                _entry("c.png", _CHAIN_C),
            ]
        ),
        hamming_threshold=5,
    )
    assert len(result.clusters) == 1
    assert {m.relative_path for m in result.clusters[0].members} == {"a.png", "b.png", "c.png"}
    assert result.singletons == ()


# Strictness-Test: A↔B = 3, B↔C = 4, A↔C = 7. Bei Threshold 3 fällt B↔C raus
# und C bleibt Singleton; bei Threshold 10 kommen alle drei zusammen.
_STRICT_A = 0x000
_STRICT_B = 0x007  # 3 bits zu A
_STRICT_C = 0xF07  # 4 bits zu B (XOR 0xF00 = 4 bits), 7 bits zu A


def test_threshold_strictness_changes_clusters() -> None:
    """Strenge 3 → {A, B} + Singleton C; Strenge 10 → {A, B, C}."""
    assert phash_distance(_STRICT_A, _STRICT_B) == 3
    assert phash_distance(_STRICT_B, _STRICT_C) == 4
    assert phash_distance(_STRICT_A, _STRICT_C) == 7

    entries = [
        _entry("a.png", _STRICT_A),
        _entry("b.png", _STRICT_B),
        _entry("c.png", _STRICT_C),
    ]

    strict = find_duplicate_clusters(_index(entries), hamming_threshold=3)
    assert len(strict.clusters) == 1
    assert [m.relative_path for m in strict.clusters[0].members] == ["a.png", "b.png"]
    assert strict.singletons == ("c.png",)

    loose = find_duplicate_clusters(_index(entries), hamming_threshold=10)
    assert len(loose.clusters) == 1
    assert [m.relative_path for m in loose.clusters[0].members] == ["a.png", "b.png", "c.png"]
    assert loose.singletons == ()


def test_cluster_order_is_deterministic() -> None:
    """Zweimaliger Aufruf mit identischem Input → identische cluster_id-Zuordnung."""
    entries = [
        _entry("z.png", 0xAA),
        _entry("m.png", 0xAA),
        _entry("a.png", 0xAA),
        _entry("y.png", 0xFF00),
        _entry("b.png", 0xFF00),
    ]
    idx = _index(entries)
    first = find_duplicate_clusters(idx)
    second = find_duplicate_clusters(idx)
    assert first == second
    assert len(first.clusters) == 2
    # Cluster 0 = {a, m, z} (kleinster Pfad „a"), Cluster 1 = {b, y}.
    assert first.clusters[0].cluster_id == 0
    assert [m.relative_path for m in first.clusters[0].members] == ["a.png", "m.png", "z.png"]
    assert first.clusters[1].cluster_id == 1
    assert [m.relative_path for m in first.clusters[1].members] == ["b.png", "y.png"]


def test_centroid_tie_break_alphabetical() -> None:
    """Drei pHashes mit symmetrischen Hamming-Distanzen → Centroid alphabetisch.

    Konstruktion: pHashes 0b000, 0b011, 0b101. Paarweise Hamming jeweils 2,
    Summe-Hamming pro Eintrag deshalb gleich (4). Tie-Break alphabetisch
    → ``a.png`` ist Zentroid, ``hamming_to_centroid`` = 0.
    """
    h_a, h_b, h_c = 0b000, 0b011, 0b101
    assert phash_distance(h_a, h_b) == 2
    assert phash_distance(h_a, h_c) == 2
    assert phash_distance(h_b, h_c) == 2

    # Einfügen in umgekehrter Reihenfolge, damit die Sortierung im
    # Cluster-Build greifen muss.
    result = find_duplicate_clusters(
        _index(
            [
                _entry("c.png", h_c),
                _entry("b.png", h_b),
                _entry("a.png", h_a),
            ]
        ),
    )
    assert len(result.clusters) == 1
    by_path = {m.relative_path: m.hamming_to_centroid for m in result.clusters[0].members}
    assert by_path == {"a.png": 0, "b.png": 2, "c.png": 2}


def test_invalid_threshold_raises() -> None:
    """``hamming_threshold`` außerhalb ``[0, 64]`` hebt :class:`DuplicatesError`."""
    idx = _index([_entry("a.png", 0)])
    with pytest.raises(DuplicatesError):
        find_duplicate_clusters(idx, hamming_threshold=-1)
    with pytest.raises(DuplicatesError):
        find_duplicate_clusters(idx, hamming_threshold=65)


def test_synthetic_5_dups_3_unrelated() -> None:
    """5 identische + 3 unrelated → 1 Cluster (5 Member) + 3 Singletons."""
    dup_hash = 0xABCD_1234
    entries = [_entry(f"dup_{i}.png", dup_hash) for i in range(5)]
    # 0x00, 0xFFFF…, 0x0F0F0F0F — paarweise weit entfernt von dup_hash und voneinander.
    entries.extend(
        [
            _entry("uniq_a.png", 0x0),
            _entry("uniq_b.png", 0xFFFF_FFFF_FFFF_FFFF),
            _entry("uniq_c.png", 0x0F0F_0F0F),
        ]
    )

    result = find_duplicate_clusters(_index(entries))
    assert len(result.clusters) == 1
    cluster = result.clusters[0]
    assert len(cluster.members) == 5
    assert all(m.hamming_to_centroid == 0 for m in cluster.members)
    assert set(result.singletons) == {"uniq_a.png", "uniq_b.png", "uniq_c.png"}
    assert result.total_compared == 8


def test_threshold_zero_only_groups_identical() -> None:
    """``hamming_threshold = 0`` (Edge): nur bit-identische pHashes werden geclustert."""
    entries = [
        _entry("a.png", 0xABCD),
        _entry("b.png", 0xABCD),
        _entry("c.png", 0xABCE),  # 1 bit Unterschied
    ]
    result = find_duplicate_clusters(_index(entries), hamming_threshold=0)
    assert len(result.clusters) == 1
    assert [m.relative_path for m in result.clusters[0].members] == ["a.png", "b.png"]
    assert result.singletons == ("c.png",)


# --- Performance-Sanity -------------------------------------------------


BENCH_ENTRY_COUNT = 1000
BENCH_TIME_LIMIT_S = 3.0


@pytest.mark.bench
def test_thousand_entries_under_three_seconds() -> None:
    """1000 synthetische Einträge, Threshold 5, < 3 s.

    Pure-Python-Bench: zufällige 64-bit-pHashes über fest geseedeten RNG (Reproduzierbarkeit).
    Misst nur :func:`find_duplicate_clusters`, nicht die Fingerprint-Berechnung.
    """
    rng = random.Random(20260524)
    entries = [_entry(f"img_{i:04d}.png", rng.getrandbits(64)) for i in range(BENCH_ENTRY_COUNT)]
    idx = _index(entries)

    start = time.perf_counter()
    result = find_duplicate_clusters(idx, hamming_threshold=5)
    duration = time.perf_counter() - start

    assert result.total_compared == BENCH_ENTRY_COUNT
    assert duration < BENCH_TIME_LIMIT_S, (
        f"find_duplicate_clusters-Bench dauerte {duration:.2f} s "
        f"(Limit {BENCH_TIME_LIMIT_S:.1f} s, {BENCH_ENTRY_COUNT} Einträge). "
        "Vor Optimierung: py-spy-Profil ziehen."
    )
