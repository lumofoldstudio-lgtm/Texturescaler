"""Tests für :func:`backend.core.index_store.build_or_update_index`.

Schwerpunkt: rekursiver Walk, inkrementelles Update über ``mtime_ns + size_bytes``,
per-Datei-Fehlerbehandlung, Orphan-Removal, ``--rebuild``-Pfad. Round-Trip und atomares Schreiben
werden separat in :mod:`test_index_store_io` abgedeckt.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from unittest import mock

import numpy as np
import pytest

from backend.core import index_store
from backend.core.fingerprints import Fingerprint, FingerprintError
from backend.core.index_store import (
    INDEX_FILENAME,
    INDEX_SCHEMA_VERSION,
    IndexEntry,
    IndexStoreError,
    TextureIndex,
    build_or_update_index,
    iter_image_files,
    write_index,
)
from backend.tests._fingerprint_sample_generators import (
    make_marble_a,
    make_wood_a,
    make_wood_b,
)

# --- Setup --------------------------------------------------------------------


@pytest.fixture
def sample_folder(tmp_path: Path) -> Path:
    """Drei prozedurale Samples in ``tmp_path/sub/`` und ``tmp_path/``.

    Layout (für POSIX-Pfad-Tests im Walker):

    * ``tmp_path/wood_a.png``
    * ``tmp_path/sub/marble_a.png``
    * ``tmp_path/sub/wood_b.png``
    """
    sub = tmp_path / "sub"
    sub.mkdir()
    make_wood_a(tmp_path)
    make_marble_a(sub)
    make_wood_b(sub)
    return tmp_path


def _expected_relative_paths() -> set[str]:
    return {"wood_a.png", "sub/marble_a.png", "sub/wood_b.png"}


# --- iter_image_files ---------------------------------------------------------


def test_iter_image_files_returns_supported_suffixes_only(tmp_path: Path) -> None:
    (tmp_path / "ja.png").write_bytes(b"x")
    (tmp_path / "auch.JPG").write_bytes(b"x")
    (tmp_path / "nein.txt").write_text("hallo", encoding="utf-8")
    (tmp_path / "egal.md").write_text("hallo", encoding="utf-8")

    found = {p.name for p in iter_image_files(tmp_path)}

    assert found == {"ja.png", "auch.JPG"}


def test_iter_image_files_recurses_into_subdirectories(tmp_path: Path) -> None:
    (tmp_path / "a.png").write_bytes(b"x")
    sub = tmp_path / "deep" / "deeper"
    sub.mkdir(parents=True)
    (sub / "b.jpg").write_bytes(b"x")

    found = {p.relative_to(tmp_path).as_posix() for p in iter_image_files(tmp_path)}

    assert found == {"a.png", "deep/deeper/b.jpg"}


def test_iter_image_files_skips_index_file_itself(tmp_path: Path) -> None:
    (tmp_path / "ok.png").write_bytes(b"x")
    (tmp_path / INDEX_FILENAME).write_text("{}", encoding="utf-8")
    (tmp_path / f"{INDEX_FILENAME}.tmp").write_text("{}", encoding="utf-8")

    found = {p.name for p in iter_image_files(tmp_path)}

    assert found == {"ok.png"}


def test_iter_image_files_returns_sorted_order(tmp_path: Path) -> None:
    for name in ["c.png", "a.png", "b.png"]:
        (tmp_path / name).write_bytes(b"x")

    names = [p.name for p in iter_image_files(tmp_path)]

    assert names == sorted(names)


# --- Erstindex ----------------------------------------------------------------


def test_first_run_indexes_all_files_as_new(sample_folder: Path) -> None:
    result = build_or_update_index(sample_folder)

    assert result.new_count == 3
    assert result.reused_count == 0
    assert result.skipped_count == 0
    assert result.removed_count == 0
    assert result.errors == ()


def test_first_run_uses_posix_relative_paths_as_keys(sample_folder: Path) -> None:
    result = build_or_update_index(sample_folder)

    assert set(result.index.entries) == _expected_relative_paths()
    for path in result.index.entries:
        assert "\\" not in path


def test_first_run_sets_schema_version_and_root(sample_folder: Path) -> None:
    result = build_or_update_index(sample_folder)

    assert result.index.schema_version == INDEX_SCHEMA_VERSION
    assert result.index.root == "."


def test_first_run_generated_at_is_iso_utc_z(sample_folder: Path) -> None:
    result = build_or_update_index(sample_folder)

    assert result.index.generated_at.endswith("Z")
    assert "T" in result.index.generated_at


def test_first_run_entries_carry_stat_metadata(sample_folder: Path) -> None:
    result = build_or_update_index(sample_folder)

    entry = result.index.entries["wood_a.png"]
    actual_stat = (sample_folder / "wood_a.png").stat()
    assert entry.mtime_ns == actual_stat.st_mtime_ns
    assert entry.size_bytes == actual_stat.st_size


# --- Idempotenz ---------------------------------------------------------------


def test_second_run_reuses_all_entries(sample_folder: Path) -> None:
    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    second = build_or_update_index(sample_folder)

    assert second.new_count == 0
    assert second.reused_count == 3
    assert second.skipped_count == 0
    assert second.removed_count == 0


def test_second_run_does_not_recompute_fingerprints(
    sample_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cache-Hit darf :func:`compute_fingerprint` nie aufrufen."""
    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    spy = mock.MagicMock(wraps=index_store.compute_fingerprint)
    monkeypatch.setattr(index_store, "compute_fingerprint", spy)

    second = build_or_update_index(sample_folder)

    assert spy.call_count == 0
    assert second.reused_count == 3


