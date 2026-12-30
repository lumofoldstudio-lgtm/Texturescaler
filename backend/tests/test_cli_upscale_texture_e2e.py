"""subprocess-E2E-Tests für :mod:`backend.cli.upscale_texture`.

Ergänzt die Unit-Tests aus ``test_cli_upscale_texture_unit.py`` um echte
``python -m backend.cli.upscale_texture``-Läufe. Geprüft wird:

* Happy-Path produziert eine lesbare Output-Datei mit den erwarteten
  Pixel-Maßen (Exit 0).
* Beide Modi (``lanczos``/``bicubic``) laufen End-to-End durch.
* Exit-Codes 1 (Validierung) und 2 (IO) werden mindestens einmal
  getroffen.
* ``--help`` zeigt die zwei Argument-Gruppen und die Exit-Code-Tabelle
  im Epilog (Substring-Smoke, kein Byte-genauer Snapshot — argparse
  bricht je nach Terminal-Breite anders um).

Exit-Code 3 (``UpscaleError``) lässt sich End-to-End nicht sinnvoll
provozieren: ``image_io`` produziert auf der Disk immer ein 3-Kanal-
``uint8``-Bild, also greift keine der Core-Validierungen aus dem
Subprozess heraus. Den Pfad deckt der Unit-Test bereits ab (siehe
``test_cli_upscale_texture_unit.py::test_main_upscale_error_returns_three``).

Coverage-Hinweis: subprocess-Aufrufe werden von ``pytest-cov`` ohne ``--cov-context``-Tricks nicht
erfasst. Akzeptiert; die Logik selbst ist über die Unit-Tests mit ``main(argv=...)``-Mocks
abgedeckt.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from backend.utils.image_io import load_image

# Repo-Root ist drei Ebenen über dieser Datei:
# backend/tests/test_cli_upscale_texture_e2e.py → backend/tests → backend → repo.
_REPO_ROOT = Path(__file__).resolve().parents[2]
_FIXTURE = _REPO_ROOT / "backend" / "tests" / "fixtures" / "quilt_samples" / "noise_speckle.png"


def _run(*args: str, timeout: float = 30.0) -> subprocess.CompletedProcess[str]:
    """Starte das CLI als Subprozess.

    ``cwd=_REPO_ROOT`` ist nötig, damit ``-m backend.cli.upscale_texture``
    das Package findet (Subprocess erbt nicht zwingend einen passenden
    PYTHONPATH). ``sys.executable`` zielt auf den aktiven Interpreter
    (typischerweise das venv des Test-Laufs).
    """
    return subprocess.run(
        [sys.executable, "-m", "backend.cli.upscale_texture", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def test_e2e_happy_path_exit_zero(tmp_path: Path) -> None:
    """End-to-End: 128² Sample → 256² Output mit ``--factor 2``.

    Das Fixture-Sample ``noise_speckle.png`` ist 128 px breit; ``--factor 2``
    ergibt 256² als Output-Auflösung. Output-Pfad muss auf stdout stehen
    (Skript-Pipe-Konvention), Status auf stderr.
    """
    out = tmp_path / "result.png"
    result = _run(
        "--input",
        str(_FIXTURE),
        "--factor",
        "2",
        "--output",
        str(out),
    )
    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    assert out.is_file(), f"Output-Datei fehlt: {out}"
    assert str(out) in result.stdout
    img = load_image(out)
    assert img.shape[:2] == (256, 256)
    # Status-Zeile auf stderr (Lanczos-Default):
    assert "lanczos" in result.stderr


def test_e2e_bicubic_mode_runs_through(tmp_path: Path) -> None:
    """``--mode bicubic`` läuft End-to-End durch und schreibt ein gültiges Bild."""
    out = tmp_path / "result.png"
    result = _run(
        "--input",
        str(_FIXTURE),
        "--factor",
        "2",
        "--mode",
        "bicubic",
        "--output",
        str(out),
    )
    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    assert out.is_file()
    assert load_image(out).shape[:2] == (256, 256)
    assert "bicubic" in result.stderr


def test_e2e_validation_error_exit_one(tmp_path: Path) -> None:
    """``--factor -1`` → Exit 1, Klartext-stderr, kein Traceback."""
    result = _run(
        "--input",
        str(_FIXTURE),
        "--factor",
        "-1",
        "--output",
        str(tmp_path / "result.png"),
    )
    assert result.returncode == 1
    assert "Fehler:" in result.stderr
    assert "--factor" in result.stderr
    assert "Traceback" not in result.stderr


def test_e2e_argparse_missing_required_exit_one(tmp_path: Path) -> None:
    """argparse-SystemExit (fehlendes ``--input``) → Exit 1, nicht 2.

    Schema-Vorgabe: 2 ist IO-reserviert. ``main()`` mappt argparse-Exits explizit auf 1.
    """
    result = _run("--output", str(tmp_path / "result.png"), "--factor", "2")
    assert result.returncode == 1


def test_e2e_corrupt_input_exit_two(tmp_path: Path) -> None:
    """Datei existiert, ist aber kein dekodierbares Bild → Exit 2.

    ``validate_args`` lässt die Datei durch (``Path.is_file()`` ist
    erfüllt); ``load_image`` in der Pipeline-Stufe wirft
    :class:`backend.utils.image_io.InvalidImageError`, das auf Exit 2
    gemappt wird. So bleibt die Trennung „Validierung (1) vs. IO (2)"
    auch im subprocess-Lauf sauber sichtbar.
    """
    bad = tmp_path / "broken.png"
    bad.write_bytes(b"not actually a png")
    result = _run(
        "--input",
        str(bad),
        "--factor",
        "2",
        "--output",
        str(tmp_path / "result.png"),
    )
    assert result.returncode == 2
    assert "Fehler:" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    "needle",
    [
        "required arguments",
        "common",
        "exit codes",
        "Validierung",
        "IO",
        "Algorithmus",
        "--mode",
        "--factor",
    ],
)
def test_e2e_help_contains_substrings(needle: str) -> None:
    """``--help`` schreibt die zwei Gruppen und die Exit-Code-Tabelle.

    Substring-Smoke statt Byte-Snapshot — argparse formatiert je nach
    ``COLUMNS`` anders um, und ein Wrap-Bruch sollte den Test nicht
    rot färben. Wir prüfen nur, dass jede semantisch wichtige Sektion
    überhaupt im Hilfetext landet.
    """
    result = _run("--help")
    assert result.returncode == 0
    assert needle in result.stdout, f"'{needle}' fehlt in --help-Ausgabe"
