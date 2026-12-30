"""Tests für :mod:`backend.core.index_store` — Daten-Modell.

Schwerpunkt: Frozen-Verhalten, JSON-Round-Trip, Schema-Drift im :class:`TextureIndex` und im
eingebetteten :class:`Fingerprint`, POSIX-Pfad-Konvention. File-IO-Tests liegen in
``test_index_store_io.py``; Walk und Update kommen.
"""

from __future__ import annotations

from dataclasses import FrozenInstanceError

import pytest

from backend.core.fingerprints import Fingerprint
from backend.core.index_store import (
    INDEX_SCHEMA_VERSION,
    IndexEntry,
    IndexStoreError,
    TextureIndex,
)


def _make_fp(seed: int = 0xDEADBEEF) -> Fingerprint:
    """Ein Fingerprint mit nicht-trivialen Feldern in beiden Slots."""
    return Fingerprint(
        phash=seed,
        glcm=(123.4, 0.25, 0.75, -0.5),
        schema_version=1,
    )


def _make_entry(path: str = "stein/marmor_01.jpg") -> IndexEntry:
    return IndexEntry(
        relative_path=path,
        mtime_ns=1_715_347_380_123_456_000,
        size_bytes=412_338,
        fingerprint=_make_fp(),
    )


def _make_index() -> TextureIndex:
    entry_a = _make_entry("stein/marmor_01.jpg")
    entry_b = IndexEntry(
        relative_path="holz/eiche_03.png",
        mtime_ns=1_715_347_999_999_999_999,
        size_bytes=98_765,
        fingerprint=_make_fp(seed=0x0123456789ABCDEF),
    )
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={entry_a.relative_path: entry_a, entry_b.relative_path: entry_b},
    )


# --- Frozen / immutable -------------------------------------------------------


def test_index_entry_is_frozen() -> None:
    entry = _make_entry()
    with pytest.raises(FrozenInstanceError):
        entry.mtime_ns = 0  # type: ignore[misc]


def test_index_entry_size_assignment_raises() -> None:
    entry = _make_entry()
    with pytest.raises(FrozenInstanceError):
        entry.size_bytes = 0  # type: ignore[misc]


def test_texture_index_is_frozen() -> None:
    idx = _make_index()
    with pytest.raises(FrozenInstanceError):
        idx.schema_version = 99  # type: ignore[misc]


def test_texture_index_generated_at_is_frozen() -> None:
    idx = _make_index()
    with pytest.raises(FrozenInstanceError):
        idx.generated_at = "2099-01-01T00:00:00Z"  # type: ignore[misc]


# --- IndexEntry.to_dict / from_dict -------------------------------------------


def test_entry_to_dict_omits_relative_path() -> None:
    """Der Pfad ist der dict-Key der Wurzel-`entries` und gehört nicht in den Eintrag."""
    out = _make_entry().to_dict()
    assert "relative_path" not in out
    assert set(out.keys()) == {"mtime_ns", "size_bytes", "fingerprint"}


def test_entry_to_dict_keeps_int_fields_as_int() -> None:
    out = _make_entry().to_dict()
    assert out["mtime_ns"] == 1_715_347_380_123_456_000
    assert isinstance(out["mtime_ns"], int)
    assert out["size_bytes"] == 412_338
    assert isinstance(out["size_bytes"], int)


def test_entry_to_dict_embeds_fingerprint_dict() -> None:
    out = _make_entry().to_dict()
    fp_out = out["fingerprint"]
    assert isinstance(fp_out, dict)
    assert fp_out["schema_version"] == 1
    assert isinstance(fp_out["phash"], str)


def test_entry_round_trip_preserves_equality() -> None:
    entry = _make_entry()
    restored = IndexEntry.from_dict(entry.relative_path, entry.to_dict())
    assert restored == entry


def test_entry_from_dict_normalises_backslash_to_slash() -> None:
    """Defensiv beim Lesen: ein alter Index mit Windows-`\\` darf nicht crashen."""
    entry = IndexEntry.from_dict(
        "stein\\marmor_01.jpg",
        _make_entry().to_dict(),
    )
    assert entry.relative_path == "stein/marmor_01.jpg"


def test_entry_from_dict_rejects_non_dict() -> None:
    with pytest.raises(IndexStoreError, match="dict"):
        IndexEntry.from_dict("foo.png", [1, 2, 3])  # type: ignore[arg-type]


def test_entry_from_dict_rejects_missing_mtime_ns() -> None:
    with pytest.raises(IndexStoreError, match="mtime_ns"):
        IndexEntry.from_dict(
            "foo.png",
            {"size_bytes": 1, "fingerprint": _make_fp().to_dict()},
        )


def test_entry_from_dict_rejects_string_mtime_ns() -> None:
    with pytest.raises(IndexStoreError, match="mtime_ns"):
        IndexEntry.from_dict(
            "foo.png",
            {
                "mtime_ns": "1234",
                "size_bytes": 1,
                "fingerprint": _make_fp().to_dict(),
            },
        )


