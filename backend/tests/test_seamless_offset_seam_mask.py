"""Tests für die Erweiterung von :mod:`backend.core.seamless_offset`.

Deckt Validierung, Schwellwert-Binarisierung und Bypass-Pfad
(``seam_mask is not None`` → kein Offset-Roundtrip) ab. Pure-Tests mit
Mock-Pipeline; kein LaMa-Cache, kein File-IO.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from backend.core.seamless_offset import (
    DEFAULT_SEAM_WIDTH_PCT,
    MIN_SIDE_PX,
    OffsetError,
    _binarize_seam_mask,
    _validate_seam_mask,
    generate_seamless_tile,
)

# --- Mock-Pipeline -----------------------------------------------------------


class _ConstantFillPipeline:
    """Mock-LamaSession: füllt Maske mit konstantem Wert, lässt Außen-
    pixel unangetastet. Dupliziert aus ``test_seamless_offset.py`` —
    bewusst, um Test-Module zu entkoppeln."""

    def __init__(self, fill: int = 128) -> None:
        self.fill = fill
        self.calls: list[dict[str, Any]] = []

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls.append(
            {
                "image": image.copy(),
                "mask": mask.copy(),
                "image_shape": image.shape,
                "mask_shape": mask.shape,
            }
        )
        out = image.copy()
        out[mask == 255] = self.fill
        return out


def _make_random_sample(h: int, w: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)


def _make_grid_mask(stripes: tuple[int, ...] = (170, 330)) -> np.ndarray:
    """Erzeugt eine 512²-Grid-Maske mit vertikalen Streifen.

    Der ``stripes``-Tupel listet die linken Start-Spalten der Streifen; jeder Streifen ist 10 px
    breit. Default: ``x=170..180`` und ``x=330..340`` (≈ 1/3 und 2/3 von 512) — passend zum
    Composer-Grid-Use-Case.
    """
    mask = np.zeros((MIN_SIDE_PX, MIN_SIDE_PX), dtype=np.uint8)
    for x0 in stripes:
        mask[:, x0 : x0 + 10] = 255
    return mask


# --- _validate_seam_mask ----------------------------------------------------


def test_validate_seam_mask_accepts_valid_512x512_uint8() -> None:
    mask = np.zeros((512, 512), dtype=np.uint8)
    mask[:, 256] = 255
    _validate_seam_mask(mask)


def test_validate_seam_mask_rejects_not_ndarray() -> None:
    with pytest.raises(OffsetError, match="numpy.ndarray"):
        _validate_seam_mask([[0] * 512] * 512)  # type: ignore[arg-type]


def test_validate_seam_mask_rejects_wrong_ndim() -> None:
    mask3d = np.zeros((512, 512, 3), dtype=np.uint8)
    with pytest.raises(OffsetError, match="Graustufen"):
        _validate_seam_mask(mask3d)


def test_validate_seam_mask_rejects_wrong_dtype() -> None:
    mask_float = np.zeros((512, 512), dtype=np.float32)
    with pytest.raises(OffsetError, match="uint8"):
        _validate_seam_mask(mask_float)


@pytest.mark.parametrize("shape", [(256, 256), (1024, 1024), (512, 256), (256, 512)])
def test_validate_seam_mask_rejects_wrong_shape(shape: tuple[int, int]) -> None:
    mask = np.zeros(shape, dtype=np.uint8)
    with pytest.raises(OffsetError, match=r"\(512, 512\)"):
        _validate_seam_mask(mask)


# --- _binarize_seam_mask ----------------------------------------------------


def test_binarize_seam_mask_threshold_128() -> None:
    """Werte ``>= 128`` → 255, ``< 128`` → 0. Stille Konvertierung."""
    src = np.array([[0, 64, 127, 128, 192, 255]], dtype=np.uint8)
    out = _binarize_seam_mask(src)
    assert out.dtype == np.uint8
    assert out.tolist() == [[0, 0, 0, 255, 255, 255]]


def test_binarize_seam_mask_only_values_0_or_255() -> None:
    rng = np.random.default_rng(7)
    src = rng.integers(0, 256, size=(64, 64), dtype=np.uint8)
    out = _binarize_seam_mask(src)
    assert set(np.unique(out).tolist()).issubset({0, 255})


def test_binarize_seam_mask_rejects_empty_after_threshold() -> None:
    """Alle Pixel < 128 → nach Schwellwert leer → OffsetError."""
    src = np.full((64, 64), 100, dtype=np.uint8)  # alle < 128
    with pytest.raises(OffsetError, match="leer"):
        _binarize_seam_mask(src)


def test_binarize_seam_mask_accepts_full_mask() -> None:
    """Maske komplett ≥ 128 ist legitim (Test-Case ``alles inpainten``)."""
    src = np.full((64, 64), 200, dtype=np.uint8)
    out = _binarize_seam_mask(src)
    assert (out == 255).all()


# --- generate_seamless_tile: Default-Pfad bit-identisch ---------------------


def test_seam_mask_none_is_bit_identical_to_default() -> None:
    """Mock-Pipeline garantiert Determinismus."""
    pipe_a = _ConstantFillPipeline(fill=150)
    pipe_b = _ConstantFillPipeline(fill=150)
    pipe_c = _ConstantFillPipeline(fill=150)
    sample = _make_random_sample(256, 256, seed=42)

    out_no_arg = generate_seamless_tile(sample, source_cm=(60.0, 60.0), pipeline=pipe_a, seed=1)
    out_explicit_none = generate_seamless_tile(
        sample, source_cm=(60.0, 60.0), pipeline=pipe_b, seed=1, seam_mask=None
    )
    # Drittaufruf mit einem unabhängigen Sample-Copy stellt sicher, dass
    # die Pipeline nicht versehentlich das Sample mutiert.
    out_repeated = generate_seamless_tile(
        sample.copy(), source_cm=(60.0, 60.0), pipeline=pipe_c, seed=1
    )

    assert np.array_equal(out_no_arg, out_explicit_none)
    assert np.array_equal(out_no_arg, out_repeated)


# --- generate_seamless_tile: Validierungs-Pfade (Orchestrator-Level) --------


def test_generate_seamless_tile_rejects_seam_mask_wrong_shape() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=1)
    bad_mask = np.zeros((256, 256), dtype=np.uint8)
    bad_mask[:, 128] = 255
    with pytest.raises(OffsetError, match=r"\(512, 512\)"):
        generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1, seam_mask=bad_mask)
    assert pipe.calls == []


def test_generate_seamless_tile_rejects_seam_mask_wrong_dtype() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=2)
    bad_mask = np.zeros((512, 512), dtype=np.float32)
    with pytest.raises(OffsetError, match="uint8"):
        generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1, seam_mask=bad_mask)
    assert pipe.calls == []


def test_generate_seamless_tile_rejects_seam_mask_wrong_ndim() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=3)
    bad_mask = np.zeros((512, 512, 3), dtype=np.uint8)
    with pytest.raises(OffsetError, match="Graustufen"):
        generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1, seam_mask=bad_mask)
    assert pipe.calls == []


def test_generate_seamless_tile_rejects_seam_mask_not_ndarray() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=4)
    with pytest.raises(OffsetError, match="numpy.ndarray"):
        generate_seamless_tile(
            sample,
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
            seam_mask=[[0] * 512] * 512,  # type: ignore[arg-type]
        )
    assert pipe.calls == []


def test_generate_seamless_tile_rejects_seam_mask_empty_after_threshold() -> None:
    """Maske mit allen Pixeln < 128 wird nach Schwelle leer → OffsetError."""
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=5)
    near_zero_mask = np.full((512, 512), 50, dtype=np.uint8)
    with pytest.raises(OffsetError, match="leer"):
        generate_seamless_tile(
            sample, (60.0, 60.0), pipeline=pipe, seed=1, seam_mask=near_zero_mask
        )
    assert pipe.calls == []


# --- generate_seamless_tile: Schwellwert-Pfad ---------------------------------


def test_generate_seamless_tile_seam_mask_binarizes_grayscale() -> None:
    """Eine Graustufen-Eingangsmaske kommt in der Pipeline als binäre {0, 255}-Maske an — Schwellwert
    128."""
    pipe = _ConstantFillPipeline(fill=42)
    sample = _make_random_sample(256, 256, seed=6)

    gray_mask = np.zeros((512, 512), dtype=np.uint8)
    gray_mask[:, 100:110] = 64  # < 128 → wird zu 0
    gray_mask[:, 200:210] = 192  # >= 128 → wird zu 255
    gray_mask[:, 300:310] = 255  # >= 128 → bleibt 255

    generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1, seam_mask=gray_mask)

    assert len(pipe.calls) == 1
    received_mask = pipe.calls[0]["mask"]
    assert set(np.unique(received_mask).tolist()).issubset({0, 255})
    # 64er-Streifen muss zu 0 geworden sein, 192er- und 255er-Streifen zu 255.
    assert (received_mask[:, 100:110] == 0).all()
    assert (received_mask[:, 200:210] == 255).all()
    assert (received_mask[:, 300:310] == 255).all()


# --- generate_seamless_tile: Bypass-Pfad -------------------------------


def test_seam_mask_bypasses_offset_roundtrip() -> None:
    pipe = _ConstantFillPipeline(fill=42)
    sample = _make_random_sample(512, 512, seed=7)

    grid_mask = _make_grid_mask(stripes=(170, 330))

    out = generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1, seam_mask=grid_mask)
    assert out.shape == (512, 512, 3)
    # Pipeline-Call erhält das **resamplete** Sample (hier 512² == 512²,
    # also identisch zur Eingabe) — **nicht** das offset-verschobene.
    received_image = pipe.calls[0]["image"]
    assert np.array_equal(received_image, sample), (
        "Pipeline darf das Sample nicht offset-verschieben, wenn seam_mask gesetzt ist."
    )
    # Output: Pixel an Maske=255 sind Filler-Wert (42, alle Kanäle).
    # Pixel an Maske=0 sind bit-identisch zur Eingabe.
    assert (out[grid_mask == 255] == 42).all()
    assert np.array_equal(out[grid_mask == 0], sample[grid_mask == 0])


def test_seam_mask_ignores_seam_width_pct() -> None:
    """Bei aktiver ``seam_mask`` wird ``seam_width_pct`` ignoriert — zwei Aufrufe mit
    unterschiedlichen Werten liefern identisches Output."""
    sample = _make_random_sample(512, 512, seed=8)
    grid_mask = _make_grid_mask()

    pipe_a = _ConstantFillPipeline(fill=99)
    pipe_b = _ConstantFillPipeline(fill=99)
    out_a = generate_seamless_tile(
        sample,
        (60.0, 60.0),
        pipeline=pipe_a,
        seed=1,
        seam_width_pct=0.04,
        seam_mask=grid_mask,
    )
    out_b = generate_seamless_tile(
        sample,
        (60.0, 60.0),
        pipeline=pipe_b,
        seed=1,
        seam_width_pct=0.15,
        seam_mask=grid_mask,
    )
    assert np.array_equal(out_a, out_b)


def test_seam_mask_default_seam_width_pct_does_not_trigger_debug_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Wenn ``seam_width_pct`` am Default bleibt, soll kein ``logger.debug``-Vermerk produziert
    werden."""
    sample = _make_random_sample(512, 512, seed=9)
    grid_mask = _make_grid_mask()
    pipe = _ConstantFillPipeline()

    with caplog.at_level("DEBUG", logger="backend.core.seamless_offset"):
        generate_seamless_tile(
            sample,
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
            seam_width_pct=DEFAULT_SEAM_WIDTH_PCT,
            seam_mask=grid_mask,
        )
    assert "seam_width_pct" not in caplog.text


def test_seam_mask_non_default_seam_width_pct_triggers_debug_log(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Bei abweichendem ``seam_width_pct`` + aktiver ``seam_mask`` soll ein ``logger.debug``-Vermerk
    dokumentieren, dass der Wert ignoriert wird (kein Warning, nur Debug)."""
    sample = _make_random_sample(512, 512, seed=10)
    grid_mask = _make_grid_mask()
    pipe = _ConstantFillPipeline()

    with caplog.at_level("DEBUG", logger="backend.core.seamless_offset"):
        generate_seamless_tile(
            sample,
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
            seam_width_pct=0.10,
            seam_mask=grid_mask,
        )
    assert "seam_width_pct" in caplog.text
    assert "ignoriert" in caplog.text
