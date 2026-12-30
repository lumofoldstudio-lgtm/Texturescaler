"""Unit-Tests für :mod:`backend.core.tile_compose_q`.

Pure-Function-Tests gegen den Quilting-Naht-Filler. Reuse der
Grid-Komposition aus :mod:`backend.core.tile_compose` ist sichtbar in
:func:`compose_tiles_q`; die hiesigen Tests fokussieren auf die Pipeline-
Verkettung und die Schicht-Trennung (keine LaMa-Imports).
"""

from __future__ import annotations

import inspect

import numpy as np
import pytest

from backend.core.quilting import QuiltError
from backend.core.seamless_offset import OffsetError
from backend.core.tile_compose import CellSpec, compose_grid
from backend.core.tile_compose_q import MAX_COMPOSITE_PX, compose_tiles_q

# --- Fixtures ----------------------------------------------------------------


def _noise_tile(size: int = 64, seed: int = 0) -> np.ndarray:
    """Liefert ein ``size x size x 3`` ``uint8``-Sample mit Value-Noise."""
    rng = np.random.default_rng(seed)
    coarse = rng.integers(40, 220, size=(size // 8, size // 8, 3), dtype=np.uint8)
    coarse = np.kron(coarse, np.ones((8, 8, 1), dtype=np.uint8))[:size, :size]
    fine = rng.integers(-20, 20, size=(size, size, 3), dtype=np.int16)
    out = np.clip(coarse.astype(np.int16) + fine, 0, 255).astype(np.uint8)
    return out


def _layout_2x2() -> list[CellSpec]:
    return [
        CellSpec(row=0, col=0),
        CellSpec(row=0, col=1, flip_x=True),
        CellSpec(row=1, col=0, flip_y=True),
        CellSpec(row=1, col=1, flip_x=True, flip_y=True),
    ]


# --- Tests: Smoke-Pfad ------------------------------------------------------


def test_compose_tiles_q_2x2_returns_correct_shape() -> None:
    """2x2-Komposit hat ``(2*H_tile, 2*W_tile, 3)``."""
    tile = _noise_tile(64)

    out = compose_tiles_q(
        tile,
        _layout_2x2(),
        seam_width_px=12,
        patch_px=24,
        overlap_px=8,
        seed=42,
    )

    assert out.shape == (128, 128, 3)
    assert out.dtype == np.uint8


def test_compose_tiles_q_1x1_equals_grid_no_quilting() -> None:
    """1x1-Grid hat keine inneren Nähte → Output == ``compose_grid``-Output."""
    tile = _noise_tile(64)
    layout = [CellSpec(row=0, col=0)]

    out = compose_tiles_q(
        tile,
        layout,
        seam_width_px=12,
        patch_px=24,
        overlap_px=8,
        seed=42,
    )
    expected = compose_grid(tile, layout)

    np.testing.assert_array_equal(out, expected)


def test_compose_tiles_q_non_identity_cell_keeps_voids() -> None:
    """Eine fein-gedrehte Zelle behält ihre schwarzen Eck-Voids im Komposit (``fill_voids=False``,
    Parität zur KI-Compose). Das Füllen ist ein expliziter Per-Zellen-Schritt (``POST
    /tiles-q-cell-fill``)."""
    tile = _noise_tile(64)
    layout = [CellSpec(row=0, col=0, fine_angle_deg=30.0)]

    out = compose_tiles_q(tile, layout, seam_width_px=12, patch_px=24, overlap_px=8, seed=0)

    # 30deg-Drehung um die Zellmitte schiebt die Ecke (0,0) aus dem Inhalt
    # heraus → schwarzer Void-Pixel (cv2.warpAffine-Border = 0).
    assert (out[0, 0] == 0).all(), "fein-gedrehte Zelle müsste Eck-Void behalten"


def test_compose_tiles_q_deterministic_per_seed() -> None:
    """Gleicher Seed → bit-identisches Resultat (Reproduzierbarkeit)."""
    tile = _noise_tile(64)
    layout = _layout_2x2()

    a = compose_tiles_q(tile, layout, seam_width_px=12, patch_px=24, overlap_px=8, seed=7)
    b = compose_tiles_q(tile, layout, seam_width_px=12, patch_px=24, overlap_px=8, seed=7)

    np.testing.assert_array_equal(a, b)


def test_compose_tiles_q_different_seeds_differ() -> None:
    """Verschiedene Seeds → sichtbar unterschiedliche Outputs."""
    tile = _noise_tile(64)
    layout = _layout_2x2()

    a = compose_tiles_q(tile, layout, seam_width_px=12, patch_px=24, overlap_px=8, seed=1)
    b = compose_tiles_q(tile, layout, seam_width_px=12, patch_px=24, overlap_px=8, seed=99)

    diff_pixels = int((a != b).any(axis=-1).sum())
    assert diff_pixels > 100, f"Seed-Wechsel zeigt kaum Wirkung ({diff_pixels} px)"


# --- Tests: Vertragsbrüche -------------------------------------------------


def test_compose_tiles_q_empty_layout_raises() -> None:
    """Leeres Layout → :class:`OffsetError`."""
    tile = _noise_tile(64)
    with pytest.raises(OffsetError, match="layout"):
        compose_tiles_q(tile, [], seam_width_px=12, patch_px=24, overlap_px=8, seed=0)


def test_compose_tiles_q_wrong_tile_dtype_raises() -> None:
    """Float-Tile → :class:`OffsetError`."""
    bad_tile = _noise_tile(64).astype(np.float32)
    with pytest.raises(OffsetError, match="uint8"):
        compose_tiles_q(
            bad_tile,
            _layout_2x2(),
            seam_width_px=12,
            patch_px=24,
            overlap_px=8,
            seed=0,
        )


def test_compose_tiles_q_exceeds_composite_limit_raises() -> None:
    """Komposit > ``MAX_COMPOSITE_PX`` → :class:`OffsetError`."""
    # MAX_COMPOSITE_PX = 4096. Tile 1024 x 1024, 5x5-Grid = 5120 x 5120.
    tile = _noise_tile(64)  # klein, wir testen nur die Layout-Bound
    layout = [CellSpec(row=r, col=c) for r in range(80) for c in range(80)]
    # 80 * 64 = 5120 > 4096

    with pytest.raises(OffsetError, match=str(MAX_COMPOSITE_PX)):
        compose_tiles_q(
            tile,
            layout,
            seam_width_px=12,
            patch_px=24,
            overlap_px=8,
            seed=0,
        )


def test_compose_tiles_q_patch_too_large_raises() -> None:
    """``patch_px > tile_*//2`` → :class:`QuiltError` (durchgereicht aus Filler)."""
    tile = _noise_tile(64)
    with pytest.raises(QuiltError, match="patch_px"):
        compose_tiles_q(
            tile,
            _layout_2x2(),
            seam_width_px=12,
            patch_px=40,  # > 64 // 2
            overlap_px=8,
            seed=0,
        )


# --- Tests: Schicht-Trennung -------------------------------------------------


def _module_import_lines(module: object) -> list[str]:
    """Liefert alle ``import``/``from``-Statements eines Moduls (ohne Docstrings/Code)."""
    src = inspect.getsource(module)
    lines = []
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith("import ") or stripped.startswith("from "):
            lines.append(stripped)
    return lines


def test_compose_tiles_q_module_does_not_import_lama() -> None:
    """:mod:`tile_compose_q` darf KEINE ``lama_*``-Imports haben.

    Wenn Code driftet (z. B. jemand fügt einen LaMa-Fallback ein), bricht dieser Test.
    """
    import backend.core.tile_compose_q as mod

    import_lines = _module_import_lines(mod)
    for line in import_lines:
        assert "lama" not in line.lower(), (
            f"tile_compose_q hat einen LaMa-Import — Schicht-Bruch: {line}"
        )


def test_quilting_filler_does_not_import_lama() -> None:
    """Gleiche Schicht-Prüfung für das Filler-Modul."""
    import backend.core.quilting_filler as mod

    import_lines = _module_import_lines(mod)
    for line in import_lines:
        assert "lama" not in line.lower(), (
            f"quilting_filler hat einen LaMa-Import — Schicht-Bruch: {line}"
        )
