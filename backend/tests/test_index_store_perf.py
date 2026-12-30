"""Smoke-Benchmark für :func:`backend.core.index_store.build_or_update_index`.

Misst die Wall-Clock-Zeit für 100 prozedurale 256²-Bilder. Der Lauf gilt als bestanden, wenn er
unter **30 s** auf einem Office-Laptop ohne GPU bleibt.

Markierung ``@pytest.mark.bench`` — abschaltbar via ``pytest -m "not bench"``. Bei Überschreitung
**kein** Numba/Cython einbauen; den in Schichtregeln festgelegten Performance-Eskalations-Pfad
befolgen (py-spy-Profil → Vectorisierungs-Hot-Spots).
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from backend.core.index_store import build_or_update_index
from backend.utils.image_io import save_image

BENCH_IMAGE_COUNT = 100
BENCH_IMAGE_PX = 256
BENCH_TIME_LIMIT_S = 30.0


def _make_synthetic_image(seed: int) -> np.ndarray:
    """Erzeuge ein 256²-uint8-RGB-Bild aus einem Seed.

    Bewusst ein einfacher Sinus-Hintergrund plus moderates Rauschen —
    der Inhalt muss nur „bilderhaft genug" sein, damit pHash und GLCM
    nicht entarten. Pure NumPy-Operationen, keine Pillow-/cv2-Calls auf
    dem Hot-Path; der I/O-Anteil kommt durch :func:`save_image`.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.indices((BENCH_IMAGE_PX, BENCH_IMAGE_PX), dtype=np.float32)
    field = 0.5 + 0.5 * np.sin((xx + yy + seed) * (2.0 * np.pi / 32.0))
    noise = rng.random((BENCH_IMAGE_PX, BENCH_IMAGE_PX), dtype=np.float32) * 0.2
    gray = np.clip(field + noise, 0.0, 1.0) * 255.0
    rgb = np.stack([gray, gray * 0.9, gray * 0.8], axis=-1)
    return np.clip(rgb, 0.0, 255.0).astype(np.uint8)


def _populate_folder(folder: Path, count: int) -> None:
    """Schreibt ``count`` PNGs nach ``folder`` (deterministisch über Index)."""
    for i in range(count):
        save_image(_make_synthetic_image(i), folder / f"img_{i:03d}.png")


@pytest.mark.bench
def test_index_smoke_bench_under_30s(tmp_path: Path) -> None:
    """100 × 256² uint8 RGB → ``build_or_update_index`` in < 30 s."""
    _populate_folder(tmp_path, BENCH_IMAGE_COUNT)

    start = time.perf_counter()
    result = build_or_update_index(tmp_path)
    duration = time.perf_counter() - start

    assert result.new_count == BENCH_IMAGE_COUNT
    assert result.skipped_count == 0
    assert duration < BENCH_TIME_LIMIT_S, (
        f"Index-Bench dauerte {duration:.2f} s "
        f"(Limit {BENCH_TIME_LIMIT_S:.1f} s, {BENCH_IMAGE_COUNT}× {BENCH_IMAGE_PX}²). "
        "Vor Optimierung: py-spy-Profil ziehen."
    )
