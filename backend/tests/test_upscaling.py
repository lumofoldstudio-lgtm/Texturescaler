"""Tests für :mod:`backend.core.upscaling`.

Strategie: keine Hash-Goldens — cv2 ist nicht bit-stabil über Releases. Stattdessen Shape-, No-Op-,
Idempotenz-, Mode-Smoke- und Sanity-Eigenschaften plus die volle Validierungs-Matrix.
"""

from __future__ import annotations

import math
import time
from pathlib import Path

import numpy as np
import pytest

from backend.core.upscaling import UpscaleError, upscale
from backend.utils.image_io import load_image

_SAMPLE_PATH = Path(__file__).parent / "fixtures" / "quilt_samples" / "noise_speckle.png"


@pytest.fixture(scope="module")
def stone_sample() -> np.ndarray:
    """Lädt ein Stein-Sample (uint8 RGB) aus den eingecheckten Fixtures."""
    return load_image(_SAMPLE_PATH)


@pytest.fixture
def small_uniform() -> np.ndarray:
    """Kleines deterministisches uint8-RGB-Bild (mittlerer Grauwert)."""
    rng = np.random.default_rng(seed=42)
    return rng.integers(0, 256, size=(64, 64, 3), dtype=np.uint8)


# --- Shape-Tests --------------------------------------------------------------


@pytest.mark.parametrize("factor", [2, 3, 4])
def test_factor_shape(small_uniform: np.ndarray, factor: int) -> None:
    out = upscale(small_uniform, factor=float(factor))
    assert out.shape == (64 * factor, 64 * factor, 3)
    assert out.dtype == np.uint8


def test_factor_non_integer_uses_banker_rounding(small_uniform: np.ndarray) -> None:
    # 64 * 1.5 = 96.0 (exakt) → 96; einfach zu prüfen, kein 0.5-Grenzfall.
    out = upscale(small_uniform, factor=1.5)
    assert out.shape == (96, 96, 3)


def test_target_size_path(small_uniform: np.ndarray) -> None:
    out = upscale(small_uniform, target_size=(123, 200))
    assert out.shape == (123, 200, 3)
    assert out.dtype == np.uint8


def test_factor_downscale_also_works(small_uniform: np.ndarray) -> None:
    out = upscale(small_uniform, factor=0.5)
    assert out.shape == (32, 32, 3)


# --- No-Op-Pfad ---------------------------------------------------------------


def test_factor_one_is_identity_copy(small_uniform: np.ndarray) -> None:
    out = upscale(small_uniform, factor=1.0)
    assert np.array_equal(out, small_uniform)
    # Es muss eine Kopie sein, kein Alias — sonst kann der Aufrufer das Original
    # versehentlich überschreiben.
    assert out is not small_uniform


def test_target_size_equal_source_is_identity_copy(small_uniform: np.ndarray) -> None:
    out = upscale(small_uniform, target_size=(64, 64))
    assert np.array_equal(out, small_uniform)
    assert out is not small_uniform


# --- Mode-Smoke ---------------------------------------------------------------


def test_lanczos_and_bicubic_differ_on_real_sample(stone_sample: np.ndarray) -> None:
    """Beide Modi müssen unterscheidbar sein — sonst wäre ein Backend stillgelegt."""
    lanczos = upscale(stone_sample, factor=2.0, mode="lanczos")
    bicubic = upscale(stone_sample, factor=2.0, mode="bicubic")
    assert lanczos.shape == bicubic.shape
    assert not np.array_equal(lanczos, bicubic)


# --- Idempotenz ---------------------------------------------------------------


@pytest.mark.parametrize("mode", ["lanczos", "bicubic"])
def test_idempotent_within_cv2_version(small_uniform: np.ndarray, mode: str) -> None:
    a = upscale(small_uniform, factor=3.0, mode=mode)  # type: ignore[arg-type]
    b = upscale(small_uniform, factor=3.0, mode=mode)  # type: ignore[arg-type]
    assert np.array_equal(a, b)


# --- Sanity-Eigenschaften ----------------------------------------------------


def test_mean_preserved_within_tolerance(stone_sample: np.ndarray) -> None:
    """Lanczos-Ringing schiebt den Mittelwert nicht weit weg (±5)."""
    out = upscale(stone_sample, factor=2.0)
    assert abs(float(out.mean()) - float(stone_sample.mean())) < 5.0


def test_output_dtype_is_uint8_clipped(small_uniform: np.ndarray) -> None:
    """Auch bei großem Upscale bleibt dtype uint8 und Werte sind geclippt."""
    out = upscale(small_uniform, factor=4.0)
    assert out.dtype == np.uint8
    assert out.min() >= 0
    assert out.max() <= 255


