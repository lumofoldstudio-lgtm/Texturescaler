"""subprocess-E2E-Tests für :mod:`backend.cli.find_similar`.

Ergänzt :mod:`test_cli_find_similar_unit` um echte
``python -m backend.cli.find_similar``-Läufe. Geprüft wird:

* Happy-Path produziert exakt ``--top``-Zeilen im Format ``<rank>: <relative_path> <score>%`` mit
  zwei Dezimalstellen, Top-1 ist die Query selbst (Score 100.00 — Self-Distance).
* ``--top`` schneidet die Liste korrekt ab.
* Fehlender Index → Exit 2 mit Hinweis auf ``index_folder.py``.
* Korrupter Alt-Index → Exit 2 mit Hinweis auf ``--rebuild``.
* Nicht-existente Query → Exit 1.
* ``--folder`` zeigt auf Datei statt Ordner → Exit 1.
* Kaputtes Query-Bild (0-Byte-PNG) → Exit 1 mit Klartext.
* ``--help`` enthält die wichtigsten Substrings.

Coverage-Hinweis: subprocess-Aufrufe werden ohne ``--cov-context`` nicht erfasst — die CLI-Logik
ist über ``test_cli_find_similar_unit`` mit ``main(argv=...)``-Mocks abgedeckt; hier zählt nur die
End-to-End-Verdrahtung.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from backend.core.index_store import (
    INDEX_FILENAME,
    build_or_update_index,
    write_index,
)
from backend.tests._fingerprint_sample_generators import (
    make_marble_a,
    make_marble_b,
    make_wood_a,
    make_wood_b,
)

# Repo-Root: backend/tests/test_…e2e.py → backend/tests → backend → repo.
_REPO_ROOT = Path(__file__).resolve().parents[2]

# ``\s*`` vor dem Rang erlaubt führendes Padding (z. B. " 1: ..." bei zweistelliger top-Breite).
# Score hat fix zwei Dezimalstellen.
_HIT_LINE_RE = re.compile(r"^\s*\d+:\s+\S+\s+\d+\.\d{2}%$")


def _run(*args: str, timeout: float = 60.0) -> subprocess.CompletedProcess[str]:
    """Starte die CLI als Subprozess (cwd = Repo-Root, damit ``-m`` greift)."""
    return subprocess.run(
        [sys.executable, "-m", "backend.cli.find_similar", *args],
        cwd=_REPO_ROOT,
        capture_output=True,
        text=True,
        timeout=timeout,
    )


@pytest.fixture
def indexed_samples(tmp_path: Path) -> tuple[Path, Path]:
    """Vier Sample-Bilder + frischer Index in ``tmp_path``.

    Liefert ``(folder, marble_a_path)`` — der Aufrufer kennt den Pfad
    zum Marble-Sample direkt, weil mehrere Tests ihn als Query brauchen.
    """
    make_marble_a(tmp_path)
    make_marble_b(tmp_path)
    make_wood_a(tmp_path)
    make_wood_b(tmp_path)
    result = build_or_update_index(tmp_path)
    write_index(tmp_path, result.index)
    return tmp_path, tmp_path / "marble_a.png"


def test_e2e_happy_path_top_4(indexed_samples: tuple[Path, Path]) -> None:
    folder, query = indexed_samples
    result = _run("--query", str(query), "--folder", str(folder), "--top", "4", "--quiet")

    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    lines = result.stdout.splitlines()
    assert len(lines) == 4
    for line in lines:
        assert _HIT_LINE_RE.match(line), f"Zeile passt nicht aufs Format: {line!r}"

    # Top-1 ist die Query selbst — Distanz 0 → Score 100.00.
    assert lines[0].lstrip().startswith("1: marble_a.png")
    assert "100.00%" in lines[0]


def test_e2e_top_limit_two(indexed_samples: tuple[Path, Path]) -> None:
    folder, query = indexed_samples
    result = _run("--query", str(query), "--folder", str(folder), "--top", "2", "--quiet")

    assert result.returncode == 0, f"stderr=\n{result.stderr}"
    lines = result.stdout.splitlines()
    assert len(lines) == 2


def test_e2e_marble_query_ranks_marble_b_above_wood(
    indexed_samples: tuple[Path, Path],
) -> None:
    """Sample-Ranking-Smoke auf der CLI-Ebene (qualitativ)."""
    folder, query = indexed_samples
    result = _run("--query", str(query), "--folder", str(folder), "--top", "4", "--quiet")

    assert result.returncode == 0
    lines = result.stdout.splitlines()
    paths = [line.split(":", 1)[1].strip().split()[0] for line in lines]
    # Top-1 = self, Top-2 muss marble_b sein (gleiche Klasse näher als wood).
    assert paths[0] == "marble_a.png"
    assert paths[1] == "marble_b.png", f"Erwartet marble_b auf Rang 2, war: {paths}"


def test_e2e_no_index_returns_two(tmp_path: Path) -> None:
    query = tmp_path / "q.png"
    make_marble_a(tmp_path)  # legt marble_a.png als gültiges Query-Bild ab
    query = tmp_path / "marble_a.png"

    empty = tmp_path / "leer"
    empty.mkdir()
    result = _run("--query", str(query), "--folder", str(empty), "--quiet")

    assert result.returncode == 2
    assert "kein _textureindex.json" in result.stderr
    assert "index_folder" in result.stderr
    assert "Traceback" not in result.stderr


def test_e2e_corrupt_alt_index_returns_two(indexed_samples: tuple[Path, Path]) -> None:
    folder, query = indexed_samples
    bad = {
        "schema_version": 99,
        "generated_at": "2026-05-10T14:23:00Z",
        "root": ".",
        "entries": {},
    }
    (folder / INDEX_FILENAME).write_text(json.dumps(bad), encoding="utf-8")

    result = _run("--query", str(query), "--folder", str(folder), "--quiet")

    assert result.returncode == 2
    assert "Fehler:" in result.stderr
    assert "--rebuild" in result.stderr
    assert "Traceback" not in result.stderr


def test_e2e_missing_query_returns_one(indexed_samples: tuple[Path, Path]) -> None:
    folder, _ = indexed_samples
    result = _run("--query", str(folder / "weg.png"), "--folder", str(folder), "--quiet")

    assert result.returncode == 1
    assert "Fehler:" in result.stderr
    assert "existiert nicht" in result.stderr
    assert "Traceback" not in result.stderr


def test_e2e_folder_is_file_returns_one(tmp_path: Path) -> None:
    query = tmp_path / "q.png"
    make_marble_a(tmp_path)
    query = tmp_path / "marble_a.png"
    fake_folder = tmp_path / "datei.txt"
    fake_folder.write_text("nope", encoding="utf-8")

    result = _run("--query", str(query), "--folder", str(fake_folder), "--quiet")

    assert result.returncode == 1
    assert "kein Verzeichnis" in result.stderr


def test_e2e_broken_query_image_returns_one(indexed_samples: tuple[Path, Path]) -> None:
    """0-Byte-PNG als Query → ``InvalidImageError`` → Exit 1."""
    folder, _ = indexed_samples
    broken = folder / "broken.png"
    broken.write_bytes(b"")

    result = _run("--query", str(broken), "--folder", str(folder), "--quiet")

    assert result.returncode == 1
    assert "Fehler:" in result.stderr
    assert "broken.png" in result.stderr
    assert "Traceback" not in result.stderr


@pytest.mark.parametrize(
    "needle",
    [
        "required arguments",
        "common",
        "exit codes",
        "Validierung",
        "IO",
        "--query",
        "--folder",
        "--top",
        "--quiet",
        "index_folder",
    ],
)
def test_e2e_help_contains_substrings(needle: str) -> None:
    result = _run("--help")
    assert result.returncode == 0
    assert needle in result.stdout, f"'{needle}' fehlt in --help-Ausgabe"
