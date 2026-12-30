"""Unit-Tests für :mod:`backend.core.quilting_filler`.

Pure-Function-Tests mit synthetischen Marmor-aehnlichen Samples (Value-
Noise, vgl. :mod:`backend.tests._quilt_sample_generators`). Keine echten
Hersteller-Texturen, keine Disk-IO.

Deckt:

* :func:`fill_with_quilting` — Grund-Funktionalität, Determinismus,
  Mask-Clipping, Constraint-Verstöße, Cancel.
* :func:`compute_n_patches_per_strip` — Sanity-Checks.
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

from backend.core import OperationCancelledError
from backend.core.quilting import QuiltError
from backend.core.quilting_filler import (
    compute_n_patches_per_strip,
    fill_with_quilting,
)
from backend.core.tile_compose import CellSpec, compose_grid, derive_inner_seam_mask

# --- Fixtures ----------------------------------------------------------------


def _make_noise_tile(size: int = 64, seed: int = 0) -> np.ndarray:
    """Liefert ein ``size x size x 3`` ``uint8``-Sample mit Value-Noise.

    Wert-Variation groß genug, damit das L2-Match in :func:`_select_patch`
    diskriminieren kann (= keine konstanten Distances).
    """
    rng = np.random.default_rng(seed)
    # Niederfrequenz-Noise plus High-Frequency-Detail — gibt Quilting
    # genug Material für plausible Patches.
    coarse = rng.integers(40, 220, size=(size // 8, size // 8, 3), dtype=np.uint8)
    coarse = np.kron(coarse, np.ones((8, 8, 1), dtype=np.uint8))[:size, :size]
    fine = rng.integers(-20, 20, size=(size, size, 3), dtype=np.int16)
    out = np.clip(coarse.astype(np.int16) + fine, 0, 255).astype(np.uint8)
    return out


def _identity_2x2(h_tile: int, w_tile: int) -> tuple[np.ndarray, np.ndarray]:
    """Liefert ein 2x2-Komposit-Tupel (komposit, naht_mask) aus einem Tile."""
    tile = _make_noise_tile(max(h_tile, w_tile))[:h_tile, :w_tile]
    layout = [
        CellSpec(row=0, col=0),
        CellSpec(row=0, col=1, flip_x=True),
        CellSpec(row=1, col=0, flip_y=True),
        CellSpec(row=1, col=1, flip_x=True, flip_y=True),
    ]
    composite = compose_grid(tile, layout)
    mask = derive_inner_seam_mask(composite.shape[:2], h_tile, w_tile, seam_width_px=12)
    return tile, composite, mask  # type: ignore[return-value]


# --- Tests: Grund-Funktionalität -------------------------------------------


def test_fill_with_quilting_2x2_returns_uint8_same_shape() -> None:
    """Output ist ``uint8`` und hat dieselbe Shape wie das Eingabe-Canvas."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    out = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=42,
    )

    assert out.dtype == np.uint8
    assert out.shape == composite.shape