# --- Veränderungs-Erkennung ---------------------------------------------------


def test_touch_triggers_recompute_for_single_file(sample_folder: Path) -> None:
    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    target = sample_folder / "wood_a.png"
    new_mtime_ns = first.index.entries["wood_a.png"].mtime_ns + 1_000_000_000
    new_mtime = new_mtime_ns / 1e9
    os.utime(target, (new_mtime, new_mtime))

    second = build_or_update_index(sample_folder)

    assert second.new_count == 1
    assert second.reused_count == 2
    assert second.removed_count == 0


def test_size_change_with_unchanged_mtime_is_detected(sample_folder: Path) -> None:
    """Identische mtime + neue Größe → reuse-Regel greift NICHT.

    ``os.utime(..., ns=...)`` setzt die mtime auf den exakten ns-Wert
    des Original-Eintrags zurück; der Cache-Vergleich darf trotzdem
    nicht reusen, weil ``size_bytes`` abweicht.
    """
    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    target = sample_folder / "wood_a.png"
    original_mtime_ns = first.index.entries["wood_a.png"].mtime_ns
    original_size = first.index.entries["wood_a.png"].size_bytes

    # Datei mit echter Bild-Payload anderer Größe überschreiben.
    from backend.utils.image_io import save_image

    larger = (np.random.default_rng(0).integers(0, 256, size=(128, 128, 3))).astype(np.uint8)
    save_image(larger, target)

    # mtime auf den Originalwert (ns-genau) zurücksetzen.
    os.utime(target, ns=(original_mtime_ns, original_mtime_ns))

    new_size = target.stat().st_size
    assert new_size != original_size, "Vorbedingung: Datei muss tatsächlich andere Größe haben"

    second = build_or_update_index(sample_folder)

    assert second.new_count == 1
    assert second.reused_count == 2


def test_unlink_marks_entry_as_removed(sample_folder: Path) -> None:
    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    (sample_folder / "wood_a.png").unlink()

    second = build_or_update_index(sample_folder)

    assert second.new_count == 0
    assert second.reused_count == 2
    assert second.removed_count == 1
    assert "wood_a.png" not in second.index.entries


# --- Korrupte Bilder -----------------------------------------------------


def test_zero_byte_image_is_skipped_not_fatal(sample_folder: Path) -> None:
    (sample_folder / "broken.png").write_bytes(b"")

    result = build_or_update_index(sample_folder)

    assert result.new_count == 3
    assert result.skipped_count == 1
    assert result.removed_count == 0
    # Datei landet NICHT im Index.
    assert "broken.png" not in result.index.entries


def test_skipped_files_are_listed_in_errors(sample_folder: Path) -> None:
    (sample_folder / "broken.png").write_bytes(b"")

    result = build_or_update_index(sample_folder)

    assert len(result.errors) == 1
    relative_path, reason = result.errors[0]
    assert relative_path == "broken.png"
    assert reason  # nicht-leere Begründung


def test_skipped_files_emit_logger_warning(
    sample_folder: Path, caplog: pytest.LogCaptureFixture
) -> None:
    (sample_folder / "broken.png").write_bytes(b"")

    with caplog.at_level("WARNING", logger="backend.core.index_store"):
        build_or_update_index(sample_folder)

    assert any("broken.png" in record.message for record in caplog.records)


