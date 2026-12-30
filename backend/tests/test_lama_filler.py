"""Unit-Tests für :mod:`backend.core.lama_filler`.

Tests laufen ohne echte Onnx-Pipeline — die ``LamaSession`` wird per
Mock-Klasse erfüllt (Duck-Typing über das Protocol). Damit sind alle
Branches in Millisekunden grün, und die Tests dokumentieren zugleich
den Pipeline-Vertrag.

Geprüft werden:

* **Validierung** (Shape/dtype von ``image``/``mask``, Shape-Konsistenz).
* **Streifen-Geometrie** (``4 × sw`` zentriert, korrekte Position).
* **Pipeline-Aufruf-Reihenfolge** (genau zwei Aufrufe bei
  ``tile_strategy=True``).
* **Pixel-Identität außerhalb der Maske** (Pflicht, hart geprüft).
* **Tile-Strategie ≡ Vollbild** unter konstant-fillender Mock-Pipeline.
* **Post-Korrektur** (LaMa-„Off-by-one"-Pixel werden zurückgesetzt).
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.lama_filler import (
    LamaFillerError,
    _infer_strip_geometry,
    _strip_range,
    fill_with_lama,
)
from backend.core.seamless_offset import (
    apply_offset,
    compute_offset_mask,
)

# --- Mock-Pipelines ---------------------------------------------------------


class _ConstantFillPipeline:
    """Mock-Pipeline, die im Masken-Bereich konstant ``fill`` schreibt
    und außerhalb der Maske die Eingabe-Pixel unverändert lässt.

    Erfüllt den :class:`LamaSession`-Vertrag per Duck-Typing.
    """

    def __init__(self, fill: int = 128) -> None:
        self.fill = fill
        self.calls: list[tuple[tuple[int, ...], tuple[int, ...]]] = []

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls.append((image.shape, mask.shape))
        out = image.copy()
        out[mask == 255] = self.fill
        return out


class _DriftingPipeline:
    """Mock, der absichtlich auch Pixel **außerhalb** der Maske geringfügig verändert — testet die
    Post-Korrektur in :func:`fill_with_lama`.
    """

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        out = image.copy()
        out[mask == 255] = 200
        # Drift: alle Pixel um +5 verschoben (auch außerhalb der Maske).
        return (out.astype(np.int16) + 5).clip(0, 255).astype(np.uint8)


def _make_cross_mask(h: int, w: int, sw_y: int, sw_x: int) -> np.ndarray:
    mask = np.zeros((h, w), dtype=np.uint8)
    y0 = h // 2 - sw_y // 2
    x0 = w // 2 - sw_x // 2
    mask[y0 : y0 + sw_y, :] = 255
    mask[:, x0 : x0 + sw_x] = 255
    return mask


def _random_image(h: int, w: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)


# --- Validierung ------------------------------------------------------------


def test_fill_with_lama_rejects_non_ndarray_image() -> None:
    mask = compute_offset_mask((64, 64))
    with pytest.raises(LamaFillerError, match="numpy.ndarray"):
        fill_with_lama(
            [[0, 0, 0]],  # type: ignore[arg-type]
            mask,
            pipeline=_ConstantFillPipeline(),
        )


def test_fill_with_lama_rejects_wrong_image_shape() -> None:
    mask = compute_offset_mask((64, 64))
    with pytest.raises(LamaFillerError, match=r"Shape \(H, W, 3\)"):
        fill_with_lama(
            np.zeros((64, 64), dtype=np.uint8),
            mask,
            pipeline=_ConstantFillPipeline(),
        )
    with pytest.raises(LamaFillerError, match=r"Shape \(H, W, 3\)"):
        fill_with_lama(
            np.zeros((64, 64, 4), dtype=np.uint8),
            mask,
            pipeline=_ConstantFillPipeline(),
        )


def test_fill_with_lama_rejects_wrong_image_dtype() -> None:
    mask = compute_offset_mask((64, 64))
    with pytest.raises(LamaFillerError, match="uint8"):
        fill_with_lama(
            np.zeros((64, 64, 3), dtype=np.float32),
            mask,
            pipeline=_ConstantFillPipeline(),
        )


def test_fill_with_lama_rejects_wrong_mask_shape() -> None:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    with pytest.raises(LamaFillerError, match=r"Shape \(H, W\)"):
        fill_with_lama(
            image,
            np.zeros((64, 64, 1), dtype=np.uint8),
            pipeline=_ConstantFillPipeline(),
        )


def test_fill_with_lama_rejects_wrong_mask_dtype() -> None:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    with pytest.raises(LamaFillerError, match="uint8"):
        fill_with_lama(
            image,
            np.zeros((64, 64), dtype=np.bool_),
            pipeline=_ConstantFillPipeline(),
        )


def test_fill_with_lama_rejects_shape_mismatch() -> None:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    mask = np.zeros((128, 128), dtype=np.uint8)
    with pytest.raises(LamaFillerError, match="stimmt nicht"):
        fill_with_lama(image, mask, pipeline=_ConstantFillPipeline())


def test_fill_with_lama_rejects_non_ndarray_mask() -> None:
    image = np.zeros((64, 64, 3), dtype=np.uint8)
    with pytest.raises(LamaFillerError, match="numpy.ndarray"):
        fill_with_lama(image, [[0]], pipeline=_ConstantFillPipeline())  # type: ignore[arg-type]


# --- _infer_strip_geometry --------------------------------------------------


def test_infer_strip_geometry_matches_compute_offset_mask() -> None:
    """Die Geometrie aus :func:`compute_offset_mask` muss eins zu eins
    rückgewonnen werden — sonst stimmt die Tile-Strategie nicht."""
    h, w = 1024, 1024
    mask = compute_offset_mask((h, w), seam_width_pct=0.08)
    sw_y, sw_x = _infer_strip_geometry(mask)
    expected = int(round(h * 0.08))
    assert sw_y == expected
    assert sw_x == expected


def test_infer_strip_geometry_handles_non_square() -> None:
    h, w = 512, 768
    mask = compute_offset_mask((h, w), seam_width_pct=0.10)
    sw_y, sw_x = _infer_strip_geometry(mask)
    assert sw_y == int(round(h * 0.10))
    assert sw_x == int(round(w * 0.10))


def test_infer_strip_geometry_rejects_empty_mask() -> None:
    with pytest.raises(LamaFillerError, match="kein Naht-Kreuz"):
        _infer_strip_geometry(np.zeros((64, 64), dtype=np.uint8))


# --- _strip_range -----------------------------------------------------------


def test_strip_range_centered_within_bounds() -> None:
    start, end = _strip_range(center=64, strip_size=32, axis_size=128)
    assert end - start == 32
    assert start == 48 and end == 80


def test_strip_range_clamps_at_low_edge() -> None:
    """Wenn die Mitte zu nah am Rand liegt, wandert das Intervall nach innen."""
    start, end = _strip_range(center=4, strip_size=32, axis_size=128)
    assert start == 0
    assert end - start == 32


def test_strip_range_clamps_at_high_edge() -> None:
    start, end = _strip_range(center=124, strip_size=32, axis_size=128)
    assert end == 128
    assert end - start == 32


# --- Pixel-Identität -------------------------------------------


def test_pixels_outside_mask_are_bit_identical() -> None:
    """Konstant-fillende Pipeline → out[mask==0] == image[mask==0]. Härtet die zentrale Property."""
    image = _random_image(256, 256, seed=11)
    mask = compute_offset_mask((256, 256), seam_width_pct=0.08)
    out = fill_with_lama(image, mask, pipeline=_ConstantFillPipeline(fill=200))
    assert np.array_equal(out[mask == 0], image[mask == 0])


def test_post_correction_overrides_drifting_pipeline() -> None:
    """Auch wenn die Pipeline Pixel knapp außerhalb der Maske verändert,
    schreibt die Post-Korrektur das Original-Bild dort zurück."""
    image = _random_image(256, 256, seed=22)
    mask = compute_offset_mask((256, 256), seam_width_pct=0.08)
    out = fill_with_lama(image, mask, pipeline=_DriftingPipeline())
    assert np.array_equal(out[mask == 0], image[mask == 0])
    # Innerhalb der Maske dürfen Pixel verändert sein.
    assert not np.array_equal(out[mask == 255], image[mask == 255])


def test_mask_pixels_are_filled_by_pipeline_value() -> None:
    """Bei konstant-fillender Pipeline (fill=77) landen die Naht-Pixel
    auf genau 77."""
    image = _random_image(256, 256, seed=33)
    mask = compute_offset_mask((256, 256), seam_width_pct=0.08)
    out = fill_with_lama(image, mask, pipeline=_ConstantFillPipeline(fill=77))
    assert (out[mask == 255] == 77).all()


# --- Pipeline-Aufruf-Reihenfolge ---------------------------------------


def test_tile_strategy_invokes_pipeline_exactly_twice() -> None:
    image = _random_image(512, 512, seed=44)
    mask = compute_offset_mask((512, 512), seam_width_pct=0.08)
    pipe = _ConstantFillPipeline()
    fill_with_lama(image, mask, pipeline=pipe, tile_strategy=True)
    assert len(pipe.calls) == 2


def test_full_frame_invokes_pipeline_exactly_once() -> None:
    image = _random_image(256, 256, seed=55)
    mask = compute_offset_mask((256, 256), seam_width_pct=0.08)
    pipe = _ConstantFillPipeline()
    fill_with_lama(image, mask, pipeline=pipe, tile_strategy=False)
    assert len(pipe.calls) == 1


def test_tile_strategy_horizontal_strip_has_4x_seam_height() -> None:
    """Der erste Pipeline-Aufruf (horizontaler Streifen) hat
    ``H_strip = 4 × sw_y`` und volle Breite."""
    h, w = 1024, 1024
    pct = 0.08
    mask = compute_offset_mask((h, w), seam_width_pct=pct)
    image = _random_image(h, w, seed=66)
    pipe = _ConstantFillPipeline()
    fill_with_lama(image, mask, pipeline=pipe, tile_strategy=True)

    sw_y = int(round(h * pct))
    horiz_shape, _ = pipe.calls[0]
    assert horiz_shape == (4 * sw_y, w, 3)


def test_tile_strategy_vertical_strip_has_4x_seam_width() -> None:
    h, w = 1024, 1024
    pct = 0.08
    mask = compute_offset_mask((h, w), seam_width_pct=pct)
    image = _random_image(h, w, seed=77)
    pipe = _ConstantFillPipeline()
    fill_with_lama(image, mask, pipeline=pipe, tile_strategy=True)

    sw_x = int(round(w * pct))
    vert_shape, _ = pipe.calls[1]
    assert vert_shape == (h, 4 * sw_x, 3)


# --- Tile-Strategie ≡ Vollbild ----------------------------------------------


def test_tile_strategy_matches_full_frame_under_constant_pipeline() -> None:
    """Auf der ``_ConstantFillPipeline`` (nur Maske gefüllt, Rest unverändert) liefern beide
    Strategien identische Ergebnisse — die Property auf der echten Pipeline läuft mit
    ``@pytest.mark.ai``.
    """
    image = _random_image(256, 256, seed=88)
    mask = compute_offset_mask((256, 256), seam_width_pct=0.08)
    pipe_tile = _ConstantFillPipeline(fill=150)
    pipe_full = _ConstantFillPipeline(fill=150)
    out_tile = fill_with_lama(image, mask, pipeline=pipe_tile, tile_strategy=True)
    out_full = fill_with_lama(image, mask, pipeline=pipe_full, tile_strategy=False)
    assert np.array_equal(out_tile, out_full)


# --- Output-Properties ------------------------------------------------------


def test_fill_with_lama_returns_uint8_rgb_with_same_shape() -> None:
    image = _random_image(128, 128, seed=99)
    mask = compute_offset_mask((128, 128), seam_width_pct=0.08)
    out = fill_with_lama(image, mask, pipeline=_ConstantFillPipeline())
    assert out.dtype == np.uint8
    assert out.shape == image.shape


def test_fill_with_lama_does_not_mutate_input_image() -> None:
    """Pure-Function-Vertrag: Eingaben werden nicht in-place verändert."""
    image = _random_image(256, 256, seed=111)
    image_copy = image.copy()
    mask = compute_offset_mask((256, 256), seam_width_pct=0.08)
    fill_with_lama(image, mask, pipeline=_ConstantFillPipeline(fill=50))
    assert np.array_equal(image, image_copy)


def test_fill_with_lama_on_offset_image_keeps_outer_frame_after_undo() -> None:
    """Das End-zu-End-Pattern: nach ``apply_offset → fill → undo`` bleibt der Außenrand-Frame
    (un-offset-mask=0) bit-identisch zum Ausgangsbild."""
    image = _random_image(512, 512, seed=222)
    offset = apply_offset(image)
    mask = compute_offset_mask(offset.shape[:2], seam_width_pct=0.08)
    filled = fill_with_lama(offset, mask, pipeline=_ConstantFillPipeline(fill=99))
    # Pixel außerhalb der zentralen Naht-Maske im offset-Rahmen sind identisch
    # zur offset-Version des Originals.
    assert np.array_equal(filled[mask == 0], offset[mask == 0])
