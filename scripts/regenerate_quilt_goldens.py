"""Regeneriert ``backend/tests/golden/quilting/hashes.json`` aus den Samples.

Aufruf::

    python -m scripts.regenerate_quilt_goldens

Nimmt die fünf Samples aus ``backend/tests/fixtures/quilt_samples/``,
ruft :func:`backend.core.quilting.quilt` mit den in
:mod:`backend.tests._quilt_golden_config` zentralisierten Parametern und
drei Seeds auf, hashed das Output-Array und schreibt eine sortierte,
pretty-printed JSON.

**Nur aufrufen, wenn der Algorithmus sich bewusst geändert hat.** Im
Normalbetrieb läuft der Vergleich über
``backend/tests/test_quilting_golden.py``; rote Tests sind ein Hinweis
auf Determinismus-Bruch und gehören untersucht statt überpinselt.

Voraussetzung: Samples existieren — ggf. erst
``python -m scripts.generate_quilt_test_samples`` laufen lassen.
"""

from __future__ import annotations

import json
import sys
from collections import defaultdict
from pathlib import Path

from backend.tests._quilt_golden_config import GOLDENS_PATH, hash_quilt, iter_combinations

REPO_ROOT = Path(__file__).resolve().parent.parent


def main() -> int:
    hashes: dict[str, dict[str, str]] = defaultdict(dict)
    for name, seed in iter_combinations():
        digest = hash_quilt(name, seed)
        hashes[name][f"seed_{seed}"] = digest
        print(f"  {name:<22} seed={seed:<5} -> {digest[:16]}...")

    GOLDENS_PATH.parent.mkdir(parents=True, exist_ok=True)
    sorted_payload = {
        name: dict(sorted(per_seed.items())) for name, per_seed in sorted(hashes.items())
    }
    GOLDENS_PATH.write_text(
        json.dumps(sorted_payload, indent=2, sort_keys=False) + "\n",
        encoding="utf-8",
    )
    n_total = sum(len(v) for v in sorted_payload.values())
    print(f"-> {n_total} Hashes in {GOLDENS_PATH.relative_to(REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
