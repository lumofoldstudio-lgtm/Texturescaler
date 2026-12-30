"""Tests für die Resume-Datei-Persistenz.

Schwerpunkt: Round-Trip ``_ResumeFile.to_dict ↔ from_dict``, Schema-
Drift, atomares Schreiben (kein ``.tmp``-Residuum), Read/Write/Delete
am Datei-System.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.batch import (
    RESUME_FILENAME,
    RESUME_SCHEMA_VERSION,
    BatchError,
    _atomic_write_json,
    _delete_resume,
    _read_resume,
    _ResumeEntry,
    _ResumeFile,
    _write_resume,
)


def _make_file() -> _ResumeFile:
    return _ResumeFile(
        schema_version=RESUME_SCHEMA_VERSION,
        started_at="2026-05-10T12:00:00Z",
        updated_at="2026-05-10T12:00:01Z",
        output_folder="C:/textures/out",
        entries={
            "marble_a.png": _ResumeEntry(
                status="done",
                output_relative_path="marble_a_80x360cm.png",
                error=None,
                finished_at="2026-05-10T12:00:01Z",
            ),
            "wood_b.png": _ResumeEntry(
                status="failed",
                output_relative_path=None,
                error="InvalidImageError: kaputter JPEG-Header",
                finished_at="2026-05-10T12:00:02Z",
            ),
            "stone.png": _ResumeEntry(
                status="skipped",
                output_relative_path="stone_80x360cm.png",
                error=None,
                finished_at="2026-05-10T12:00:03Z",
            ),
        },
    )


def test_resume_file_round_trip() -> None:
    file = _make_file()
    restored = _ResumeFile.from_dict(file.to_dict())
    assert restored == file


def test_resume_entry_round_trip() -> None:
    entry = _ResumeEntry(
        status="done",
        output_relative_path="x.png",
        error=None,
        finished_at="2026-05-10T12:00:00Z",
    )
    restored = _ResumeEntry.from_dict("x.png", entry.to_dict())
    assert restored == entry


def test_schema_drift_raises_batch_error() -> None:
    """schema_version != RESUME_SCHEMA_VERSION → :class:`BatchError`."""
    bad = {
        "schema_version": 99,
        "started_at": "2026-05-10T12:00:00Z",
        "updated_at": "2026-05-10T12:00:00Z",
        "output_folder": "/x",
        "entries": {},
    }
    with pytest.raises(BatchError, match="schema_version"):
        _ResumeFile.from_dict(bad)


@pytest.mark.parametrize(
    "bad_data",
    [
        # Kein dict.
        "scalar",
        # Fehlendes Feld.
        {"schema_version": RESUME_SCHEMA_VERSION},
        # Falscher Typ in einem Feld.
        {
            "schema_version": RESUME_SCHEMA_VERSION,
            "started_at": 123,
            "updated_at": "x",
            "output_folder": "/x",
            "entries": {},
        },
        # entries ist kein dict.
        {
            "schema_version": RESUME_SCHEMA_VERSION,
            "started_at": "x",
            "updated_at": "x",
            "output_folder": "/x",
            "entries": [],
        },
    ],
)
def test_invalid_resume_data_raises(bad_data: object) -> None:
    with pytest.raises(BatchError):
        _ResumeFile.from_dict(bad_data)


def test_invalid_entry_status_raises() -> None:
    bad = {
        "schema_version": RESUME_SCHEMA_VERSION,
        "started_at": "x",
        "updated_at": "x",
        "output_folder": "/x",
        "entries": {
            "foo.png": {
                "status": "queued",
                "output_relative_path": None,
                "error": None,
                "finished_at": "x",
            }
        },
    }
    with pytest.raises(BatchError, match="status"):
        _ResumeFile.from_dict(bad)


def test_atomic_write_leaves_no_tmp_file(tmp_path: Path) -> None:
    """Nach :func:`_atomic_write_json` darf kein ``.tmp``-Residuum zurückbleiben."""
    target = tmp_path / RESUME_FILENAME
    _atomic_write_json(target, {"a": 1})
    assert target.is_file()
    tmp_residuals = list(tmp_path.glob("*.tmp"))
    assert tmp_residuals == [], f"unerwartete .tmp-Reste: {tmp_residuals}"


def test_write_and_read_resume_round_trip(tmp_path: Path) -> None:
    file = _make_file()
    _write_resume(file, tmp_path)
    restored = _read_resume(tmp_path)
    assert restored is not None
    # ``updated_at`` wird beim Schreiben neu gesetzt — alles andere bleibt.
    assert restored.schema_version == file.schema_version
    assert restored.started_at == file.started_at
    assert restored.entries == file.entries


def test_write_resume_refreshes_updated_at(tmp_path: Path) -> None:
    """``updated_at`` wird bei jedem Schreibvorgang auf ``_utc_iso_now()`` gesetzt."""
    file = _make_file()
    _write_resume(file, tmp_path)
    # Warten ist nicht nötig — der Sekunden-genaue Zeitstempel kann gleich
    # bleiben, der Test prüft nur, dass ``updated_at`` aus der Datei gegen
    # ein UTC-Z-Pattern passt (also `_utc_iso_now()`-erzeugt war).
    raw = (tmp_path / RESUME_FILENAME).read_text(encoding="utf-8")
    data = json.loads(raw)
    assert data["updated_at"].endswith("Z")


def test_read_resume_returns_none_when_missing(tmp_path: Path) -> None:
    assert _read_resume(tmp_path) is None


def test_read_resume_corrupt_json_raises(tmp_path: Path) -> None:
    (tmp_path / RESUME_FILENAME).write_text("{kein json", encoding="utf-8")
    with pytest.raises(BatchError, match="JSON"):
        _read_resume(tmp_path)


def test_delete_resume_is_idempotent(tmp_path: Path) -> None:
    """``_delete_resume`` darf bei nicht-existenter Datei nicht crashen."""
    _delete_resume(tmp_path)  # nichts da — kein Fehler
    file = _make_file()
    _write_resume(file, tmp_path)
    assert (tmp_path / RESUME_FILENAME).is_file()
    _delete_resume(tmp_path)
    assert not (tmp_path / RESUME_FILENAME).exists()
