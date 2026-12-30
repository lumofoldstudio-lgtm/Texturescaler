"""Die vektorisierte Gruppierung liefert dasselbe wie der Vergleich aller Paare."""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.duplicates import _choose_centroid, _group_hashes


def _reference_groups(hashes: list[int], threshold: int) -> set[frozenset[int]]:
    parent = list(range(len(hashes)))

    def find(i: int) -> int:
        while parent[i] != i:
            i = parent[i]
        return i

    for i in range(len(hashes)):
        for j in range(i + 1, len(hashes)):
            if (hashes[i] ^ hashes[j]).bit_count() <= threshold:
                parent[find(j)] = find(i)
    groups: dict[int, set[int]] = {}
    for i in range(len(hashes)):
        groups.setdefault(find(i), set()).add(i)
    return {frozenset(group) for group in groups.values()}


def _hashes_with_chains(rng: np.random.Generator, count: int) -> list[int]:
    """Zufalls-Hashes plus Ketten: je ein paar Bits vom Vorgänger entfernt."""
    result: list[int] = []
    while len(result) < count:
        value = int(rng.integers(0, 2**64, dtype=np.uint64))
        for _ in range(int(rng.integers(1, 8))):
            result.append(value)
            for bit in rng.integers(0, 64, size=int(rng.integers(0, 7))):
                value ^= 1 << int(bit)
    return sorted(set(result[:count]))


@pytest.mark.parametrize("threshold", [0, 3, 5, 10, 64])
@pytest.mark.parametrize("seed", range(5))
def test_groups_match_all_pairs_reference(seed: int, threshold: int) -> None:
    hashes = _hashes_with_chains(np.random.default_rng(seed), 150)
    groups = _group_hashes(np.array(hashes, dtype=np.uint64), threshold)
    assert {frozenset(g.tolist()) for g in groups} == _reference_groups(hashes, threshold)


@pytest.mark.parametrize("seed", range(5))
def test_centroid_matches_reference_with_ties(seed: int) -> None:
    rng = np.random.default_rng(seed)
    # Nur 4 Bits: viele gleiche Hashes und viele Gleichstände.
    phashes = {f"{i:03d}.png": int(rng.integers(0, 16)) for i in range(40)}
    paths = sorted(phashes)
    expected = min(paths, key=lambda p: sum((phashes[p] ^ v).bit_count() for v in phashes.values()))
    assert _choose_centroid(paths, phashes) == expected
