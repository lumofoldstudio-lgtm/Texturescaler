"""Tests für :func:`backend.core.batch.collect_entries` und :func:`build_job`.

Recycelt die Fingerprint-Sample-Generatoren als Mini-Quelltexturen (256², deterministisch). Geprüft
wird:

* ``use_filename_pattern=False`` → alle Entries tragen den globalen
  ``source_cm``.
* ``use_filename_pattern=True`` → Pattern-fähige Stems überschreiben den
  globalen Wert; nicht-pattern-fähige Stems triggern den Fallback +
  Logger-Warning.
* Output-Pfade landen ausnahmslos im ``output_folder`` (auch bei
  verschachtelten Sub-Folders).
* :func:`build_job` reicht alles korrekt durch.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pytest

from backend.core.batch import (
    LOG_FILENAME,
    RESUME_FILENAME,
    BatchEntry,
    build_job,
    collect_entries,
)
from backend.tests._fingerprint_sample_generators import (
    make_marble_a,
    make_marble_b,
    make_wood_a,
    make_wood_b,
)


@pytest.fixture
def src_folder(tmp_path: Path) -> Path:
    """Vier prozedurale Samples in ``tmp_path/src/``."""
    src = tmp_path / "src"
    src.mkdir()
    make_marble_a(src)
    make_marble_b(src)
    make_wood_a(src)
    make_wood_b(src)
    return src


@pytest.fixture
def out_folder(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    out.mkdir()
    return out


def test_collect_returns_one_entry_per_image(src_folder: Path, out_folder: Path) -> None:
    entries = collect_entries(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )
    assert len(entries) == 4
    rels = {entry.relative_path for entry in entries}
    assert rels == {"marble_a.png", "marble_b.png", "wood_a.png", "wood_b.png"}


def test_collect_uses_global_source_cm_without_pattern(src_folder: Path, out_folder: Path) -> None:
    entries = collect_entries(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )
    for entry in entries:
        assert entry.source_cm == (60, 60)


def test_collect_pattern_overrides_for_match_falls_back_otherwise(
    tmp_path: Path,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """``cube_30x40.png`` wird per Pattern überschrieben, ``marmor.png`` fällt zurück."""
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    # Datei mit Pattern-fähigem Stem: rename ein Sample.
    sample_a = make_marble_a(src)
    pattern_path = sample_a.rename(src / "cube_30x40.png")
    # Datei ohne Pattern: rename ein zweites Sample.
    sample_b = make_marble_b(src)
    fallback_path = sample_b.rename(src / "marmor.png")

    with caplog.at_level(logging.WARNING, logger="backend.core.batch"):
        entries = collect_entries(
            src,
            out,
            source_cm=(60, 60),
            target_cm=(80, 360),
            dpi=300,
            seed=0,
            output_format="png",
            use_filename_pattern=True,
            tolerance=0.1,
            num_candidates=50,
            patch_cm=6.0,
        )

    by_rel = {e.relative_path: e for e in entries}
    assert by_rel["cube_30x40.png"].source_cm == (30.0, 40.0)
    assert by_rel["marmor.png"].source_cm == (60, 60)
    # Logger-Warning für den Fallback-Pfad.
    assert any("pattern-parse fallback" in rec.getMessage() for rec in caplog.records)
    # input_path zeigt auf die echten Dateien.
    assert by_rel["cube_30x40.png"].input_path == pattern_path
    assert by_rel["marmor.png"].input_path == fallback_path


def test_collect_output_paths_are_under_output_folder(src_folder: Path, out_folder: Path) -> None:
    entries = collect_entries(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )
    for entry in entries:
        assert entry.output_path.parent == out_folder
        assert entry.output_path.name.endswith(".png")
        assert "_80x360cm" in entry.output_path.name


def test_collect_recurses_into_subfolders(tmp_path: Path) -> None:
    src = tmp_path / "src"
    src.mkdir()
    sub = src / "sub"
    sub.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    make_marble_a(src)
    make_wood_a(sub)

    entries = collect_entries(
        src,
        out,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )
    rels = {entry.relative_path for entry in entries}
    assert rels == {"marble_a.png", "sub/wood_a.png"}


def test_collect_rejects_unknown_format(src_folder: Path, out_folder: Path) -> None:
    with pytest.raises(ValueError, match="Output-Format"):
        collect_entries(
            src_folder,
            out_folder,
            source_cm=(60, 60),
            target_cm=(80, 360),
            dpi=300,
            seed=0,
            output_format="gif",
            use_filename_pattern=False,
            tolerance=0.1,
            num_candidates=50,
            patch_cm=6.0,
        )


def test_collect_returns_sorted_tuple(src_folder: Path, out_folder: Path) -> None:
    """Reihenfolge ist deterministisch (``iter_image_files``-Sortierung)."""
    entries = collect_entries(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )
    rels = [entry.relative_path for entry in entries]
    assert rels == sorted(rels)
    assert isinstance(entries, tuple)
    assert all(isinstance(e, BatchEntry) for e in entries)


def test_build_job_wires_paths_and_overwrite(src_folder: Path, out_folder: Path) -> None:
    job = build_job(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=42,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
        overwrite=True,
    )
    assert job.output_folder == out_folder
    assert job.resume_path == out_folder / RESUME_FILENAME
    assert job.log_path == out_folder / LOG_FILENAME
    assert job.overwrite is True
    assert len(job.entries) == 4
    assert all(entry.seed == 42 for entry in job.entries)


# --- `patch_cm`-Durchreichung (Hebel 1.5) -------------------------------


def test_collect_threads_patch_cm_to_every_entry(src_folder: Path, out_folder: Path) -> None:
    """``collect_entries(patch_cm=4.5)`` setzt das Feld auf jedem BatchEntry.

    Globaler Lauf-Wert — Per-File-Override über ``--filename-pattern`` ist out of scope.
    """
    entries = collect_entries(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=4.5,
    )
    assert entries  # Sanity: Fixtures liefern Entries.
    for entry in entries:
        assert entry.patch_cm == 4.5


def test_build_job_threads_patch_cm_through(src_folder: Path, out_folder: Path) -> None:
    """``build_job(patch_cm=X)`` reicht den Wert an alle Entries durch."""
    job = build_job(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=(80, 360),
        dpi=300,
        seed=0,
        output_format="png",
        use_filename_pattern=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=9.0,
        overwrite=False,
    )
    for entry in job.entries:
        assert entry.patch_cm == 9.0
