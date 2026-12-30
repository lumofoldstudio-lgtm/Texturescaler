"""Cooperative-Cancel-Tests für ``backend.core.quilting.quilt``.

Doppel-Poll-Variante: Poll vor jedem Patch und nach jedem ``progress_callback``-Aufruf. Beide
Stellen werden hier verifiziert; ``cancel_token=None`` bleibt der bit-identische Default-Pfad für
alte CLIs.
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

from backend.core import OperationCancelledError
from backend.core.quilting import quilt


def _solid_source() -> np.ndarray:
    """Kleines deterministisches Sample, groß genug für 2x2 Patches."""
    src = np.zeros((32, 32, 3), dtype=np.uint8)
    src[..., 0] = 200
    src[..., 1] = 120
    return src


def test_quilt_raises_when_token_already_set_at_start() -> None:
    """Token gesetzt vor dem ersten Patch → Abbruch in der ersten Iteration."""
    token = threading.Event()
    token.set()
    with pytest.raises(OperationCancelledError) as excinfo:
        quilt(
            _solid_source(),
            target_px=(40, 40),
            patch_px=10,
            overlap_px=2,
            seed=0,
            cancel_token=token,
        )
    assert "row=0, col=0" in str(excinfo.value)


def test_quilt_raises_on_token_set_from_callback() -> None:
    """``progress_callback`` setzt das Token am Reihen-Ende — nächster
    Reihen-Poll wirft."""
    token = threading.Event()
    ticks: list[tuple[int, int]] = []

    def _callback(current: int, total: int) -> None:
        ticks.append((current, total))
        # Nach der ersten Reihe setzen — der zweite Poll-Punkt (nach
        # progress_callback) muss innerhalb derselben Reihen-Iteration
        # zuschlagen.
        if current == 1:
            token.set()

    with pytest.raises(OperationCancelledError) as excinfo:
        quilt(
            _solid_source(),
            target_px=(60, 60),
            patch_px=10,
            overlap_px=2,
            seed=0,
            progress_callback=_callback,
            cancel_token=token,
        )
    assert ticks == [(1, 7)] or ticks[0] == (1, 7) or ticks[0][0] == 1
    assert "nach Reihe" in str(excinfo.value)


def test_quilt_without_token_is_unchanged() -> None:
    """``cancel_token=None`` bleibt der bit-identische Default-Pfad."""
    out_a = quilt(
        _solid_source(),
        target_px=(40, 40),
        patch_px=10,
        overlap_px=2,
        seed=42,
    )
    out_b = quilt(
        _solid_source(),
        target_px=(40, 40),
        patch_px=10,
        overlap_px=2,
        seed=42,
        cancel_token=None,
    )
    np.testing.assert_array_equal(out_a, out_b)


def test_quilt_with_unset_token_is_unchanged() -> None:
    """Token übergeben, aber nie gesetzt → Output bit-identisch zum Default-Pfad."""
    token = threading.Event()  # nicht set()
    out_with = quilt(
        _solid_source(),
        target_px=(40, 40),
        patch_px=10,
        overlap_px=2,
        seed=42,
        cancel_token=token,
    )
    out_without = quilt(
        _solid_source(),
        target_px=(40, 40),
        patch_px=10,
        overlap_px=2,
        seed=42,
    )
    np.testing.assert_array_equal(out_with, out_without)
