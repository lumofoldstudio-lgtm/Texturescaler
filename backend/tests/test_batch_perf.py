"""Smoke-Benchmark für :func:`backend.core.batch.run`.

10 prozedurale 256²-Samples, Target ``2 × 2 cm @ 72 dpi``, ``num_candidates`` und ``patch_cm`` aus
den Defaults. Limit **30 s** — 5 % Reserve über 10× der Quilt-Bench-Zeit (15 s für einen 128² →
512² Lauf, hier deutlich kleiner).

Bei Überschreitung **kein** Numba/Cython einbauen, sondern den Performance-Eskalations-Pfad aus
:doc:`/Schichtregeln` einhalten: erst ``py-spy``-Profil. Häufigster Hot-Spot ist nicht die Schleife
selbst, sondern :func:`backend.core.quilting.quilt`-Setup pro Datei.
"""

from __future__ import annotations

import time
from pathlib import Path

import pytest

from backend.core.batch import build_job, run
from backend.tests._fingerprint_sample_generators import (
    make_marble_a,
    make_marble_b,
    make_wood_a,
    make_wood_b,
)

BENCH_FILE_COUNT = 10
BENCH_TIME_LIMIT_S = 30.0


def _populate_src(src: Path) -> None:
    """Schreibt ``BENCH_FILE_COUNT`` Sample-Bilder mit eindeutigen Stems.

    Die Generatoren liefern vier deterministische Bilder; wir schreiben jedes in einen eigenen
    Subfolder (``bucket_00`` …) und benennen die Stems eindeutig um (``bench_00.png`` …).
    Eindeutige Stems sind seit der Unterordner-Spiegelung in
    :func:`backend.core.batch.build_output_path` nicht mehr nötig, bleiben aber als zusätzliche
    Absicherung. Inhalt ist identisch über die Buckets — der Bench misst die Wall-Clock-Zeit über
    ``run()``, nicht die Bild-Vielfalt.
    """
    generators = [make_marble_a, make_marble_b, make_wood_a, make_wood_b]
    for i in range(BENCH_FILE_COUNT):
        sub = src / f"bucket_{i:02d}"
        sub.mkdir()
        gen = generators[i % len(generators)]
        path = gen(sub)
        path.rename(sub / f"bench_{i:02d}.png")


@pytest.mark.bench
def test_batch_run_smoke_bench_under_30s(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    _populate_src(src)

    job = build_job(
        src,
        out,
        source_cm=(60, 60),
        target_cm=(2, 2),
        dpi=72,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        overwrite=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )
    assert len(job.entries) == BENCH_FILE_COUNT

    start = time.perf_counter()
    result = run(job)
    duration = time.perf_counter() - start

    assert result.done_count == BENCH_FILE_COUNT
    assert result.failed_count == 0
    assert duration < BENCH_TIME_LIMIT_S, (
        f"Batch-Smoke-Bench dauerte {duration:.2f} s "
        f"(Limit {BENCH_TIME_LIMIT_S:.1f} s, {BENCH_FILE_COUNT} Files). "
        "Vor Numba/Cython erst py-spy-Profil ziehen."
    )
