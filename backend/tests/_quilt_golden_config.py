"""Geteilte Konfiguration für die Quilting-Goldens.

Wird von zwei Stellen genutzt:

* :mod:`scripts.regenerate_quilt_goldens` schreibt Hashes für alle
  ``(sample, seed)``-Kombinationen nach
  ``backend/tests/golden/quilting/hashes.json``.
* :mod:`backend.tests.test_quilting_golden` lädt dieselbe JSON, ruft
  :func:`backend.core.quilting.quilt` mit identischen Parametern auf und
  vergleicht den SHA-256 des Output-Arrays gegen den Goldwert.

Die hier zentralisierten Defaults (``QUILT_PARAMS``, ``SEEDS``,
``GOLDENS_PATH``) garantieren, dass beide Pfade dieselben Inputs nutzen —
kommentarlose Änderung an einer Stelle würde Goldens und Tests
auseinanderlaufen lassen.

Modul-Name beginnt mit Unterstrich, damit Pytest die Datei nicht als
Test-Modul einsammelt.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Final

import numpy as np
from PIL import Image

from backend.core.quilting import quilt
from backend.tests._quilt_sample_generators import SAMPLE_NAMES

REPO_ROOT: Final[Path] = Path(__file__).resolve().parents[2]
SAMPLES_DIR: Final[Path] = REPO_ROOT / "backend" / "tests" / "fixtures" / "quilt_samples"
GOLDENS_PATH: Final[Path] = REPO_ROOT / "backend" / "tests" / "golden" / "quilting" / "hashes.json"

SEEDS: Final[tuple[int, ...]] = (1, 42, 1337)
"""Drei Seeds pro Sample → 15 Hashes insgesamt."""

QUILT_PARAMS: Final[dict[str, object]] = {
    "target_px": (192, 192),
    "patch_px": 32,
    "overlap_px": 8,
    "num_candidates": 50,
    "tolerance": 0.1,
}
"""Quilt-Parameter für die Goldens. Bewusst klein gehalten (192×192 Output), damit der Goldens-Test im
regulären ``pytest -q`` unter zwei Sekunden bleibt — der vollwertige Performance-Bench liegt in
``backend/tests/bench/``."""


def load_sample(name: str) -> np.ndarray:
    """Lade ein Sample-PNG als ``uint8``-RGB-Array."""
    path = SAMPLES_DIR / f"{name}.png"
    with Image.open(path) as img:
        return np.asarray(img.convert("RGB"), dtype=np.uint8)


def hash_quilt(name: str, seed: int) -> str:
    """Erzeuge das Quilt-Output für ``(name, seed)`` und liefere SHA-256-Hex."""
    source = load_sample(name)
    out = quilt(source, seed=seed, **QUILT_PARAMS)  # type: ignore[arg-type]
    return hashlib.sha256(out.tobytes()).hexdigest()


def iter_combinations() -> list[tuple[str, int]]:
    """Alphabetisch sortierte ``(sample_name, seed)``-Tupel — deterministisches Diff."""
    return [(name, seed) for name in sorted(SAMPLE_NAMES) for seed in SEEDS]
