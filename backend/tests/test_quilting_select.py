"""Tests für die privaten Patch-Auswahl-Helfer aus ``backend.core.quilting``.

Geprüft werden die zwei hinzugefügten Helfer:

* ``_compute_l2_overlap`` — Distance-Map via ``cv2.matchTemplate`` mit
  ``TM_SQDIFF`` und Maske.
* ``_select_patch`` — Tolerance-basiertes Sampling mit Hard-Cap.

Die Tests greifen bewusst auf die ``_``-Präfix-Helfer zu — sie sind das einzige öffentlich
beobachtbare Verhalten, da ``quilt()`` noch Stub ist.
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.quilting import _compute_l2_overlap, _select_patch

# --- _select_patch: Determinismus & Sampling ---------------------------------


def test_select_patch_uniform_zero_distance_caps_and_samples_deterministically() -> None:
    """All-Null-Distance-Map: alle Positionen akzeptabel, Cap greift, Sampling stabil."""
    distances = np.zeros((10, 10), dtype=np.float32)
    pos_a = _select_patch(distances, num_candidates=5, tolerance=0.1, rng=np.random.default_rng(42))
    pos_b = _select_patch(distances, num_candidates=5, tolerance=0.1, rng=np.random.default_rng(42))
    assert pos_a == pos_b
    assert 0 <= pos_a[0] < 10
    assert 0 <= pos_a[1] < 10


def test_select_patch_picks_strict_minimum_at_zero_tolerance() -> None:
    """Bei ``tolerance == 0`` wird nur das exakte Minimum akzeptiert."""
    distances = np.array(
        [
            [5.0, 5.0, 1.0],
            [5.0, 5.0, 5.0],
        ],
        dtype=np.float32,
    )
    pos = _select_patch(distances, num_candidates=10, tolerance=0.0, rng=np.random.default_rng(0))
    assert pos == (0, 2)


def test_select_patch_unravels_to_correct_2d_position() -> None:
    """Linearer Index → ``(y, x)`` korrekt, auch bei nicht-quadratischer Map."""
    # Shape (3, 2), eindeutiges Minimum bei (1, 1).
    distances = np.array(
        [
            [10.0, 0.5],
            [3.0, 0.4],
            [8.0, 9.0],
        ],
        dtype=np.float32,
    )
    pos = _select_patch(distances, num_candidates=10, tolerance=0.0, rng=np.random.default_rng(0))
    assert pos == (1, 1)


def test_select_patch_respects_tolerance_band() -> None:
    """Mit ``tolerance = 1.0`` (Schwelle = 2*min_d) sind 1.0 und 2.0 drin, 3.0 nicht."""
    distances = np.array([[1.0, 2.0, 3.0, 4.0]], dtype=np.float32)
    seen: set[tuple[int, int]] = set()
    for s in range(200):
        pos = _select_patch(
            distances,
            num_candidates=100,
            tolerance=1.0,
            rng=np.random.default_rng(s),
        )
        seen.add(pos)
    assert seen == {(0, 0), (0, 1)}


def test_select_patch_hard_cap_limits_unique_positions() -> None:
    """Distance-Map mit 1000 Nullen + Cap=50 → höchstens 50 unique Positionen.

    Stable-Sort mit Tiebreak nach Raster-Reihenfolge garantiert, dass über alle
    RNG-Seeds genau dieselben 50 Positionen verwendet werden — sonst entartet
    der Cap zur reinen Speicherbremse, ohne Determinismus zu sichern.
    """
    distances = np.zeros((40, 25), dtype=np.float32)  # 1000 Nullen
    seen: set[tuple[int, int]] = set()
    for s in range(500):
        pos = _select_patch(
            distances,
            num_candidates=50,
            tolerance=0.1,
            rng=np.random.default_rng(s),
        )
        seen.add(pos)
    assert len(seen) <= 50
    # Tiebreak: erste 50 raveled-Positionen (zeilenweise) → y in {0, 1}, beide
    # x-Reihen voll.
    expected = {(y, x) for y in (0, 1) for x in range(25)}
    assert seen <= expected


# --- _compute_l2_overlap: Maske + Solid Color --------------------------------


def _solid(shape: tuple[int, ...], color: tuple[int, int, int]) -> np.ndarray:
    arr = np.empty(shape, dtype=np.uint8)
    arr[:] = color
    return arr


def test_compute_l2_overlap_solid_color_matches_yields_zero_distances() -> None:
    """Quelle und Ref-Streifen einfarbig identisch → Distanzen sind 0."""
    source = _solid((30, 30, 3), (200, 100, 50))
    ref = _solid((10, 10, 3), (200, 100, 50))
    mask = np.zeros((10, 10), dtype=np.uint8)
    mask[:, :3] = 1  # linker Überlappungs-Streifen
    distances = _compute_l2_overlap(source, ref, mask)

    assert distances.shape == (21, 21)
    assert distances.dtype == np.float32
    assert np.allclose(distances, 0.0, atol=1e-3)


def test_compute_l2_overlap_ignores_pixels_outside_mask() -> None:
    """Pixel außerhalb der Maske dürfen die Distanz nicht beeinflussen.

    Die Ref ist nur in den linken 3 Spalten an die einfarbige Quelle angepasst,
    der Rest ist (0, 0, 0). Wenn die Maske das durchsickern lässt, weicht die
    Distanz weit von 0 ab.
    """
    source = _solid((20, 20, 3), (100, 100, 100))
    ref = np.zeros((10, 10, 3), dtype=np.uint8)
    ref[:, :3] = (100, 100, 100)
    mask = np.zeros((10, 10), dtype=np.uint8)
    mask[:, :3] = 1

    distances = _compute_l2_overlap(source, ref, mask)
    assert np.allclose(distances, 0.0, atol=1e-3)


def test_compute_l2_overlap_prefers_matching_color_region() -> None:
    """Zwei-Farben-Quelle, ref-Streifen passt zur linken Hälfte.

    Distanzen tief in der passenden Region müssen ≈ 0 sein, in der falschen Region (gegenfarbig)
    deutlich größer. Damit ist abgesichert, dass ``_select_patch`` auf einer realen 2-Farben-Quelle
    den passenden Hintergrund bevorzugt.
    """
    h, w, p = 40, 40, 10
    source = np.zeros((h, w, 3), dtype=np.uint8)
    source[:, : w // 2] = (200, 0, 0)  # links rot
    source[:, w // 2 :] = (0, 200, 0)  # rechts grün

    ref = np.zeros((p, p, 3), dtype=np.uint8)
    ref[:, :3] = (200, 0, 0)  # nur die linken 3 Spalten zählen
    mask = np.zeros((p, p), dtype=np.uint8)
    mask[:, :3] = 1

    distances = _compute_l2_overlap(source, ref, mask)

    red_dist = float(distances[10, 5])
    green_dist = float(distances[10, 25])
    assert red_dist == pytest.approx(0.0, abs=1e-3)
    assert green_dist > 1e3


# --- _compute_l2_overlap + _select_patch zusammen ----------------------------


def test_select_picks_red_region_on_two_color_source() -> None:
    """End-to-End-ish: 2-Farben-Source + roter Ref-Streifen → gewählter Patch
    liegt deterministisch in der roten Hälfte (Pixel-Wert-Check)."""
    h, w, p = 40, 40, 10
    source = np.zeros((h, w, 3), dtype=np.uint8)
    source[:, : w // 2] = (200, 0, 0)
    source[:, w // 2 :] = (0, 200, 0)

    ref = np.zeros((p, p, 3), dtype=np.uint8)
    ref[:, :3] = (200, 0, 0)
    mask = np.zeros((p, p), dtype=np.uint8)
    mask[:, :3] = 1

    distances = _compute_l2_overlap(source, ref, mask)
    y, x = _select_patch(distances, num_candidates=50, tolerance=0.1, rng=np.random.default_rng(0))
    # Der gewählte Patch greift Pixel ab Spalte ``x`` — die linken 3 (Maske)
    # müssen rot sein, sonst hat die Auswahl die falsche Region erwischt.
    chosen_overlap = source[y : y + p, x : x + 3]
    assert np.all(chosen_overlap[..., 0] == 200)
    assert np.all(chosen_overlap[..., 1] == 0)
    assert np.all(chosen_overlap[..., 2] == 0)
