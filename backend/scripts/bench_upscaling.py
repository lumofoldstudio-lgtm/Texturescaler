"""Profiling-Skript für :func:`backend.core.upscaling.upscale`.

Misst Wall-Clock und Durchsatz für 256² → 1024², 1024² → 4096² und
4096² → 8192² in beiden Modi (``lanczos``, ``bicubic``) und druckt eine
Markdown-Tabelle nach stdout. **Kein Test-Harness** — Skript für
gelegentliches Profiling, ohne Schwellen oder CI-Anbindung. Der harte
Regressions-Anker liegt in ``backend/tests/test_upscaling.py``
(``test_lanczos_1024_to_4096_under_5s``).

Aufruf::

    python -m backend.scripts.bench_upscaling

Optional ``--repeats N`` (Default 3) für stabilere Mediane auf
beschäftigten Maschinen.
"""

from __future__ import annotations

import argparse
import statistics
import sys
import time
from typing import get_args

import numpy as np

from backend.core.upscaling import Mode, upscale

# (Source-Kantenlänge in px, Faktor) — Faktor 4× ist der Hauptfall; 8192² als Stresstest oberhalb
# realer Anwendungsgrößen.
_CASES: tuple[tuple[int, int], ...] = (
    (256, 4),
    (1024, 4),
    (4096, 2),
)


def _make_source(side_px: int, *, seed: int = 0) -> np.ndarray:
    """Deterministisches uint8-RGB-Sample (Inhalt ist für Wall-Clock egal)."""
    rng = np.random.default_rng(seed=seed)
    return rng.integers(0, 256, (side_px, side_px, 3), dtype=np.uint8)


def _measure(source: np.ndarray, *, factor: float, mode: Mode, repeats: int) -> float:
    """Median-Wall-Clock über ``repeats`` Läufe in Sekunden."""
    durations: list[float] = []
    for _ in range(repeats):
        start = time.perf_counter()
        upscale(source, factor=factor, mode=mode)
        durations.append(time.perf_counter() - start)
    return statistics.median(durations)


def _format_row(
    *,
    src_side: int,
    factor: int,
    mode: str,
    seconds: float,
    out_pixels: int,
) -> str:
    """Markdown-Tabellenzeile: Source, Target, Mode, s, MPx/s."""
    target_side = src_side * factor
    mpx_per_s = (out_pixels / 1_000_000) / seconds if seconds > 0 else float("inf")
    return f"| {src_side}² | {target_side}² | {mode:<8} | {seconds:7.3f} | {mpx_per_s:8.1f} |"


def _print_table(rows: list[str]) -> None:
    """Markdown-Tabelle nach stdout (Header + Trenner + Daten-Zeilen)."""
    print("| Source  | Target  | Mode     | Zeit (s) | MPx/s    |")
    print("|---------|---------|----------|----------|----------|")
    for row in rows:
        print(row)


def main(argv: list[str] | None = None) -> int:
    """CLI-Eintrittspunkt."""
    parser = argparse.ArgumentParser(
        prog="python -m backend.scripts.bench_upscaling",
        description="Wall-Clock-Bench für upscale() (Lanczos/Bicubic).",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=3,
        help="Anzahl Läufe pro Zelle (Median wird gedruckt). Default: 3.",
    )
    ns = parser.parse_args(argv)
    if ns.repeats < 1:
        print("--repeats muss ≥ 1 sein", file=sys.stderr)
        return 1

    rows: list[str] = []
    for src_side, factor in _CASES:
        source = _make_source(src_side)
        target_side = src_side * factor
        out_pixels = target_side * target_side
        for mode in get_args(Mode):
            seconds = _measure(source, factor=float(factor), mode=mode, repeats=ns.repeats)
            rows.append(
                _format_row(
                    src_side=src_side,
                    factor=factor,
                    mode=mode,
                    seconds=seconds,
                    out_pixels=out_pixels,
                )
            )

    _print_table(rows)
    return 0


if __name__ == "__main__":
    sys.exit(main())
