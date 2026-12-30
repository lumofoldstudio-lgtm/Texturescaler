"""Tests für :func:`backend.core.preview.make_preview`.

Modulares Pendant zu :mod:`backend.tests.test_image_io_resample`: pure
Funktion, deterministische Inputs, keine File-IO im Test.
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.preview import DEFAULT_PREVIEW_MAX_SIDE, make_preview


def _gradient_rgb(h: int, w: int) -> np.ndarray:
    """Deterministisches uint8-RGB-Array (Gradient über alle drei Kanäle)."""
    y = np.linspace(0, 255, h, dtype=np.float32)
    x = np.linspace(0, 255, w, dtype=np.float32)
    r = np.tile(x, (h, 1))
    g = np.tile(y[:, None], (1, w))
    b = (r + g) / 2.0
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


def test_no_op_returns_same_array_below_max_side() -> None:
    """Bild kleiner als ``max_side`` → das Original wird unverändert zurückgegeben."""
    img = _gradient_rgb(100, 200)
    out = make_preview(img, max_side=2048)
    assert out is img  # Identity, keine Kopie.
    assert out.shape == (100, 200, 3)


def test_no_op_when_longest_side_equals_max_side() -> None:
    """Bild exakt ``max_side`` auf der längsten Achse → No-Op (kein Skalieren)."""
    img = _gradient_rgb(2048, 1024)
    out = make_preview(img, max_side=2048)
    assert out is img


def test_downsample_landscape_keeps_aspect() -> None:
    """Querformat 4000×2000 → 2048×1024 (Längsseite genau ``max_side``)."""
    img = _gradient_rgb(2000, 4000)
    out = make_preview(img, max_side=2048)
    h, w = out.shape[:2]
    assert w == 2048
    assert h == 1024
    assert out.dtype == np.uint8
    assert out.shape[2] == 3


def test_downsample_portrait_keeps_aspect() -> None:
    """Hochformat 2000×4000 → 1024×2048 (symmetrisch zum Landscape-Test)."""
    img = _gradient_rgb(4000, 2000)
    out = make_preview(img, max_side=2048)
    h, w = out.shape[:2]
    assert h == 2048
    assert w == 1024


def test_downsample_square_to_max_side() -> None:
    """Quadrat größer als ``max_side`` → exakt ``max_side`` auf beiden Achsen."""
    img = _gradient_rgb(4096, 4096)
    out = make_preview(img, max_side=2048)
    assert out.shape == (2048, 2048, 3)


def test_default_max_side_constant() -> None:
    assert DEFAULT_PREVIEW_MAX_SIDE == 2048
    img = _gradient_rgb(4096, 8192)
    out = make_preview(img)
    assert max(out.shape[:2]) == 2048


def test_determinism_same_input_same_output() -> None:
    """Determinismus: gleiches Input + gleiche ``max_side`` → bit-identisches Output."""
    img = _gradient_rgb(3000, 5000)
    a = make_preview(img, max_side=1024)
    b = make_preview(img, max_side=1024)
    assert np.array_equal(a, b)


def test_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="Shape"):
        make_preview(np.zeros((100, 100), dtype=np.uint8))
    with pytest.raises(ValueError, match="Shape"):
        make_preview(np.zeros((100, 100, 4), dtype=np.uint8))


def test_rejects_wrong_dtype() -> None:
    with pytest.raises(ValueError, match="uint8"):
        make_preview(np.zeros((100, 100, 3), dtype=np.float32))


def test_rejects_non_positive_max_side() -> None:
    img = _gradient_rgb(100, 100)
    with pytest.raises(ValueError, match="max_side"):
        make_preview(img, max_side=0)
    with pytest.raises(ValueError, match="max_side"):
        make_preview(img, max_side=-5)
