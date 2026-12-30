"""Schreibt die Quilt-Test-Samples nach ``backend/tests/fixtures/quilt_samples/``.

Aufruf::

    python -m scripts.generate_quilt_test_samples

Idempotent: gleicher Aufruf erzeugt bit-identische Outputs (bei gleicher Pillow-Version). Die
Generator-Funktionen liegen in :mod:`backend.tests._quilt_sample_generators`. Outputs sind die fünf
festgelegten 128×128-RGB-Texturen — Grundlage der manuellen Sichtprüfung sowie der Goldens in
``backend/tests/golden/quilting/hashes.json``.
"""

from __future__ import annotations

import sys
from pathlib import Path

from backend.tests._quilt_sample_generators import generate_all

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET_DIR = REPO_ROOT / "backend" / "tests" / "fixtures" / "quilt_samples"


def main() -> int:
    paths = generate_all(TARGET_DIR)
    for path in paths:
        size = path.stat().st_size
        print(f"  {path.relative_to(REPO_ROOT)} ({size} B)")
    print(f"-> {len(paths)} Samples in {TARGET_DIR.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
