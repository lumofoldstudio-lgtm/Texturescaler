"""Schreibt die Test-Fixtures deterministisch nach ``backend/tests/fixtures/``.

Aufruf::

    python scripts/generate_test_fixtures.py

Idempotent: gleicher Aufruf erzeugt bit-identische Outputs (bei gleicher
Pillow-Version). Die Generator-Funktionen liegen in
:mod:`backend.tests._fixture_generators` und werden von ``conftest.py``
genauso genutzt — die hier eingecheckten Dateien sind ausschließlich für
menschliche Inspektion und Reproduzierbarkeit gedacht; die Test-Suite
selbst regeneriert die Fixtures pro Session in einen Tmp-Pfad.
"""

from __future__ import annotations

import sys
from pathlib import Path

from backend.tests._fixture_generators import generate_ai_samples, generate_all

REPO_ROOT = Path(__file__).resolve().parent.parent
TARGET_DIR = REPO_ROOT / "backend" / "tests" / "fixtures"


def main() -> int:
    paths = generate_all(TARGET_DIR)
    ai_paths = generate_ai_samples(TARGET_DIR)
    for path in [*paths, *ai_paths]:
        size = path.stat().st_size
        print(f"  {path.relative_to(REPO_ROOT)} ({size} B)")
    print(
        f"-> {len(paths)} Fixtures + {len(ai_paths)} AI-Samples "
        f"in {TARGET_DIR.relative_to(REPO_ROOT)}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