def test_fingerprint_error_is_caught_per_file(
    sample_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Auch :class:`FingerprintError` darf den Lauf nicht abbrechen."""
    real = index_store.compute_fingerprint

    def selective_boom(image: np.ndarray) -> Fingerprint:
        # Erste Datei (alphabetisch: sub/marble_a.png) krachen lassen,
        # Rest normal — wir prüfen, dass der Lauf weiterläuft.
        if not selective_boom.fired:  # type: ignore[attr-defined]
            selective_boom.fired = True  # type: ignore[attr-defined]
            raise FingerprintError("synthetisch: GLCM-Berechnung fehlgeschlagen")
        return real(image)

    selective_boom.fired = False  # type: ignore[attr-defined]
    monkeypatch.setattr(index_store, "compute_fingerprint", selective_boom)

    result = build_or_update_index(sample_folder)

    assert result.skipped_count == 1
    assert result.new_count == 2
    assert any("synthetisch" in reason for _, reason in result.errors)


def test_skipped_file_does_not_block_recompute_next_run(sample_folder: Path) -> None:
    """Beim nächsten Lauf wird das defekte Bild erneut versucht."""
    (sample_folder / "broken.png").write_bytes(b"")

    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    second = build_or_update_index(sample_folder)

    # broken.png wurde nicht in den Index geschrieben → erneuter Versuch + Skip.
    assert second.skipped_count == 1
    assert second.new_count == 0
    assert second.reused_count == 3


# --- rebuild ------------------------------------------------------------------


def test_rebuild_recomputes_all_entries(
    sample_folder: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    first = build_or_update_index(sample_folder)
    write_index(sample_folder, first.index)

    spy = mock.MagicMock(wraps=index_store.compute_fingerprint)
    monkeypatch.setattr(index_store, "compute_fingerprint", spy)

    second = build_or_update_index(sample_folder, rebuild=True)

    assert spy.call_count == 3
    assert second.new_count == 3
    assert second.reused_count == 0


def test_corrupt_old_index_propagates_without_rebuild(sample_folder: Path) -> None:
    """`schema_version=99` im Alt-Index muss bei `rebuild=False` knallen."""
    bad = {
        "schema_version": 99,
        "generated_at": "2026-05-10T14:23:00Z",
        "root": ".",
        "entries": {},
    }
    (sample_folder / INDEX_FILENAME).write_text(json.dumps(bad), encoding="utf-8")

    with pytest.raises(IndexStoreError, match="schema_version"):
        build_or_update_index(sample_folder)


def test_corrupt_old_index_is_swallowed_with_rebuild(sample_folder: Path) -> None:
    """`rebuild=True` ignoriert den Alt-Index und baut frisch auf."""
    bad = {"schema_version": 99}
    (sample_folder / INDEX_FILENAME).write_text(json.dumps(bad), encoding="utf-8")

    result = build_or_update_index(sample_folder, rebuild=True)

    assert result.new_count == 3
    assert result.reused_count == 0


# --- on_progress + Index-Datei selbst nicht indiziert -------------------------


def test_existing_empty_index_file_is_not_listed_as_image(tmp_path: Path) -> None:
    """`_textureindex.json` darf niemals selbst als Eintrag im Walk auftauchen."""
    empty = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={},
    )
    write_index(tmp_path, empty)

    assert list(iter_image_files(tmp_path)) == []


def test_on_progress_callback_is_invoked_per_file(sample_folder: Path) -> None:
    calls: list[tuple[int, int]] = []
    build_or_update_index(
        sample_folder, on_progress=lambda done, total: calls.append((done, total))
    )

    assert len(calls) == 3
    assert calls == [(1, 3), (2, 3), (3, 3)]


def test_old_entry_with_invalid_path_is_not_inherited(sample_folder: Path) -> None:
    """Existing entries mit verschwundenem Pfad zählen als removed."""
    fake_entry = IndexEntry(
        relative_path="weg/datei.png",
        mtime_ns=0,
        size_bytes=0,
        fingerprint=Fingerprint(phash=0),
    )
    pre = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={fake_entry.relative_path: fake_entry},
    )
    write_index(sample_folder, pre)

    result = build_or_update_index(sample_folder)

    assert result.new_count == 3
    assert result.removed_count == 1
    assert "weg/datei.png" not in result.index.entries