def test_entry_from_dict_rejects_bool_mtime_ns() -> None:
    """``bool`` ist Sub-Typ von ``int`` — explizit ablehnen."""
    with pytest.raises(IndexStoreError, match="mtime_ns"):
        IndexEntry.from_dict(
            "foo.png",
            {
                "mtime_ns": True,
                "size_bytes": 1,
                "fingerprint": _make_fp().to_dict(),
            },
        )


def test_entry_from_dict_rejects_missing_size_bytes() -> None:
    with pytest.raises(IndexStoreError, match="size_bytes"):
        IndexEntry.from_dict(
            "foo.png",
            {"mtime_ns": 1, "fingerprint": _make_fp().to_dict()},
        )


def test_entry_from_dict_rejects_missing_fingerprint() -> None:
    with pytest.raises(IndexStoreError, match="fingerprint"):
        IndexEntry.from_dict("foo.png", {"mtime_ns": 1, "size_bytes": 1})


def test_entry_from_dict_repackages_fingerprint_drift() -> None:
    """Eingebetteter Fingerprint-Schema-Drift wird zu IndexStoreError umgepackt."""
    bad_fp = {"schema_version": 99, "phash": "00", "glcm": [0, 0, 0, 0]}
    with pytest.raises(IndexStoreError, match="Fingerprint"):
        IndexEntry.from_dict(
            "foo.png",
            {"mtime_ns": 1, "size_bytes": 1, "fingerprint": bad_fp},
        )


# --- TextureIndex.to_dict / from_dict -----------------------------------------


def test_index_to_dict_top_level_fields() -> None:
    out = _make_index().to_dict()
    assert out["schema_version"] == INDEX_SCHEMA_VERSION
    assert out["generated_at"] == "2026-05-10T14:23:00Z"
    assert out["root"] == "."
    assert isinstance(out["entries"], dict)


def test_index_to_dict_entry_keys_match_relative_paths() -> None:
    out = _make_index().to_dict()
    assert set(out["entries"].keys()) == {"stein/marmor_01.jpg", "holz/eiche_03.png"}


def test_index_round_trip_preserves_equality() -> None:
    idx = _make_index()
    restored = TextureIndex.from_dict(idx.to_dict())
    assert restored == idx


def test_index_round_trip_with_empty_entries() -> None:
    idx = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={},
    )
    assert TextureIndex.from_dict(idx.to_dict()) == idx


def test_index_from_dict_rejects_wrong_schema_version() -> None:
    with pytest.raises(IndexStoreError, match="schema_version"):
        TextureIndex.from_dict(
            {
                "schema_version": 99,
                "generated_at": "2026-05-10T14:23:00Z",
                "root": ".",
                "entries": {},
            }
        )


def test_index_from_dict_rejects_missing_schema_version() -> None:
    with pytest.raises(IndexStoreError, match="schema_version"):
        TextureIndex.from_dict({"generated_at": "2026-05-10T14:23:00Z", "root": ".", "entries": {}})


def test_index_from_dict_rejects_missing_generated_at() -> None:
    with pytest.raises(IndexStoreError, match="generated_at"):
        TextureIndex.from_dict({"schema_version": INDEX_SCHEMA_VERSION, "root": ".", "entries": {}})


def test_index_from_dict_rejects_non_string_generated_at() -> None:
    with pytest.raises(IndexStoreError, match="generated_at"):
        TextureIndex.from_dict(
            {
                "schema_version": INDEX_SCHEMA_VERSION,
                "generated_at": 12345,
                "root": ".",
                "entries": {},
            }
        )


def test_index_from_dict_rejects_missing_root() -> None:
    with pytest.raises(IndexStoreError, match="root"):
        TextureIndex.from_dict(
            {
                "schema_version": INDEX_SCHEMA_VERSION,
                "generated_at": "2026-05-10T14:23:00Z",
                "entries": {},
            }
        )


def test_index_from_dict_rejects_non_dict_entries() -> None:
    with pytest.raises(IndexStoreError, match="entries"):
        TextureIndex.from_dict(
            {
                "schema_version": INDEX_SCHEMA_VERSION,
                "generated_at": "2026-05-10T14:23:00Z",
                "root": ".",
                "entries": [1, 2, 3],
            }
        )


def test_index_from_dict_rejects_non_dict_input() -> None:
    with pytest.raises(IndexStoreError, match="dict"):
        TextureIndex.from_dict([1, 2, 3])  # type: ignore[arg-type]


def test_index_from_dict_propagates_entry_validation() -> None:
    """Jeder Eintrag wird validiert; Fehler propagieren mit Pfad-Hinweis."""
    bad_data = {
        "schema_version": INDEX_SCHEMA_VERSION,
        "generated_at": "2026-05-10T14:23:00Z",
        "root": ".",
        "entries": {"foo.png": {"mtime_ns": "not-an-int", "size_bytes": 1}},
    }
    with pytest.raises(IndexStoreError, match="foo.png"):
        TextureIndex.from_dict(bad_data)
