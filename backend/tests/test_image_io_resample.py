"""Sanity-Tests für :func:`backend.utils.image_io.resample_to_dpi`.

Nur der Identitäts-Fall (No-op-Pfad, der gar kein cv2 anfasst) wird bit-identisch geprüft.
"""

from __future__ import annotations

import logging

import numpy as np
import pytest

from backend.utils.image_io import resample_to_dpi
from backend.utils.units import cm_to_px


def _gray_image(h: int, w: int, value: int = 128) -> np.ndarray:
    """Einfarbiges Grau-RGB-Bild — Mean ist exakt ``value``."""
    return np.full((h, w, 3), value, dtype=np.uint8)


def _random_image(h: int, w: int, seed: int = 0) -> np.ndarray:
    """Pseudo-Random-RGB-Bild mit fixem Seed (für stabile Mean-Erwartung)."""
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)


# --- Identitäts-Fall (No-op-Pfad) -------------------------------------------


def test_identity_returns_input_bit_identical() -> None:
    """Source schon im Ziel-px/cm-Raum → bit-identische Rückgabe.

    Bild mit Pixel-Maßen, die exakt zu (10 cm, 10 cm) @ dpi=300 passen
    (``cm_to_px(10, 300) == 1181``). Scale rundet auf < 1/1181 — der
    No-op-Pfad greift, kein cv2-Aufruf.
    """
    dpi = 300
    px = cm_to_px(10.0, dpi)
    image = _random_image(px, px, seed=42)
    out = resample_to_dpi(image, (10.0, 10.0), dpi)
    assert out is image, "No-op-Pfad muss Input ohne Kopie zurückgeben"


# --- Up-Case (Lanczos) -------------------------------------------------------


def test_upscale_shape_and_mean_preserved() -> None:
    """Kleines Sample → Shape exakt im Ziel-Raum, Mean ±3 erhalten."""
    dpi = 300
    src_h, src_w = 200, 200
    image = _gray_image(src_h, src_w, value=128)

    out = resample_to_dpi(image, (10.0, 10.0), dpi)

    # fx = fy = 10 × 300 / 2.54 / 200 = 5.9055 → scale ≈ 5.9055
    # new_w = round(200 × 5.9055) = round(1181.1) = 1181
    expected_w = round(src_w * (10.0 * dpi / 2.54 / src_w))
    expected_h = round(src_h * (10.0 * dpi / 2.54 / src_h))
    assert out.shape == (expected_h, expected_w, 3)
    assert out.dtype == np.uint8
    assert abs(float(out.mean()) - 128.0) <= 3.0


# --- Down-Case (INTER_AREA) --------------------------------------------------


def test_downscale_shape_and_mean_preserved() -> None:
    """Großes Sample → Shape exakt, Mean ±3."""
    dpi = 300
    src_h, src_w = 2000, 2000
    image = _gray_image(src_h, src_w, value=200)

    out = resample_to_dpi(image, (10.0, 10.0), dpi)

    expected_w = round(src_w * (10.0 * dpi / 2.54 / src_w))
    expected_h = round(src_h * (10.0 * dpi / 2.54 / src_h))
    assert out.shape == (expected_h, expected_w, 3)
    assert out.dtype == np.uint8
    assert abs(float(out.mean()) - 200.0) <= 3.0


# --- cm-Inkonsistenz-Warning -------------------------------------------------


def test_cm_aspect_mismatch_warns_but_preserves_image_aspect(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """cm-Aspect ≠ Image-Aspect → Warning, Output-Aspect = Image-Aspect.

    Image 1600×1000 (W×H, pixel-shape ``(1000, 1600, 3)``) hat
    Aspect 1.6:1. ``source_cm=(80, 40)`` behauptet Aspect 2:1. Die
    Achsen-Faktoren stehen ≈ 1.25 auseinander (>5 %), Warning muss
    loggen, und der Output muss die 1.6:1-Image-Aspect erhalten —
    nicht die 2:1-User-Aspect.
    """
    dpi = 300
    image = _gray_image(1000, 1600, value=80)

    with caplog.at_level(logging.WARNING, logger="backend.utils.image_io"):
        out = resample_to_dpi(image, (80.0, 40.0), dpi)

    assert any("cm-Aspect-Inkonsistenz" in rec.getMessage() for rec in caplog.records)

    src_aspect = 1600 / 1000
    out_aspect = out.shape[1] / out.shape[0]
    assert abs(out_aspect - src_aspect) < 1e-2, (
        f"Image-Aspect muss erhalten bleiben: src={src_aspect:.4f}, out={out_aspect:.4f}"
    )
    # Mean bleibt stabil bei einfarbigem Bild.
    assert abs(float(out.mean()) - 80.0) <= 3.0


def test_matching_cm_aspect_emits_no_warning(caplog: pytest.LogCaptureFixture) -> None:
    """User-cm-Aspect = Image-Aspect → kein Warning, fx = fy."""
    dpi = 300
    image = _gray_image(1000, 2000, value=50)  # Aspect 2:1

    with caplog.at_level(logging.WARNING, logger="backend.utils.image_io"):
        resample_to_dpi(image, (40.0, 20.0), dpi)  # Aspect 2:1 — passt

    assert not any("cm-Aspect-Inkonsistenz" in rec.getMessage() for rec in caplog.records), (
        "Identische cm- und Image-Aspect dürfen keinen Warning loggen"
    )


# --- Input-Validation -------------------------------------------------------


def test_wrong_shape_raises() -> None:
    with pytest.raises(ValueError, match="Shape"):
        resample_to_dpi(np.zeros((10, 10), dtype=np.uint8), (5.0, 5.0), 300)


def test_wrong_dtype_raises() -> None:
    with pytest.raises(ValueError, match="uint8"):
        resample_to_dpi(np.zeros((10, 10, 3), dtype=np.float32), (5.0, 5.0), 300)


def test_non_positive_cm_raises() -> None:
    img = _gray_image(10, 10)
    with pytest.raises(ValueError, match="source_cm"):
        resample_to_dpi(img, (0.0, 5.0), 300)
    with pytest.raises(ValueError, match="source_cm"):
        resample_to_dpi(img, (5.0, -1.0), 300)


def test_non_positive_dpi_raises() -> None:
    img = _gray_image(10, 10)
    with pytest.raises(ValueError, match="dpi"):
        resample_to_dpi(img, (5.0, 5.0), 0)
