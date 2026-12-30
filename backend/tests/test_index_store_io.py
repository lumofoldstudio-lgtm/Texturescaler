"""Tests für :mod:`backend.core.index_store` — JSON-Read/Write.

Schwerpunkt: ``read_index`` / ``write_index`` Round-Trip auf der Disk, atomares Schreiben,
POSIX-Pfad-Konvention im geschriebenen JSON, saubere Fehler-Pfade bei korrupter JSON-Datei und beim
Schreib-Fehler. Walk und inkrementelles Update kommen.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from backend.core.fingerprints import Fingerprint
from backend.core.index_store import (
    INDEX_FILENAME,
    INDEX_SCHEMA_VERSION,
    IndexEntry,
    IndexStoreError,
    TextureIndex,
    read_index,
    write_index,
)


def _make_index() -> TextureIndex:
    entry_a = IndexEntry(
        relative_path="stein/marmor_01.jpg",
        mtime_ns=1_715_347_380_123_456_000,
        size_bytes=412_338,
        fingerprint=Fingerprint(
            phash=0x0123456789ABCDEF,
            glcm=(123.4, 0.25, 0.75, -0.5),
        ),
    )
    entry_b = IndexEntry(
        relative_path="holz/eiche_03.png",
        mtime_ns=1_715_347_999_999_999_999,
        size_bytes=98_765,
        fingerprint=Fingerprint(phash=0xFEDCBA9876543210),
    )
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={entry_a.relative_path: entry_a, entry_b.relative_path: entry_b},
    )


# --- read_index ---------------------------------------------------------------


def test_read_index_returns_none_when_file_missing(tmp_path: Path) -> None:
    """Erstindex ist ein normaler Pfad, kein Fehler."""
    assert read_index(tmp_path) is None


def test_read_index_returns_none_when_only_unrelated_files_present(tmp_path: Path) -> None:
    (tmp_path / "irgendwas.txt").write_text("hallo", encoding="utf-8")
    assert read_index(tmp_path) is None


def test_read_index_rejects_invalid_json(tmp_path: Path) -> None:
    (tmp_path / INDEX_FILENAME).write_text("{ broken", encoding="utf-8")
    with pytest.raises(IndexStoreError, match="kein gültiges JSON"):
        read_index(tmp_path)


def test_read_index_error_includes_path(tmp_path: Path) -> None:
    (tmp_path / INDEX_FILENAME).write_text("{ broken", encoding="utf-8")
    with pytest.raises(IndexStoreError) as exc_info:
        read_index(tmp_path)
    assert INDEX_FILENAME in str(exc_info.value)


def test_read_index_rejects_schema_drift(tmp_path: Path) -> None:
    bad = {
        "schema_version": 99,
        "generated_at": "2026-05-10T14:23:00Z",
        "root": ".",
        "entries": {},
    }
    (tmp_path / INDEX_FILENAME).write_text(json.dumps(bad), encoding="utf-8")
    with pytest.raises(IndexStoreError, match="schema_version"):
        read_index(tmp_path)


def test_read_index_rejects_non_dict_root(tmp_path: Path) -> None:
    (tmp_path / INDEX_FILENAME).write_text(json.dumps([1, 2, 3]), encoding="utf-8")
    with pytest.raises(IndexStoreError, match="dict"):
        read_index(tmp_path)


# --- write_index --------------------------------------------------------------


def test_write_index_creates_file(tmp_path: Path) -> None:
    idx = _make_index()
    written = write_index(tmp_path, idx)
    assert written == tmp_path / INDEX_FILENAME
    assert written.exists()


def test_write_index_returns_path(tmp_path: Path) -> None:
    written = write_index(tmp_path, _make_index())
    assert written.name == INDEX_FILENAME
    assert written.parent == tmp_path


def test_write_index_round_trip_preserves_index(tmp_path: Path) -> None:
    idx = _make_index()
    write_index(tmp_path, idx)
    restored = read_index(tmp_path)
    assert restored == idx


def test_write_index_rejects_wrong_schema_version(tmp_path: Path) -> None:
    bad_idx = TextureIndex(
        schema_version=99,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={},
    )
    with pytest.raises(IndexStoreError, match="schema_version"):
        write_index(tmp_path, bad_idx)


def test_write_index_uses_posix_separators_in_keys(tmp_path: Path) -> None:
    """Geschriebenes JSON enthält niemals Windows-`\\` als Pfad-Trenner."""
    write_index(tmp_path, _make_index())
    raw = (tmp_path / INDEX_FILENAME).read_text(encoding="utf-8")
    assert "\\" not in raw  # weder im Schlüssel noch sonstwo
    assert "stein/marmor_01.jpg" in raw
    assert "holz/eiche_03.png" in raw


def test_write_index_emits_sorted_keys(tmp_path: Path) -> None:
    """`sort_keys=True` macht den Index diff-freundlich für git-Reviews."""
    write_index(tmp_path, _make_index())
    raw = (tmp_path / INDEX_FILENAME).read_text(encoding="utf-8")
    parsed = json.loads(raw)
    # Top-Level-Felder müssen alphabetisch erscheinen (Python 3.7+ erhält
    # Insertion-Order beim Parsen).
    assert list(parsed.keys()) == sorted(parsed.keys())
    # Zwei-Eintrags-Index: auch die Pfad-Schlüssel sind sortiert.
    assert list(parsed["entries"].keys()) == sorted(parsed["entries"].keys())


def test_write_index_overwrites_existing(tmp_path: Path) -> None:
    write_index(tmp_path, _make_index())
    smaller = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-11T00:00:00Z",
        root=".",
        entries={},
    )
    write_index(tmp_path, smaller)
    restored = read_index(tmp_path)
    assert restored == smaller


def test_write_index_does_not_leave_tmp_file_behind(tmp_path: Path) -> None:
    write_index(tmp_path, _make_index())
    leftovers = list(tmp_path.glob(f"{INDEX_FILENAME}.tmp"))
    assert leftovers == []


# --- Atomares Schreiben --------------------------------------------------


def test_atomic_write_preserves_existing_index_on_replace_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Crash zwischen `write` und `replace` lässt den vorherigen Index intakt."""
    original = _make_index()
    write_index(tmp_path, original)

    # Simulate Strg+C genau zwischen tmp-write und atomarem rename.
    from backend.utils import atomic_io

    def boom(_src: str, _dst: str) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(atomic_io.os, "replace", boom)

    new_idx = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2099-12-31T23:59:59Z",
        root=".",
        entries={},
    )
    with pytest.raises(KeyboardInterrupt):
        write_index(tmp_path, new_idx)

    # Vorheriger Index unangetastet
    restored = read_index(tmp_path)
    assert restored == original

    # Die eigene temporäre Datei wird auch beim Abbruch weggeräumt.
    assert [p.name for p in tmp_path.iterdir()] == [INDEX_FILENAME]


def test_write_index_packages_oserror_into_index_store_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """OSError aus dem File-IO-Pfad wird zu IndexStoreError umgepackt."""
    from backend.utils import atomic_io

    def boom(_src: str, _dst: str) -> None:
        raise PermissionError("Datei wird verwendet")

    monkeypatch.setattr(atomic_io.os, "replace", boom)

    with pytest.raises(IndexStoreError, match="konnte nicht geschrieben"):
        write_index(tmp_path, _make_index())
