"""Unit-Tests für :mod:`backend.core.lama_canvas` (Option-A).

Tests laufen ohne echte Onnx-Pipeline — die ``LamaSession`` wird per
Mock-Klasse erfüllt (Duck-Typing über das Protocol, analog
``test_lama_filler``). Damit sind alle Branches in Millisekunden grün,
und die Tests dokumentieren den ``fill_canvas_with_lama``-Vertrag.

Geprüft werden:

* **Validierung** (Shape/dtype, Vielfaches-von-512, Canvas-Mask-Match).
* **Tile-Wise-Algorithmus** (jede 512x512-Kachel wird einzeln gefüllt).
* **Skip-leere-Kachel-Optimierung** (kein LaMa-Call, wenn ``mask.any() == 0``).
* **Pixel-Identität** außerhalb der Maske.
* **No-Op-Pfad** (komplett leere Maske) liefert das Canvas bit-identisch.
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

from backend.core import OperationCancelledError
from backend.core.lama_canvas import (
    MAX_CANVAS_PX,
    TILE_PX,
    _validate_canvas_and_mask,
    fill_canvas_with_lama,
)
from backend.core.seamless_offset import OffsetError


class _ConstantFillPipeline:
    """Mock-Pipeline: schreibt im Maskenbereich konstanten Mittelwert.

    Erfüllt :class:`backend.core.lama_filler.LamaSession` per Duck-
    Typing — gleicher Vertrag wie ``test_lama_filler._ConstantFillPipeline``.
    """

    def __init__(self, fill: int = 128) -> None:
        self.fill = fill
        self.calls: list[tuple[tuple[int, ...], tuple[int, ...]]] = []

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls.append((image.shape, mask.shape))
        out = image.copy()
        out[mask == 255] = self.fill
        return out


def _two_quadrant_canvas(seed: int = 0) -> np.ndarray:
    """1024x1024-RGB-Canvas mit zwei farbig getrennten Quadranten.

    Linker Block: deterministisches Rauschen mit niedrigem Mittelwert.
    Rechter Block: deterministisches Rauschen mit hohem Mittelwert.
    Beide Blöcke sind 512x1024 (zwei Tiles je Seite).
    """
    rng = np.random.default_rng(seed)
    left = rng.integers(20, 60, size=(1024, 512, 3), dtype=np.uint8)
    right = rng.integers(180, 220, size=(1024, 512, 3), dtype=np.uint8)
    return np.concatenate([left, right], axis=1)


def _inner_cross_mask(h: int, w: int, stripe: int = 41) -> np.ndarray:
    """Auto-Maske mit einem ``stripe``-Pixel-breiten Streifen entlang
    der inneren Kreuzkante (mittig in beiden Achsen).

    Default ``stripe=41`` entspricht ``round(512 * 0.08)``.
    """
    mask = np.zeros((h, w), dtype=np.uint8)
    y_mid = h // 2
    x_mid = w // 2
    mask[y_mid - stripe // 2 : y_mid - stripe // 2 + stripe, :] = 255
    mask[:, x_mid - stripe // 2 : x_mid - stripe // 2 + stripe] = 255
    return mask


# --- Algorithmus -----------------------------------------------------------


def test_fill_canvas_with_lama_shape_preserved() -> None:
    canvas = _two_quadrant_canvas()
    mask = _inner_cross_mask(1024, 1024)
    out = fill_canvas_with_lama(canvas, mask, pipeline=_ConstantFillPipeline())
    assert out.shape == canvas.shape
    assert out.dtype == np.uint8


def test_fill_canvas_with_lama_unmasked_pixels_bit_identical() -> None:
    canvas = _two_quadrant_canvas()
    mask = _inner_cross_mask(1024, 1024)
    out = fill_canvas_with_lama(canvas, mask, pipeline=_ConstantFillPipeline())
    unmasked = mask == 0
    assert np.array_equal(out[unmasked], canvas[unmasked])


def test_fill_canvas_with_lama_masked_pixels_changed() -> None:
    """Pixel mit ``mask == 255`` haben nicht-Null-Differenz zum Original
    (Mock-Pipeline schreibt konstant 128, Canvas-Mittelwerte sind 20-60
    bzw. 180-220 — Differenz ist garantiert)."""
    canvas = _two_quadrant_canvas()
    mask = _inner_cross_mask(1024, 1024)
    out = fill_canvas_with_lama(canvas, mask, pipeline=_ConstantFillPipeline(fill=128))
    masked = mask == 255
    diff = out[masked].astype(np.int16) - canvas[masked].astype(np.int16)
    assert np.any(diff != 0)


def test_fill_canvas_with_lama_empty_mask_returns_bit_identical_canvas() -> None:
    """Komplett leere Maske => kein LaMa-Call, Canvas bit-identisch zurück."""
    canvas = _two_quadrant_canvas()
    mask = np.zeros((1024, 1024), dtype=np.uint8)
    pipeline = _ConstantFillPipeline()
    out = fill_canvas_with_lama(canvas, mask, pipeline=pipeline)
    assert np.array_equal(out, canvas)
    assert pipeline.calls == []


def test_fill_canvas_with_lama_skips_empty_tiles() -> None:
    """Nur Tiles mit aktiver Maske rufen LaMa.

    1024x1024-Canvas mit Kreuz-Maske berührt **alle** 4 Tiles
    (vertikaler und horizontaler Streifen kreuzen die innere Kante,
    landen also in jeder Quadranten-Tile). 4 Tiles, 4 LaMa-Calls.

    Anti-Vergleich: 1024x1024 mit Maske nur im Top-Left-Tile führt
    zu 1 LaMa-Call.
    """
    canvas = _two_quadrant_canvas()
    cross_mask = _inner_cross_mask(1024, 1024)
    pipeline = _ConstantFillPipeline()
    fill_canvas_with_lama(canvas, cross_mask, pipeline=pipeline)
    assert len(pipeline.calls) == 4

    only_tl = np.zeros((1024, 1024), dtype=np.uint8)
    only_tl[100:200, 100:200] = 255
    pipeline2 = _ConstantFillPipeline()
    fill_canvas_with_lama(canvas, only_tl, pipeline=pipeline2)
    assert len(pipeline2.calls) == 1
    assert pipeline2.calls[0] == ((TILE_PX, TILE_PX, 3), (TILE_PX, TILE_PX))


def test_fill_canvas_with_lama_single_tile_canvas() -> None:
    """Edge-Case: 1x1-Tile-Canvas (512x512) — entspricht Pfad-Geometrie, ist aber über den
    Composer-Pfad erlaubt."""
    canvas = np.full((TILE_PX, TILE_PX, 3), 50, dtype=np.uint8)
    mask = np.zeros((TILE_PX, TILE_PX), dtype=np.uint8)
    mask[100:200, 100:200] = 255
    out = fill_canvas_with_lama(canvas, mask, pipeline=_ConstantFillPipeline(fill=200))
    assert out.shape == (TILE_PX, TILE_PX, 3)
    # Unmasked bleibt 50, masked wird 200.
    assert (out[mask == 0] == 50).all()
    assert (out[mask == 255] == 200).all()


def test_fill_canvas_with_lama_non_square_canvas() -> None:
    """1024x2048 (2x4 Tiles) — testet die N != M-Achse explizit."""
    canvas = np.full((1024, 2048, 3), 50, dtype=np.uint8)
    mask = np.zeros((1024, 2048), dtype=np.uint8)
    mask[100:200, 600:700] = 255  # nur Tile (0, 1): cols 512..1024
    pipeline = _ConstantFillPipeline(fill=200)
    out = fill_canvas_with_lama(canvas, mask, pipeline=pipeline)
    assert out.shape == (1024, 2048, 3)
    # Genau eine Tile (Top, zweites Tile in der Breite) hat Maske.
    assert len(pipeline.calls) == 1


# --- Validierung -----------------------------------------------------------


def test_validate_canvas_and_mask_shape_mismatch_raises_offset_error() -> None:
    """shape == (1024, 513) ist kein Vielfaches von 512."""
    canvas = np.zeros((1024, 513, 3), dtype=np.uint8)
    mask = np.zeros((1024, 513), dtype=np.uint8)
    with pytest.raises(OffsetError, match="Vielfaches"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_canvas_mask_shape_mismatch_raises() -> None:
    canvas = np.zeros((1024, 1024, 3), dtype=np.uint8)
    mask = np.zeros((1024, 512), dtype=np.uint8)
    with pytest.raises(OffsetError, match="stimmt nicht"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_canvas_too_large_raises() -> None:
    canvas = np.zeros((MAX_CANVAS_PX + TILE_PX, TILE_PX, 3), dtype=np.uint8)
    mask = np.zeros((MAX_CANVAS_PX + TILE_PX, TILE_PX), dtype=np.uint8)
    with pytest.raises(OffsetError, match="Limit"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_canvas_too_small_raises() -> None:
    """Kleiner als eine Tile (< 512 px je Achse) ist ungültig — wird
    sonst von der ``% 512 == 0``-Pruefung versehentlich akzeptiert
    (0 mod 512 == 0). Eigene Prüfung schließt das aus."""
    canvas = np.zeros((0, 0, 3), dtype=np.uint8)
    mask = np.zeros((0, 0), dtype=np.uint8)
    with pytest.raises(OffsetError, match="kleiner"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_wrong_canvas_dtype_raises() -> None:
    canvas = np.zeros((TILE_PX, TILE_PX, 3), dtype=np.float32)
    mask = np.zeros((TILE_PX, TILE_PX), dtype=np.uint8)
    with pytest.raises(OffsetError, match="uint8"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_wrong_canvas_ndim_raises() -> None:
    canvas = np.zeros((TILE_PX, TILE_PX), dtype=np.uint8)  # 2D statt 3D
    mask = np.zeros((TILE_PX, TILE_PX), dtype=np.uint8)
    with pytest.raises(OffsetError, match="\\(H, W, 3\\)"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_wrong_mask_dtype_raises() -> None:
    canvas = np.zeros((TILE_PX, TILE_PX, 3), dtype=np.uint8)
    mask = np.zeros((TILE_PX, TILE_PX), dtype=np.float32)
    with pytest.raises(OffsetError, match="uint8"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_wrong_mask_ndim_raises() -> None:
    canvas = np.zeros((TILE_PX, TILE_PX, 3), dtype=np.uint8)
    mask = np.zeros((TILE_PX, TILE_PX, 1), dtype=np.uint8)  # 3D statt 2D
    with pytest.raises(OffsetError, match="\\(H, W\\)"):
        _validate_canvas_and_mask(canvas, mask)


def test_validate_canvas_and_mask_non_ndarray_canvas_raises() -> None:
    with pytest.raises(OffsetError, match="numpy.ndarray"):
        _validate_canvas_and_mask([[0]], np.zeros((TILE_PX, TILE_PX), dtype=np.uint8))


def test_validate_canvas_and_mask_non_ndarray_mask_raises() -> None:
    canvas = np.zeros((TILE_PX, TILE_PX, 3), dtype=np.uint8)
    with pytest.raises(OffsetError, match="numpy.ndarray"):
        _validate_canvas_and_mask(canvas, [[0]])


def test_fill_canvas_with_lama_invalid_shape_raises_offset_error() -> None:
    """Validate-Roundtrip durch die öffentliche API."""
    canvas = np.zeros((1024, 513, 3), dtype=np.uint8)
    mask = np.zeros((1024, 513), dtype=np.uint8)
    with pytest.raises(OffsetError):
        fill_canvas_with_lama(canvas, mask, pipeline=_ConstantFillPipeline())


# --- Cancel-Hook -------------------------------------------------


def test_fill_canvas_with_lama_cancel_token_set_before_call_raises() -> None:
    """Pre-set ``cancel_token`` => die Funktion wirft beim ersten Tile-
    Check, **bevor** sie LaMa ruft."""
    canvas = np.full((1024, 1024, 3), 50, dtype=np.uint8)
    mask = _inner_cross_mask(1024, 1024)
    pipeline = _ConstantFillPipeline()
    token = threading.Event()
    token.set()
    with pytest.raises(OperationCancelledError):
        fill_canvas_with_lama(canvas, mask, pipeline=pipeline, cancel_token=token)
    # Keine LaMa-Inferenz, weil schon das erste Tile abgebrochen wurde.
    assert pipeline.calls == []


def test_fill_canvas_with_lama_cancel_token_set_mid_run_raises() -> None:
    """``cancel_token`` wird vom Pipeline-Mock nach dem ersten LaMa-Call
    gesetzt => die Schleife bricht vor dem nächsten Sub-Tile ab.

    Pruft, dass das Cancel-Polling **vor** der nächsten Iteration
    greift, nicht erst nach allen Tiles.
    """
    canvas = np.full((1024, 1024, 3), 50, dtype=np.uint8)
    mask = _inner_cross_mask(1024, 1024)  # 4 nicht-leere Tiles
    token = threading.Event()

    class _CancelAfterFirstCallPipeline(_ConstantFillPipeline):
        def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
            out = super().infer(image, mask)
            token.set()
            return out

    pipeline = _CancelAfterFirstCallPipeline()
    with pytest.raises(OperationCancelledError):
        fill_canvas_with_lama(canvas, mask, pipeline=pipeline, cancel_token=token)
    # Genau ein LaMa-Call vor dem Abbruch.
    assert len(pipeline.calls) == 1


def test_fill_canvas_with_lama_no_cancel_token_runs_to_completion() -> None:
    """``cancel_token=None`` ist der Default-Pfad — keine Polling-
    Overhead, alle Tiles werden gefüllt."""
    canvas = _two_quadrant_canvas()
    mask = _inner_cross_mask(1024, 1024)
    out = fill_canvas_with_lama(canvas, mask, pipeline=_ConstantFillPipeline())
    assert out.shape == canvas.shape