def test_fill_with_quilting_changes_pixels_in_mask_region() -> None:
    """In der Maske-Region sind nach Quilting Pixel verändert."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    out = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=42,
    )

    diff = (out != composite).any(axis=-1)
    # Mind. ein Pixel in der Maske wurde verändert. Quilting muss nicht
    # ALLE Mask-Pixel anfassen (Min-Cut kann an Streifenrand exakt den
    # Original-Wert wieder wegnehmen — unrealistisch bei Value-Noise),
    # aber „kein einziger" wäre ein Bug.
    n_changed_in_mask = int(diff[mask > 0].sum())
    assert n_changed_in_mask > 0, "Quilting hat in der Maske nichts verändert"


def _strip_band_mask(shape: tuple[int, int], tile_px: int, patch_px: int) -> np.ndarray:
    """Bool-Maske der Quilting-Streifen-Bänder (``patch_px`` breit um jede Naht).

    Spiegelt die Streifen-Geometrie in :func:`fill_with_quilting`: jeder
    Streifen ist ``patch_px`` breit, zentriert auf der Naht-Linie
    (``half_patch = patch_px // 2`` in jede Nachbarzelle). Pixel außerhalb
    aller Bänder kann Quilting nie anfassen.
    """
    h, w = shape
    half = patch_px // 2
    band = np.zeros((h, w), dtype=bool)
    for c in range(1, w // tile_px):
        x = c * tile_px
        band[:, x - half : x - half + patch_px] = True
    for r in range(1, h // tile_px):
        y = r * tile_px
        band[y - half : y - half + patch_px, :] = True
    return band


def test_fill_with_quilting_pixels_outside_strips_unchanged() -> None:
    """Pixel außerhalb der Quilting-Streifen-Bänder bleiben bit-identisch.

    Die bleibt aber strikt innerhalb der ``patch_px``-breiten Streifen-Bänder; weit von jeder Naht
    entfernte Pixel sind weiter unangetastet.
    """
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    out = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=42,
    )

    outside_strips = ~_strip_band_mask(composite.shape[:2], tile_px=64, patch_px=24)
    np.testing.assert_array_equal(out[outside_strips], composite[outside_strips])


def test_fill_with_quilting_blend_extends_beyond_seam_mask() -> None:
    """Min-Cut-Verzahnung reicht über die schmale Naht-Maske hinaus.

    Der früher destruktive Mask-Clip warf genau diese Pixel weg und liess
    so zwei harte Maskenkanten stehen. Nach dem Fix müssen Pixel mit
    ``mask == 0`` (aber innerhalb der Streifen-Bänder) verändert sein.
    """
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    out = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=42,
    )

    changed = (out != composite).any(axis=-1)
    changed_outside_mask = int((changed & (mask == 0)).sum())
    assert changed_outside_mask > 0, (
        "Min-Cut-Verzahnung außerhalb der Naht-Maske fehlt — alter "
        "destruktiver Mask-Clip noch aktiv?"
    )


# --- Tests: Determinismus ---------------------------------------------------


def test_fill_with_quilting_deterministic_per_seed() -> None:
    """Zwei Läufe mit identischem Seed liefern bit-identische Outputs."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    out_a = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=123,
    )
    out_b = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=123,
    )

    np.testing.assert_array_equal(out_a, out_b)


def test_fill_with_quilting_different_seeds_differ() -> None:
    """Unterschiedliche Seeds erzeugen sichtbar unterschiedliche Outputs."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    out_a = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=1,
    )
    out_b = fill_with_quilting(
        composite,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=2,
    )

    diff_pixels = int((out_a != out_b).any(axis=-1).sum())
    total = composite.shape[0] * composite.shape[1]
    # Mind. 1% der Pixel sollten sich unterscheiden — Tolerance-Sampling
    # mit num_candidates=50 macht die Wahrscheinlichkeit eines Match
    # praktisch null.
    assert diff_pixels / total > 0.01, (
        f"Seeds 1 und 2 produzieren fast identische Outputs ({diff_pixels}/{total})"
    )


# --- Tests: 1x1-Grid (kein Quilting nötig) ---------------------------------


def test_fill_with_quilting_no_inner_seams_returns_canvas_unchanged() -> None:
    """Wenn der Aufrufer eine leere Maske gibt, bleibt das Canvas identisch.

    Korrespondiert zum 1x1-Grid-Fall im Orchestrator
    (:func:`compose_tiles_q`): keine inneren Nähte, Mask = 0, Quilting
    soll keinen Pixel verändern. Die ``fill_with_quilting``-Schleife
    läuft trotzdem über 0 Streifen — Mask-Clipping ist die Sperre.
    """
    tile = _make_noise_tile(64)
    canvas = np.tile(tile, (1, 1, 1))  # 1x1-Komposit = nur der Tile
    mask = np.zeros(canvas.shape[:2], dtype=np.uint8)

    out = fill_with_quilting(
        canvas,
        mask,
        source_tile=tile,
        tile_h_px=64,
        tile_w_px=64,
        patch_px=24,
        overlap_px=8,
        seed=0,
    )

    np.testing.assert_array_equal(out, canvas)


# --- Tests: Constraint-Verstöße ------------------------------------------


def test_fill_with_quilting_patch_too_large_raises() -> None:
    """``patch_px > min(tile_*) // 2`` → :class:`QuiltError`."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    with pytest.raises(QuiltError, match=r"patch_px"):
        fill_with_quilting(
            composite,
            mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=33,  # > 64 // 2 = 32
            overlap_px=8,
            seed=0,
        )


