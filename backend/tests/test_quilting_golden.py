"""Golden-Tests für die Quilt-Pipeline.

Vergleicht den SHA-256 jedes Quilt-Outputs gegen die in
``backend/tests/golden/quilting/hashes.json`` eingefrorenen Werte.
Aufruf-Parameter und Seeds liegen in
:mod:`backend.tests._quilt_golden_config`, damit sich Goldens-Erzeuger
und Tests dieselbe Wahrheits-Quelle teilen.

Bei einem Mismatch:

* Ist die Pipeline **bewusst** geändert worden, ``hashes.json`` mit
  ``python -m scripts.regenerate_quilt_goldens`` neu schreiben.
* Ist die Pipeline **nicht** bewusst geändert, ist die Determinismus-Garantie verletzt — gehört
  untersucht, **nicht** mit Regenerierung überpinselt.

Die Fehlermeldung enthält Sample-Name, Seed sowie erwarteten und
tatsächlichen Hash, damit ein Diff über die JSON sofort die betroffene
Zeile zeigt.
"""

from __future__ import annotations

import hashlib
import json

import pytest

from backend.core.quilting import quilt
from backend.tests._quilt_golden_config import (
    GOLDENS_PATH,
    QUILT_PARAMS,
    iter_combinations,
    load_sample,
)


def _load_goldens() -> dict[str, dict[str, str]]:
    if not GOLDENS_PATH.exists():
        pytest.fail(
            f"hashes.json fehlt unter {GOLDENS_PATH} — bitte erst "
            "`python -m scripts.regenerate_quilt_goldens` ausführen."
        )
    return json.loads(GOLDENS_PATH.read_text(encoding="utf-8"))


GOLDENS = _load_goldens()


@pytest.mark.parametrize(("sample_name", "seed"), iter_combinations())
def test_quilt_matches_golden(sample_name: str, seed: int) -> None:
    expected = GOLDENS.get(sample_name, {}).get(f"seed_{seed}")
    assert expected is not None, (
        f"kein Golden-Eintrag für sample={sample_name!r}, seed={seed} — hashes.json regenerieren?"
    )
    source = load_sample(sample_name)
    out = quilt(source, seed=seed, **QUILT_PARAMS)  # type: ignore[arg-type]
    actual = hashlib.sha256(out.tobytes()).hexdigest()
    assert actual == expected, (
        f"Goldens-Mismatch für sample={sample_name!r}, seed={seed}\n"
        f"  erwartet: {expected}\n"
        f"  tatsächlich: {actual}"
    )


def test_goldens_cover_all_combinations() -> None:
    """Alle 15 ``(sample, seed)``-Kombinationen sind in der JSON eingetragen."""
    expected = {(name, f"seed_{seed}") for name, seed in iter_combinations()}
    actual = {(name, key) for name, per_seed in GOLDENS.items() for key in per_seed}
    assert actual == expected, (
        f"Goldens-Abdeckung weicht ab — fehlend: {expected - actual}, "
        f"zusätzlich: {actual - expected}"
    )
