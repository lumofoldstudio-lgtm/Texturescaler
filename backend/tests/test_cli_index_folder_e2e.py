"""subprocess-E2E-Tests für :mod:`backend.cli.index_folder`.

Ergänzt :mod:`test_cli_index_folder_unit` um echte
``python -m backend.cli.index_folder``-Läufe. Geprüft wird:

* Happy-Path produziert eine lesbare ``_textureindex.json`` und die zwei Summary-Zeilen auf stdout.
* Idempotenz: zweiter Lauf zeigt ``reused: 3, new: 0``.
* ``--rebuild`` erzwingt ``new: 3, reused: 0``.
* Korrupte Datei (0 Byte) → ``skipped: 1``, Exit 0.
* ``--folder`` zeigt auf einen nicht existierenden Pfad → Exit 1.
* Vor-existierender Alt-Index mit ``schema_version=99`` ohne
  ``--rebuild`` → Exit 2 mit Klartext-Hinweis auf ``--rebuild``.
* ``--help`` enthält die wichtigsten Substrings (Exit-Code-Tabelle,
  Flag-Namen).

Coverage-Hinweis: subprocess-Aufrufe werden von ``pytest-cov`` ohne ``--cov-context`` nicht erfasst
— die CLI-Logik ist über ``test_cli_index_folder_unit`` mit ``main(argv=...)``-Mocks abgedeckt;
hier zählt nur die End-to-End-Verdrahtung.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

from backend.core.index_store import INDEX_FILENAME, read_index
from backend.tests._fingerprint_sample_generators import (
    make_marble_a,
    make_wood_a,
    make_wood_b,
)

# Repo-Root: backend/tests/test_…e2e.py → backend/tests → backend → repo.
_REPO_ROOT = Path(__file__).resolve().parents[2]


def _run(*args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    """Starte die CLI als Subprozess (cwd = Repo-Root, damit ``-m`` greift)."""
    return subprocess.run(
        [sys.executable, "-m", "backend.cli.index_folder", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


@pytest.fixture
def sample_folder(tmp_path: Path) -> Path:
    """Drei prozedurale Samples in ``tmp_path/`` und ``tmp_path/sub/``.

    Layout identisch zum Walk-Test in :mod:`test_index_store_walk`,
    damit beide Suiten gegen die gleiche Realität testen.
    """
    sub = tmp_path / "sub"
    sub.mkdir()
    make_wood_a(tmp_path)
    make_marble_a(sub)
    make_wood_b(sub)
    return tmp_path


def test_e2e_happy_path_exit_zero(sample_folder: Path) -> None:
    result = _run("--folder", str(sample_folder), "--quiet")

    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    index_path = sample_folder / INDEX_FILENAME
    assert index_path.is_file()

    # JSON ist über das Modul wieder ladbar (Round-Trip-Smoke).
    idx = read_index(sample_folder)
    assert idx is not None
    assert set(idx.entries) == {"wood_a.png", "sub/marble_a.png", "sub/wood_b.png"}

    # Summary-Zeilen:
    assert "Indexed: 3 (new: 3, reused: 0, skipped: 0, removed: 0)" in result.stdout
    assert f"Index: {index_path}" in result.stdout


def test_e2e_second_run_reuses_all(sample_folder: Path) -> None:
    first = _run("--folder", str(sample_folder), "--quiet")
    assert first.returncode == 0, f"first stderr=\n{first.stderr}"

    second = _run("--folder", str(sample_folder), "--quiet")
    assert second.returncode == 0, f"second stderr=\n{second.stderr}"
    assert "Indexed: 3 (new: 0, reused: 3, skipped: 0, removed: 0)" in second.stdout


def test_e2e_rebuild_forces_new(sample_folder: Path) -> None:
    first = _run("--folder", str(sample_folder), "--quiet")
    assert first.returncode == 0

    second = _run("--folder", str(sample_folder), "--rebuild", "--quiet")
    assert second.returncode == 0, f"stderr=\n{second.stderr}"
    assert "Indexed: 3 (new: 3, reused: 0, skipped: 0, removed: 0)" in second.stdout


def test_e2e_corrupt_file_is_skipped_exit_zero(sample_folder: Path) -> None:
    """0-Byte-PNG: Lauf läuft durch, ``skipped: 1``, Exit 0."""
    (sample_folder / "broken.png").write_bytes(b"")

    result = _run("--folder", str(sample_folder), "--quiet")

    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    assert "Indexed: 3 (new: 3, reused: 0, skipped: 1, removed: 0)" in result.stdout
    # Die Walk-Phase loggt die Warning; in der Test-Subprozess-Sicht steht sie
    # auf stderr (basicConfig stream=sys.stderr).
    assert "broken.png" in result.stderr


def test_e2e_validation_error_exit_one(tmp_path: Path) -> None:
    """Nicht existierender ``--folder`` → Exit 1, Klartext-stderr, kein Traceback."""
    result = _run("--folder", str(tmp_path / "weg"))

    assert result.returncode == 1
    assert "Fehler:" in result.stderr
    assert "existiert nicht" in result.stderr
    assert "Traceback" not in result.stderr


def test_e2e_corrupt_alt_index_exit_two(sample_folder: Path) -> None:
    """``schema_version=99`` ohne ``--rebuild`` → Exit 2 + Hinweis auf ``--rebuild``."""
    bad = {
        "schema_version": 99,
        "generated_at": "2026-05-10T14:23:00Z",
        "root": ".",
        "entries": {},
    }
    (sample_folder / INDEX_FILENAME).write_text(json.dumps(bad), encoding="utf-8")

    result = _run("--folder", str(sample_folder), "--quiet")

    assert result.returncode == 2
    assert "Fehler:" in result.stderr
    assert "--rebuild" in result.stderr
    assert "Traceback" not in result.stderr


def test_e2e_corrupt_alt_index_recovers_with_rebuild(sample_folder: Path) -> None:
    """Mit ``--rebuild`` wird der korrupte Alt-Index überschrieben (Exit 0)."""
    bad = {"schema_version": 99}
    (sample_folder / INDEX_FILENAME).write_text(json.dumps(bad), encoding="utf-8")

    result = _run("--folder", str(sample_folder), "--rebuild", "--quiet")

    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    assert "Indexed: 3 (new: 3, reused: 0, skipped: 0, removed: 0)" in result.stdout


@pytest.mark.parametrize(
    "needle",
    [
        "required arguments",
        "common",
        "exit codes",
        "Validierung",
        "IO",
        "--folder",
        "--rebuild",
        "--quiet",
    ],
)
def test_e2e_help_contains_substrings(needle: str) -> None:
    result = _run("--help")
    assert result.returncode == 0
    assert needle in result.stdout, f"'{needle}' fehlt in --help-Ausgabe"