def test_fill_with_quilting_overlap_too_large_raises() -> None:
    """``patch_px <= 2 * overlap_px`` → :class:`QuiltError`."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    with pytest.raises(QuiltError, match="2 \\* overlap_px"):
        fill_with_quilting(
            composite,
            mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=24,
            overlap_px=12,
            seed=0,
        )


def test_fill_with_quilting_overlap_zero_raises() -> None:
    """``overlap_px <= 0`` → :class:`QuiltError`."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    with pytest.raises(QuiltError, match="overlap_px"):
        fill_with_quilting(
            composite,
            mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=24,
            overlap_px=0,
            seed=0,
        )


def test_fill_with_quilting_wrong_canvas_dtype_raises() -> None:
    """Float-Canvas → :class:`QuiltError`."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)
    bad_canvas = composite.astype(np.float32)

    with pytest.raises(QuiltError, match="uint8"):
        fill_with_quilting(
            bad_canvas,
            mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=24,
            overlap_px=8,
            seed=0,
        )


def test_fill_with_quilting_mask_shape_mismatch_raises() -> None:
    """Mask-Shape != Canvas-Shape → :class:`QuiltError`."""
    tile, composite, _mask = _identity_2x2(h_tile=64, w_tile=64)
    wrong_mask = np.zeros((10, 10), dtype=np.uint8)

    with pytest.raises(QuiltError, match="passt nicht zu canvas-Shape"):
        fill_with_quilting(
            composite,
            wrong_mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=24,
            overlap_px=8,
            seed=0,
        )


def test_fill_with_quilting_canvas_not_multiple_of_tile_raises() -> None:
    """Canvas-Maße müssen Vielfache der Tile-Maße sein."""
    tile = _make_noise_tile(64)
    bad_canvas = np.zeros((100, 128, 3), dtype=np.uint8)  # 100 ist kein Vielfaches von 64
    mask = np.zeros((100, 128), dtype=np.uint8)

    with pytest.raises(QuiltError, match="Vielfaches"):
        fill_with_quilting(
            bad_canvas,
            mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=24,
            overlap_px=8,
            seed=0,
        )


# --- Tests: Cancel ----------------------------------------------------------


def test_fill_with_quilting_cancel_before_run() -> None:
    """Vor-Start gesetztes Cancel → :class:`OperationCancelledError` sofort."""
    tile, composite, mask = _identity_2x2(h_tile=64, w_tile=64)

    token = threading.Event()
    token.set()

    with pytest.raises(OperationCancelledError):
        fill_with_quilting(
            composite,
            mask,
            source_tile=tile,
            tile_h_px=64,
            tile_w_px=64,
            patch_px=24,
            overlap_px=8,
            seed=0,
            cancel_token=token,
        )


# --- Tests: compute_n_patches_per_strip ------------------------------------


def test_compute_n_patches_per_strip_exact_fit() -> None:
    """``axis_len`` ist Vielfaches von ``step`` → erwartete Patch-Anzahl.

    Bei ``patch_px=24, overlap_px=8`` ist ``step=16``. Bei ``axis_len=64``
    laufen die Step-Positionen: 0, 16, 32, 40 (=64-24, bottom-aligned).
    Step-Plan: 0, 16, 32 (cy<40), dann bottom-aligned 40. Vier Patches.
    """
    n = compute_n_patches_per_strip(axis_len=64, patch_px=24, overlap_px=8)
    assert n == 4


def test_compute_n_patches_per_strip_axis_equals_patch() -> None:
    """``axis_len == patch_px`` → genau ein Patch."""
    n = compute_n_patches_per_strip(axis_len=24, patch_px=24, overlap_px=8)
    assert n == 1


def test_compute_n_patches_per_strip_axis_smaller_than_patch() -> None:
    """``axis_len < patch_px`` → degenerierter Fall (ein „Patch" an Position 0)."""
    n = compute_n_patches_per_strip(axis_len=10, patch_px=24, overlap_px=8)
    assert n == 1
