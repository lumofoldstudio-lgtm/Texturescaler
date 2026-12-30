"""Smoke-Benchmark für :func:`backend.core.similarity.top_n`.

Misst die Wall-Clock-Zeit für ``top_n`` über einen 100-Eintrag-Index prozeduraler 256²-Bilder. Der
Lauf gilt als bestanden, wenn er unter **1 s** bleibt. Großzügig — die naive Schleife liegt
rechnerisch im niedrigen ms-Bereich.

Wichtig: wir messen **nur** ``top_n``, **nicht** die Query-Fingerprint-Berechnung. Letztere kann
mit `<= 2 s` für 1024² allein das 1-s-Budget reißen — sie gehört nicht in die Such-Latenz.

Markierung ``@pytest.mark.bench`` — abschaltbar via ``pytest -m "not bench"``.
"""

from __future__ import annotations

import time
from pathlib import Path

import numpy as np
import pytest

from backend.core.fingerprints import compute_fingerprint
from backend.core.index_store import build_or_update_index, write_index
from backend.core.similarity import top_n
from backend.utils.image_io import save_image

BENCH_IMAGE_COUNT = 100
BENCH_IMAGE_PX = 256
BENCH_TIME_LIMIT_S = 1.0


def _make_synthetic_image(seed: int) -> np.ndarray:
    """Erzeuge ein 256²-uint8-RGB-Bild aus einem Seed.

    Identisch zur Bench-Erzeugung in :mod:`test_index_store_perf` — wir
    duplizieren die Funktion bewusst (kein Cross-Test-Modul-Import), damit
    der Bench seine Daten kontrolliert in der Hand hat.
    """
    rng = np.random.default_rng(seed)
    yy, xx = np.indices((BENCH_IMAGE_PX, BENCH_IMAGE_PX), dtype=np.float32)
    field = 0.5 + 0.5 * np.sin((xx + yy + seed) * (2.0 * np.pi / 32.0))
    noise = rng.random((BENCH_IMAGE_PX, BENCH_IMAGE_PX), dtype=np.float32) * 0.2
    gray = np.clip(field + noise, 0.0, 1.0) * 255.0
    rgb = np.stack([gray, gray * 0.9, gray * 0.8], axis=-1)
    return np.clip(rgb, 0.0, 255.0).astype(np.uint8)


def _populate_folder(folder: Path, count: int) -> None:
    for i in range(count):
        save_image(_make_synthetic_image(i), folder / f"img_{i:03d}.png")


@pytest.mark.bench
def test_top_n_smoke_bench_under_1s(tmp_path: Path) -> None:
    """100 × 256² Index → ``top_n`` in < 1 s."""
    _populate_folder(tmp_path, BENCH_IMAGE_COUNT)
    result = build_or_update_index(tmp_path)
    write_index(tmp_path, result.index)
    assert result.new_count == BENCH_IMAGE_COUNT
    index = result.index

    # Query-Fingerprint **vor** der Messung — Bench misst nur die Suche.
    query_fp = compute_fingerprint(_make_synthetic_image(seed=999))

    start = time.perf_counter()
    hits = top_n(query_fp, index, n=10)
    duration = time.perf_counter() - start

    assert len(hits) == 10
    assert duration < BENCH_TIME_LIMIT_S, (
        f"top_n-Bench dauerte {duration * 1000:.2f} ms "
        f"(Limit {BENCH_TIME_LIMIT_S * 1000:.0f} ms, {BENCH_IMAGE_COUNT} Einträge). "
        "Vor Optimierung: py-spy-Profil ziehen."
    )
