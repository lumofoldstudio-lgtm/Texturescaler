"""Tests für :func:`backend.core.thumbnail.make_thumbnail`.

Pure-Sanity-Tests: Shape + Aspect + No-Op-Pfad. cv2-Interpolatoren sind
nicht bit-stabil über Versionen/Plattformen (vgl.
:file:`test_seamless_offset_sanity.py`), nur der Identitäts-Pfad
wird ``is``-identisch geprüft.
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.thumbnail import make_thumbnail


def _gradient_rgb(h: int, w: int) -> np.ndarray:
    """Deterministisches uint8-RGB-Array (Gradient über alle drei Kanäle)."""
    y = np.linspace(0, 255, h, dtype=np.float32)
    x = np.linspace(0, 255, w, dtype=np.float32)
    r = np.tile(x, (h, 1))
    g = np.tile(y[:, None], (1, w))
    b = (r + g) / 2.0
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


def test_make_thumbnail_square_downscale() -> None:
    """1024² -> size=200 ergibt exakt 200² Pixel, Kanäle bleiben drei."""
    img = _gradient_rgb(1024, 1024)
    out = make_thumbnail(img, size=200)
    assert out.shape == (200, 200, 3)
    assert out.dtype == np.uint8


def test_make_thumbnail_rectangle_aspect_preserved() -> None:
    """800x600 (W x H => Shape (600, 800)) -> size=200 ergibt 200x150."""
    img = _gradient_rgb(600, 800)
    out = make_thumbnail(img, size=200)
    h, w = out.shape[:2]
    assert w == 200
    assert h == 150
    assert out.dtype == np.uint8


def test_make_thumbnail_no_upscale() -> None:
    """100² mit size=512 bleibt 100² — kein Upscale, Original ohne Kopie zurück."""
    img = _gradient_rgb(100, 100)
    out = make_thumbnail(img, size=512)
    assert out is img
    assert out.shape == (100, 100, 3)


def test_make_thumbnail_no_op_at_exact_size() -> None:
    """Längste Achse exakt = size -> No-Op-Pfad (Original ohne Kopie)."""
    img = _gradient_rgb(200, 200)
    out = make_thumbnail(img, size=200)
    assert out is img


def test_make_thumbnail_portrait_rectangle() -> None:
    """Hochformat 300x600 (Shape (600, 300)) -> size=200 ergibt 100x200."""
    img = _gradient_rgb(600, 300)
    out = make_thumbnail(img, size=200)
    h, w = out.shape[:2]
    assert h == 200
    assert w == 100


def test_make_thumbnail_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="Shape"):
        make_thumbnail(np.zeros((100, 100), dtype=np.uint8), size=200)
    with pytest.raises(ValueError, match="Shape"):
        make_thumbnail(np.zeros((100, 100, 4), dtype=np.uint8), size=200)


def test_make_thumbnail_rejects_wrong_dtype() -> None:
    with pytest.raises(ValueError, match="uint8"):
        make_thumbnail(np.zeros((100, 100, 3), dtype=np.float32), size=200)


def test_make_thumbnail_rejects_non_positive_size() -> None:
    img = _gradient_rgb(100, 100)
    with pytest.raises(ValueError, match="size"):
        make_thumbnail(img, size=0)
    with pytest.raises(ValueError, match="size"):
        make_thumbnail(img, size=-1)
