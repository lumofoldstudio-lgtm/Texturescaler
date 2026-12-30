"""Smoke-Benchmark für :func:`backend.core.quilting.quilt`.

Misst die Wall-Clock-Zeit für einen typischen kleinen Quilt-Lauf (128×128 Source → 512×512 Output,
``num_candidates=50``, ``patch_px=32``, ``overlap_px=8``) und gilt als bestanden, wenn der Lauf
unter **15 s** auf einem Office-Laptop ohne GPU bleibt.

Bei Überschreitung **kein** Numba/Cython einbauen, sondern den in :doc:`/Schichtregeln`
festgelegten Performance-Eskalations-Pfad befolgen: erst ``py-spy``-Profil, dann
Vectorisierungs-Hot-Spots adressieren.
"""

from __future__ import annotations

import time

import numpy as np
import pytest

from backend.core.quilting import quilt

BENCH_SOURCE_PX = 128
BENCH_TARGET_PX = (512, 512)
BENCH_PATCH_PX = 32
BENCH_OVERLAP_PX = 8
BENCH_NUM_CANDIDATES = 50
BENCH_SEED = 42
BENCH_TIME_LIMIT_S = 15.0


@pytest.mark.bench
def test_quilt_smoke_bench_under_15s() -> None:
    """128² → 512² muss in < 15 s durchlaufen (Office-Laptop, keine GPU)."""
    rng = np.random.default_rng(0)
    source = rng.integers(0, 256, (BENCH_SOURCE_PX, BENCH_SOURCE_PX, 3), dtype=np.uint8)

    start = time.perf_counter()
    out = quilt(
        source,
        BENCH_TARGET_PX,
        patch_px=BENCH_PATCH_PX,
        overlap_px=BENCH_OVERLAP_PX,
        num_candidates=BENCH_NUM_CANDIDATES,
        seed=BENCH_SEED,
    )
    duration = time.perf_counter() - start

    assert out.shape == (BENCH_TARGET_PX[0], BENCH_TARGET_PX[1], 3)
    assert out.dtype == np.uint8
    assert duration < BENCH_TIME_LIMIT_S, (
        f"Quilt-Smoke-Bench dauerte {duration:.2f} s (Limit {BENCH_TIME_LIMIT_S:.1f} s). "
        "Vor Numba/Cython erst py-spy-Profil ziehen."
    )
