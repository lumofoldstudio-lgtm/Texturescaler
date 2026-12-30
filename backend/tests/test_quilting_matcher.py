"""``PatchMatcher`` und die Partition-Auswahl müssen exakt der Referenz entsprechen."""

from __future__ import annotations

import cv2
import numpy as np
import pytest

from backend.core.quilting import PatchMatcher, _compute_l2_overlap, _select_patch


def _mask(patch: int, overlap: int, sides: str) -> np.ndarray:
    mask = np.zeros((patch, patch), dtype=np.uint8)
    if "L" in sides:
        mask[:, :overlap] = 1
    if "R" in sides:
        mask[:, -overlap:] = 1
    if "T" in sides:
        mask[:overlap, :] = 1
    if "B" in sides:
        mask[-overlap:, :] = 1
    return mask


@pytest.mark.parametrize("smooth", [False, True])
@pytest.mark.parametrize(("patch", "overlap"), [(33, 5), (64, 16)])
def test_matcher_is_bit_identical_to_reference(patch: int, overlap: int, smooth: bool) -> None:
    rng = np.random.default_rng(3)
    source = rng.integers(0, 256, (150, 171, 3), dtype=np.uint8)
    if smooth:
        source = cv2.GaussianBlur(source, (0, 0), 4)
    matcher = PatchMatcher(source)
    for sides in ("L", "T", "LT", "LR", "LRT", "TB", "LTB", "LB", "L"):
        ref = rng.integers(0, 256, (patch, patch, 3), dtype=np.uint8)
        mask = _mask(patch, overlap, sides)
        expected = _compute_l2_overlap(source, ref, mask)
        np.testing.assert_array_equal(matcher.distances(ref, mask), expected)


@pytest.mark.parametrize(
    ("height", "width", "patch"),
    [(40, 40, 40), (41, 90, 40), (300, 1100, 20), (700, 520, 60), (1000, 900, 171)],
)
def test_matcher_is_bit_identical_for_block_layouts(height: int, width: int, patch: int) -> None:
    """Eine Position, ein Block, viele Blöcke und schmale Restblöcke am Rand."""
    rng = np.random.default_rng(height + patch)
    source = rng.integers(0, 256, (height, width, 3), dtype=np.uint8)
    source = cv2.GaussianBlur(source, (0, 0), 2)
    ref = source[:patch, :patch][::-1]
    mask = _mask(patch, max(1, patch // 6), "LT")
    matcher = PatchMatcher(source)
    expected = _compute_l2_overlap(source, np.ascontiguousarray(ref), mask)
    for _ in range(2):  # der zweite Lauf nutzt gebrauchte Puffer
        np.testing.assert_array_equal(matcher.distances(ref, mask), expected)


def _select_full_sort(
    distances: np.ndarray, num_candidates: int, tolerance: float, rng: np.random.Generator
) -> tuple[int, int]:
    """Frühere Implementierung mit vollständigem Sortieren als Referenz."""
    flat = distances.ravel()
    accept = np.flatnonzero(flat <= (1.0 + tolerance) * max(float(flat.min()), 0.0))
    if accept.size > num_candidates:
        accept = accept[np.argsort(flat[accept], kind="stable")[:num_candidates]]
    y, x = divmod(int(rng.choice(accept)), distances.shape[1])
    return y, x


def test_partition_selection_matches_full_sort_including_ties() -> None:
    rng = np.random.default_rng(5)
    for run in range(200):
        # Wenige verschiedene Werte erzeugen viele Gleichstände an der k-Grenze.
        distances = rng.integers(1, 5, (17, 23)).astype(np.float32)
        k = int(rng.integers(1, 60))
        got = _select_patch(distances, k, 3.0, np.random.default_rng(run))
        assert got == _select_full_sort(distances, k, 3.0, np.random.default_rng(run))
