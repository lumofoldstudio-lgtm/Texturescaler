"""Tests für :func:`backend.utils.image_io.load_image`."""

from __future__ import annotations

import logging
from pathlib import Path

import numpy as np
import pytest

from backend.utils.image_io import InvalidImageError, load_image

# --- Format-Coverage ---------------------------------------------------------


@pytest.mark.parametrize(
    "fixture_name",
    [
        "solid_red_png",
        "solid_red_tiff",
        "solid_red_bmp",
        "solid_red_webp",
        "gradient_png",
    ],
)
def test_load_returns_uint8_rgb(fixture_name: str, request: pytest.FixtureRequest) -> None:
    path: Path = request.getfixturevalue(fixture_name)
    img = load_image(path)
    assert img.ndim == 3
    assert img.shape[2] == 3
    assert img.dtype == np.uint8


# --- Pixel-Inhalt ------------------------------------------------------------


@pytest.mark.parametrize(
    "fixture_name",
    ["solid_red_png", "solid_red_tiff", "solid_red_bmp", "solid_red_webp"],
)
def test_solid_red_pixels(fixture_name: str, request: pytest.FixtureRequest) -> None:
    img = load_image(request.getfixturevalue(fixture_name))
    assert img.shape == (10, 10, 3)
    for y, x in [(0, 0), (5, 5), (9, 9)]:
        np.testing.assert_array_equal(img[y, x], [255, 0, 0])


def test_gradient_shape_and_corners(gradient_png: Path) -> None:
    img = load_image(gradient_png)
    assert img.shape == (64, 64, 3)
    np.testing.assert_array_equal(img[0, 0], [0, 0, 0])
    np.testing.assert_array_equal(img[63, 63], [255, 255, 0])


def test_grayscale_is_converted_to_rgb(grayscale_png: Path) -> None:
    img = load_image(grayscale_png)
    assert img.shape == (16, 16, 3)
    assert img.dtype == np.uint8
    # Single-Channel-Konvertierung: R == G == B in jedem Pixel.
    np.testing.assert_array_equal(img[..., 0], img[..., 1])
    np.testing.assert_array_equal(img[..., 1], img[..., 2])


# --- Alpha-Behandlung --------------------------------------------------------


def test_alpha_is_composited_onto_white(
    with_alpha_png: Path, caplog: pytest.LogCaptureFixture
) -> None:
    with caplog.at_level(logging.WARNING, logger="backend.utils.image_io"):
        img = load_image(with_alpha_png)

    assert img.shape == (32, 32, 3)
    assert img.dtype == np.uint8

    # Linke Hälfte war transparent → muss jetzt weiß sein.
    np.testing.assert_array_equal(img[0, 0], [255, 255, 255])
    np.testing.assert_array_equal(img[15, 15], [255, 255, 255])
    # Rechte Hälfte war deckend rot.
    np.testing.assert_array_equal(img[0, 16], [255, 0, 0])
    np.testing.assert_array_equal(img[31, 31], [255, 0, 0])

    assert any("Alpha-Kanal" in rec.getMessage() for rec in caplog.records)
    assert any(str(with_alpha_png) in rec.getMessage() for rec in caplog.records)


# --- EXIF-Orientation --------------------------------------------------------


def test_exif_rotation_applied(exif_rotated_jpg: Path) -> None:
    """Raw-Datei ist 64×32 (W×H), EXIF-Tag 6 dreht visuell auf 32×64.

    NumPy-Shape muss entsprechend ``(H=64, W=32, 3)`` sein, nicht
    ``(32, 64, 3)`` wie der Roh-Pixel-Buffer.
    """
    img = load_image(exif_rotated_jpg)
    assert img.shape == (64, 32, 3)
    assert img.dtype == np.uint8


# --- Fehler-Pfade ------------------------------------------------------------


def test_corrupt_file_raises_with_path_and_reason(corrupt_jpg: Path) -> None:
    with pytest.raises(InvalidImageError) as excinfo:
        load_image(corrupt_jpg)

    assert excinfo.value.path == corrupt_jpg
    assert excinfo.value.reason.startswith("PIL:")
    msg = str(excinfo.value)
    assert str(corrupt_jpg) in msg
    assert "PIL" in msg


def test_missing_file_raises_with_clear_reason(tmp_path: Path) -> None:
    missing = tmp_path / "nicht_da.png"
    with pytest.raises(InvalidImageError) as excinfo:
        load_image(missing)

    assert excinfo.value.path == missing
    assert excinfo.value.reason == "Datei nicht gefunden"
    msg = str(excinfo.value)
    assert str(missing) in msg
    assert "nicht gefunden" in msg


def test_directory_path_is_rejected(tmp_path: Path) -> None:
    with pytest.raises(InvalidImageError) as excinfo:
        load_image(tmp_path)
    assert excinfo.value.reason == "Datei nicht gefunden"
