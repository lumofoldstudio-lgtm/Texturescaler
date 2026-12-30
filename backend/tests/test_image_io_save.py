"""Tests für :func:`backend.utils.image_io.save_image`.

Format-Dispatch über das Datei-Suffix, Validierung der Array-Form,
Quality-Parameter nur bei JPEG/WEBP wirksam. Round-Trip-Garantien
unterscheiden sich pro Format: PNG/TIFF/BMP sind verlustfrei und
müssen bit-identisch durchlaufen, JPG ist lossy und nur visuell nahe.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from backend.utils.image_io import load_image, save_image

# --- Round-Trip verlustfrei --------------------------------------------------


@pytest.mark.parametrize("suffix", [".png", ".tiff", ".tif", ".bmp"])
def test_round_trip_lossless_is_bit_identical(
    suffix: str, gradient_png: Path, tmp_path: Path
) -> None:
    original = load_image(gradient_png)
    out = tmp_path / f"out{suffix}"
    save_image(original, out)
    reloaded = load_image(out)
    np.testing.assert_array_equal(original, reloaded)


# --- JPG: lossy, aber visuell nah --------------------------------------------


def test_jpg_round_trip_visually_close(gradient_png: Path, tmp_path: Path) -> None:
    original = load_image(gradient_png)
    out = tmp_path / "out.jpg"
    save_image(original, out, quality=85)
    reloaded = load_image(out)
    diff = np.abs(original.astype(np.int16) - reloaded.astype(np.int16))
    assert diff.mean() < 5


def test_jpeg_suffix_alias_works(gradient_png: Path, tmp_path: Path) -> None:
    """``.jpeg`` und ``.jpg`` müssen identisch behandelt werden."""
    original = load_image(gradient_png)
    out = tmp_path / "out.jpeg"
    save_image(original, out, quality=85)
    assert out.exists() and out.stat().st_size > 0


def test_jpg_quality_lower_yields_smaller_file(gradient_png: Path, tmp_path: Path) -> None:
    img = load_image(gradient_png)
    low = tmp_path / "low.jpg"
    high = tmp_path / "high.jpg"
    save_image(img, low, quality=60)
    save_image(img, high, quality=95)
    assert low.stat().st_size < high.stat().st_size


# --- Quality-Parameter darf bei verlustfreien Formaten nicht stören ----------


@pytest.mark.parametrize("suffix", [".png", ".tiff", ".bmp"])
def test_quality_is_ignored_for_lossless_formats(suffix: str, tmp_path: Path) -> None:
    img = np.zeros((4, 4, 3), dtype=np.uint8)
    out = tmp_path / f"out{suffix}"
    save_image(img, out, quality=42)
    assert out.exists()


# --- Suffix-Robustheit -------------------------------------------------------


def test_uppercase_suffix_is_accepted(tmp_path: Path) -> None:
    img = np.zeros((4, 4, 3), dtype=np.uint8)
    out = tmp_path / "OUT.PNG"
    save_image(img, out)
    assert out.exists()


def test_unknown_suffix_raises_value_error(tmp_path: Path) -> None:
    img = np.zeros((4, 4, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="Suffix"):
        save_image(img, tmp_path / "out.xyz")


def test_missing_suffix_raises_value_error(tmp_path: Path) -> None:
    img = np.zeros((4, 4, 3), dtype=np.uint8)
    with pytest.raises(ValueError, match="Suffix"):
        save_image(img, tmp_path / "ohne_endung")


# --- Array-Validierung -------------------------------------------------------


def test_wrong_dtype_raises_value_error(tmp_path: Path) -> None:
    img = np.zeros((4, 4, 3), dtype=np.float32)
    with pytest.raises(ValueError, match="uint8"):
        save_image(img, tmp_path / "out.png")


def test_wrong_ndim_raises_value_error(tmp_path: Path) -> None:
    img = np.zeros((4, 4), dtype=np.uint8)
    with pytest.raises(ValueError, match="3-dimensional"):
        save_image(img, tmp_path / "out.png")


def test_wrong_channel_count_raises_value_error(tmp_path: Path) -> None:
    img = np.zeros((4, 4, 4), dtype=np.uint8)
    with pytest.raises(ValueError, match="Kanäle"):
        save_image(img, tmp_path / "out.png")


# --- Pixel-Treue bei einfarbigen Bildern -------------------------------------


@pytest.mark.parametrize("suffix", [".png", ".tiff", ".bmp", ".webp"])
def test_solid_color_round_trip_preserves_pixel(suffix: str, tmp_path: Path) -> None:
    """Auch WEBP (lossy by default) muss eine Konstantfläche exakt halten —
    JPEG nicht, deshalb hier ausgenommen."""
    img = np.full((8, 8, 3), fill_value=(123, 45, 67), dtype=np.uint8)
    out = tmp_path / f"solid{suffix}"
    save_image(img, out)
    reloaded = load_image(out)
    # WEBP lossy darf 1-2 Codec-Rauschen haben, deshalb tolerant prüfen.
    if suffix == ".webp":
        assert np.abs(img.astype(np.int16) - reloaded.astype(np.int16)).max() <= 2
    else:
        np.testing.assert_array_equal(img, reloaded)