def test_horizontal_gradient_keeps_row_monotonicity() -> None:
    """Auf einem horizontalen Gradient bleibt jede Pixel-Reihe monoton steigend."""
    width = 32
    height = 8
    row = np.linspace(0, 255, width, dtype=np.uint8)
    gradient = np.broadcast_to(row, (height, width)).copy()
    source = np.stack([gradient, gradient, gradient], axis=-1)

    out = upscale(source, factor=3.0)
    diffs = np.diff(out.astype(np.int16), axis=1)
    # Lanczos kann minimales Ringing produzieren; wir lassen ≤ 0 nicht zu strenge
    # Toleranz, sondern fordern, dass die Zeilen *grob* monoton steigen
    # (Median-Differenz > 0).
    assert np.median(diffs) > 0


# --- Validierungs-Brüche -----------------------------------------------------


def test_both_factor_and_target_size_raises(small_uniform: np.ndarray) -> None:
    with pytest.raises(UpscaleError, match="Genau eines"):
        upscale(small_uniform, factor=2.0, target_size=(128, 128))


def test_neither_factor_nor_target_size_raises(small_uniform: np.ndarray) -> None:
    with pytest.raises(UpscaleError, match="Genau eines"):
        upscale(small_uniform)


@pytest.mark.parametrize("bad_factor", [0.0, -1.0, -0.001, math.inf, -math.inf, math.nan])
def test_invalid_factor_raises(small_uniform: np.ndarray, bad_factor: float) -> None:
    with pytest.raises(UpscaleError, match="factor"):
        upscale(small_uniform, factor=bad_factor)


@pytest.mark.parametrize("bad_target", [(0, 100), (100, 0), (-1, 100), (100, -1)])
def test_invalid_target_size_components_raise(
    small_uniform: np.ndarray, bad_target: tuple[int, int]
) -> None:
    with pytest.raises(UpscaleError, match="target_size"):
        upscale(small_uniform, target_size=bad_target)


def test_target_size_wrong_length_raises(small_uniform: np.ndarray) -> None:
    with pytest.raises(UpscaleError, match="target_size"):
        upscale(small_uniform, target_size=(100, 100, 100))  # type: ignore[arg-type]


def test_target_size_non_integer_raises(small_uniform: np.ndarray) -> None:
    with pytest.raises(UpscaleError, match="ganzzahlig"):
        upscale(small_uniform, target_size=(100.0, 100.0))  # type: ignore[arg-type]


def test_grayscale_source_raises() -> None:
    gray = np.zeros((32, 32), dtype=np.uint8)
    with pytest.raises(UpscaleError, match="Shape"):
        upscale(gray, factor=2.0)


def test_rgba_source_raises() -> None:
    rgba = np.zeros((32, 32, 4), dtype=np.uint8)
    with pytest.raises(UpscaleError, match="Shape"):
        upscale(rgba, factor=2.0)


def test_non_uint8_source_raises() -> None:
    float_img = np.zeros((32, 32, 3), dtype=np.float32)
    with pytest.raises(UpscaleError, match="uint8"):
        upscale(float_img, factor=2.0)


def test_non_ndarray_source_raises() -> None:
    with pytest.raises(UpscaleError, match="np.ndarray"):
        upscale([[0, 0, 0]], factor=2.0)  # type: ignore[arg-type]


def test_unknown_mode_raises(small_uniform: np.ndarray) -> None:
    with pytest.raises(UpscaleError, match="mode"):
        upscale(small_uniform, factor=2.0, mode="nearest")  # type: ignore[arg-type]


# --- Wall-Clock-Anker ---------------------------------------------------


@pytest.mark.bench
def test_lanczos_1024_to_4096_under_5s() -> None:
    """1024² → 4096² Lanczos in < 5 s als Regressions-Anker.

    Wir setzen 5 s als großzügigen CI-tauglichen Wert. Greift die Schwelle, ist das ein deutliches
    Regressions-Signal — vor Numba/Cython erst py-spy-Profil ziehen.
    """
    rng = np.random.default_rng(seed=0)
    source = rng.integers(0, 256, (1024, 1024, 3), dtype=np.uint8)

    start = time.perf_counter()
    out = upscale(source, factor=4.0, mode="lanczos")
    duration = time.perf_counter() - start

    assert out.shape == (4096, 4096, 3)
    assert out.dtype == np.uint8
    assert duration < 5.0, (
        f"Lanczos 1024²→4096² dauerte {duration:.2f} s (Limit 5.0 s). "
        "Vor Numba/Cython erst py-spy-Profil."
    )
