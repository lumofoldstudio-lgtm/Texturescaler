"""Tests für :func:`backend.core.batch.parse_filename_dimensions`.

Tabellengetriebene Akzeptanz/Ablehnungs-Tests. Edge-Cases:

* ``0x0``, ``10x0``, ``0x10`` → ``None`` (W oder H ≤ 0).
* Unicode-``×``, ``cm``-Suffix, Whitespaces.
* Erste Zahlenpaarung gewinnt (``60x60_4096x4096`` → 60, 60).
* Underscore-Trenner (``60_60``) wird **bewusst nicht** akzeptiert
  (sonst false positive bei ``texture_60_4096``).
"""

from __future__ import annotations

import pytest

from backend.core.batch import parse_filename_dimensions


@pytest.mark.parametrize(
    ("stem", "expected"),
    [
        ("marmor_60x60", (60.0, 60.0)),
        ("marble_60.5x60.5", (60.5, 60.5)),
        ("60x60_stone", (60.0, 60.0)),
        # Unicode-× ist als Trenner ebenfalls erlaubt.
        ("marmor_60×60cm", (60.0, 60.0)),
        # Case-insensitiv für ASCII-X.
        ("Marble_100X200", (100.0, 200.0)),
        # Whitespaces zwischen Zahl und Trenner werden toleriert.
        ("foo 30 x 40 bar", (30.0, 40.0)),
        # Erste Zahlenpaarung gewinnt: 60x60_4096x4096 ist Quell-Größe (60,60), nicht Pixelmaß.
        ("60x60_4096x4096", (60.0, 60.0)),
        # Asymmetrische Maße werden korrekt zugeordnet.
        ("plate_80x360", (80.0, 360.0)),
    ],
)
def test_accepted_filenames(stem: str, expected: tuple[float, float]) -> None:
    assert parse_filename_dimensions(stem) == expected


@pytest.mark.parametrize(
    "stem",
    [
        # Kein Trenner.
        "marmor",
        # Underscore-Trenner ist bewusst nicht akzeptiert (Begründung: sonst bricht
        # `texture_60_4096` als false positive).
        "marmor_60_60",
        # W oder H = 0 — Bug im Filename, fallback statt crash.
        "0x0_strange",
        "10x0_bad",
        "0x60_bad",
        # Nur ein Wert, kein Trenner.
        "stone_60",
    ],
)
def test_rejected_filenames(stem: str) -> None:
    assert parse_filename_dimensions(stem) is None


def test_empty_stem_returns_none() -> None:
    assert parse_filename_dimensions("") is None


def test_decimal_dimensions_round_trip() -> None:
    """Dezimale Maße kommen als Float zurück, ohne Vorzeichen-Drift."""
    result = parse_filename_dimensions("marble_60.5x120.25")
    assert result == (60.5, 120.25)
