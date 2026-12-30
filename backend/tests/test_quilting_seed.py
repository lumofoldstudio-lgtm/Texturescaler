"""Tests für :func:`backend.core.quilting.seed_for_tile`.

Prüft die drei (Tile-Mode) verbindlichen Eigenschaften:

* Determinismus innerhalb eines Prozesses,
* Stabilität über Prozessgrenzen hinweg (mit ``PYTHONHASHSEED=random``),
* Smoke-Eindeutigkeit auf einem Stichproben-Set.
"""

from __future__ import annotations

import os
import subprocess
import sys

import numpy as np
import pytest

from backend.core.quilting import seed_for_tile

# --- Determinismus innerhalb eines Prozesses ---------------------------------


@pytest.mark.parametrize(
    ("seed", "tile_x", "tile_y"),
    [
        (0, 0, 0),
        (1, 0, 0),
        (42, 0, 0),
        (1337, 5, 7),
        (2**31 - 1, 100, 200),
    ],
)
def test_seed_for_tile_deterministic_in_process(seed: int, tile_x: int, tile_y: int) -> None:
    """Wiederholte Aufrufe mit denselben Argumenten liefern denselben Wert."""
    a = seed_for_tile(seed, tile_x, tile_y)
    b = seed_for_tile(seed, tile_x, tile_y)
    assert a == b


def test_seed_for_tile_returns_python_int() -> None:
    """Rückgabewert ist ein echtes Python-int (nicht ``np.uint32``).

    Begründung: Aufrufer reichen den Wert an :func:`numpy.random.default_rng`
    weiter; ein np.uint32 ist dort zwar zulässig, aber zur Vermeidung von
    Überlauf-Überraschungen halten wir die API auf dem Python-int-Typ.
    """
    s = seed_for_tile(1, 0, 0)
    assert isinstance(s, int)
    assert not isinstance(s, bool)


# --- Single-Tile-Pfad: nicht entartet -----------------------------------------


@pytest.mark.parametrize("seed", [0, 1, 42, 1337, 2**31 - 1])
def test_single_tile_seed_differs_from_input(seed: int) -> None:
    """``seed_for_tile(s, 0, 0)`` darf nicht trivial gleich ``s`` sein."""
    derived = seed_for_tile(seed, 0, 0)
    assert derived != seed


# --- Smoke-Eindeutigkeit ------------------------------------------------------


def test_seed_for_tile_smoke_no_collisions() -> None:
    """100 zufällige ``(s, x, y)``-Tripel kollidieren nicht.

    Das ist kein strenger Beweis — bei 32 Bit Wertebereich ist die
    Kollisions-Wahrscheinlichkeit für 100 Stichproben aber vernachlässigbar
    (~10^-6). Der Test schlägt erst, wenn die Ableitung degeneriert.
    """
    rng = np.random.default_rng(20260510)
    triples = [(int(s), int(x), int(y)) for s, x, y in rng.integers(0, 2**31 - 1, size=(100, 3))]
    seen: set[int] = set()
    for s, x, y in triples:
        seen.add(seed_for_tile(s, x, y))
    assert len(seen) == len(triples)


# --- Stabilität über Prozessgrenzen ------------------------------------------


def test_seed_for_tile_stable_across_processes() -> None:
    """``seed_for_tile`` liefert in einem frischen Subprozess denselben Wert.

    Wir setzen ``PYTHONHASHSEED=random`` im Subprozess explizit, um auszuschließen, dass eine
    versteckte Abhängigkeit auf die Hash-Randomisierung den Wert beeinflusst.
    """
    expected = seed_for_tile(1, 0, 0)

    env = os.environ.copy()
    env["PYTHONHASHSEED"] = "random"
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from backend.core.quilting import seed_for_tile; print(seed_for_tile(1, 0, 0))",
        ],
        capture_output=True,
        text=True,
        env=env,
        check=True,
    )
    actual = int(result.stdout.strip())
    assert actual == expected
