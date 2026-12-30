"""End-to-End-Tests für :func:`backend.core.quilting.quilt`.

Geprüft werden die strukturellen Eigenschaften der Pipeline:

* Output-Shape stimmt **exakt** mit ``target_px`` überein (auch wenn
  ``target_px`` nicht durch ``step = patch_px - overlap_px`` teilbar ist
  oder kleiner als ``patch_px`` ist).
* Solid-Color-Source liefert exakt diese Farbe — sowohl Alpha-Blend als
  auch Min-Cut sind invariant unter konstantem Hintergrund (Patch und
  Region sind identisch, der Schnitt-Pfad ist irrelevant).
* Determinismus: gleicher Seed → bit-identisch (``np.array_equal``).
* Seed-Sensitivität: unterschiedliche Seeds → unterschiedliche Ergebnisse.
* Validierungs-Pfade: ``ValueError`` für dtype/Shape, ``QuiltError`` für
  Geometrie-Constraints (Konvention dokumentiert in
  :func:`backend.core.quilting.quilt`).

Hash-Goldens auf den fünf synthetischen Samples liegen in
``backend/tests/test_quilting_golden.py``.
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.quilting import (
    QuiltError,
    compute_n_rows,
    default_overlap_px,
    quilt,
)


def _random_source(seed: int = 0, h: int = 64, w: int = 64) -> np.ndarray:
    """Reproduzierbare Zufalls-Source. Volles uint8-Spektrum (0..255)."""
    return np.random.default_rng(seed).integers(0, 256, (h, w, 3), dtype=np.uint8)


# --- Solid Color: Alpha-Blend-Invariante --------------------------------------


def test_quilt_solid_source_yields_solid_output() -> None:
    """Einfarbige Quelle → Output ist exakt diese Farbe (Patch ≡ Region, Schnitt egal)."""
    color = (123, 200, 50)
    source = np.full((48, 48, 3), color, dtype=np.uint8)
    out = quilt(source, (96, 96), patch_px=16, overlap_px=4, seed=7)
    assert out.shape == (96, 96, 3)
    assert out.dtype == np.uint8
    assert np.all(out == color)


# --- Output-Shape -------------------------------------------------------------


@pytest.mark.parametrize(
    "target_px",
    [
        (32, 32),  # genau patch_px → 1×1-Grid, kein Crop
        (50, 70),  # nicht durch step teilbar → Crop am Rand
        (200, 100),  # größer in beide Richtungen
        (16, 16),  # kleiner als patch_px → einzelne Kachel wird gecropped
        (100, 33),  # ungerade Maße auf einer Achse
    ],
)
def test_quilt_output_shape_matches_target(target_px: tuple[int, int]) -> None:
    source = _random_source(seed=0)
    out = quilt(source, target_px, patch_px=32, overlap_px=8, seed=1)
    assert out.shape == (target_px[0], target_px[1], 3)
    assert out.dtype == np.uint8


# --- Determinismus ------------------------------------------------------------


def test_quilt_deterministic_same_seed() -> None:
    """Zwei Aufrufe mit gleichem Seed → bit-identisch."""
    source = _random_source(seed=0)
    a = quilt(source, (96, 96), patch_px=32, overlap_px=8, seed=42)
    b = quilt(source, (96, 96), patch_px=32, overlap_px=8, seed=42)
    assert np.array_equal(a, b)


def test_quilt_different_seeds_yield_different_outputs() -> None:
    """Verschiedene Seeds → ≠ (Hash-/Array-Vergleich)."""
    source = _random_source(seed=0)
    a = quilt(source, (96, 96), patch_px=32, overlap_px=8, seed=1)
    b = quilt(source, (96, 96), patch_px=32, overlap_px=8, seed=2)
    assert not np.array_equal(a, b)


# --- Validierung: dtype / Shape (ValueError) ---------------------------------


def test_quilt_rejects_non_uint8_source() -> None:
    source = np.zeros((32, 32, 3), dtype=np.float32)
    with pytest.raises(ValueError, match="dtype"):
        quilt(source, (32, 32), patch_px=16, overlap_px=4)


def test_quilt_rejects_grayscale_source() -> None:
    source = np.zeros((32, 32), dtype=np.uint8)
    with pytest.raises(ValueError, match="Shape"):
        quilt(source, (32, 32), patch_px=16, overlap_px=4)


def test_quilt_rejects_rgba_source() -> None:
    source = np.zeros((32, 32, 4), dtype=np.uint8)
    with pytest.raises(ValueError, match="Shape"):
        quilt(source, (32, 32), patch_px=16, overlap_px=4)


# --- Validierung: Geometrie (QuiltError) -------------------------------------


def test_quilt_rejects_patch_px_larger_than_source() -> None:
    source = np.zeros((16, 16, 3), dtype=np.uint8)
    with pytest.raises(QuiltError, match="patch_px"):
        quilt(source, (32, 32), patch_px=32, overlap_px=4)


def test_quilt_rejects_overlap_ge_patch() -> None:
    source = np.zeros((32, 32, 3), dtype=np.uint8)
    with pytest.raises(QuiltError, match="overlap_px"):
        quilt(source, (32, 32), patch_px=8, overlap_px=8)


def test_quilt_rejects_zero_overlap() -> None:
    source = np.zeros((32, 32, 3), dtype=np.uint8)
    with pytest.raises(QuiltError, match="overlap_px"):
        quilt(source, (32, 32), patch_px=8, overlap_px=0)


@pytest.mark.parametrize("target_px", [(0, 32), (32, 0), (-1, 32), (32, -1)])
def test_quilt_rejects_non_positive_target(target_px: tuple[int, int]) -> None:
    source = np.zeros((32, 32, 3), dtype=np.uint8)
    with pytest.raises(QuiltError, match="target_px"):
        quilt(source, target_px, patch_px=8, overlap_px=2)


# --- Progress-Callback ----------------------------------------------


def test_quilt_progress_callback_called_per_row() -> None:
    """Callback wird genau ``n_rows`` mal mit ``(rows_done, n_rows)`` aufgerufen."""
    source = _random_source(seed=0)
    target_px = (96, 96)
    patch_px, overlap_px = 32, 8
    expected_n_rows = compute_n_rows(target_px, patch_px, overlap_px)

    calls: list[tuple[int, int]] = []
    quilt(
        source,
        target_px,
        patch_px=patch_px,
        overlap_px=overlap_px,
        seed=1,
        progress_callback=lambda done, total: calls.append((done, total)),
    )

    assert len(calls) == expected_n_rows
    assert calls == [(i + 1, expected_n_rows) for i in range(expected_n_rows)]


def test_quilt_progress_callback_does_not_change_pixels() -> None:
    """Callback ist reines Reporting — Output ist bit-identisch zu ``progress_callback=None``."""
    source = _random_source(seed=0)
    target_px = (96, 96)
    patch_px, overlap_px = 32, 8

    a = quilt(source, target_px, patch_px=patch_px, overlap_px=overlap_px, seed=42)
    b = quilt(
        source,
        target_px,
        patch_px=patch_px,
        overlap_px=overlap_px,
        seed=42,
        progress_callback=lambda done, total: None,
    )
    assert np.array_equal(a, b)


# --- compute_n_rows / default_overlap_px -------------------------------------


@pytest.mark.parametrize(
    ("target_px", "patch_px", "overlap_px", "expected"),
    [
        # target_h == patch_px: genau eine Reihe.
        ((16, 16), 16, 4, 1),
        # target_h < patch_px: trotzdem mindestens eine Reihe (Crop).
        ((8, 8), 16, 4, 1),
        # target_h = 32, step = 12 → ceil(16/12) + 1 = 3.
        ((32, 32), 16, 4, 3),
        # Ungerade Höhe: target_h = 33, step = 12 → ceil(17/12) + 1 = 3.
        ((33, 100), 16, 4, 3),
        # target_h = 44, step = 12 → ceil(28/12) + 1 = 4.
        ((44, 50), 16, 4, 4),
    ],
)
def test_compute_n_rows_matches_quilt_internal_math(
    target_px: tuple[int, int], patch_px: int, overlap_px: int, expected: int
) -> None:
    assert compute_n_rows(target_px, patch_px, overlap_px) == expected


def test_compute_n_rows_consistent_with_callback_count() -> None:
    """``compute_n_rows`` und tatsächlicher Callback-Lauf stimmen überein."""
    source = _random_source(seed=0)
    target_px = (50, 70)  # nicht durch step teilbar — interessanter Fall
    patch_px, overlap_px = 32, 8

    expected = compute_n_rows(target_px, patch_px, overlap_px)
    counter = 0

    def cb(done: int, total: int) -> None:
        nonlocal counter
        counter += 1

    quilt(
        source,
        target_px,
        patch_px=patch_px,
        overlap_px=overlap_px,
        seed=1,
        progress_callback=cb,
    )
    assert counter == expected


@pytest.mark.parametrize(
    ("patch_px", "expected"),
    [
        (4, 1),  # 4 // 4 = 1
        (16, 4),  # 16 // 4 = 4
        (128, 32),
        (709, 177),  # 6 cm @ 300 dpi → 709 px Patch, /4 = 177
        (3, 1),  # max(1, 0) — patch_px // 4 wäre 0, default klemmt auf 1
    ],
)
def test_default_overlap_px(patch_px: int, expected: int) -> None:
    assert default_overlap_px(patch_px) == expected


def test_default_overlap_px_rejects_non_positive() -> None:
    with pytest.raises(ValueError, match="patch_px"):
        default_overlap_px(0)


@pytest.mark.parametrize(
    ("target_px", "patch_px", "overlap_px"),
    [
        ((0, 32), 16, 4),  # nicht-positive Höhe
        ((32, 32), 16, 0),  # overlap_px nicht > 0
        ((32, 32), 4, 4),  # patch_px nicht > overlap_px
    ],
)
def test_compute_n_rows_rejects_invalid_geometry(
    target_px: tuple[int, int], patch_px: int, overlap_px: int
) -> None:
    with pytest.raises(QuiltError):
        compute_n_rows(target_px, patch_px, overlap_px)
