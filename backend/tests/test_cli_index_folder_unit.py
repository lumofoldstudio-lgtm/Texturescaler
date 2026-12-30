"""Unit-Tests für :mod:`backend.cli.index_folder`.

Geprüft werden die isoliert testbaren Layer der CLI:

* :func:`build_parser` akzeptiert einen Happy-Path-Argv-Vektor und lehnt
  fehlendes ``--folder`` ab; ``--rebuild`` und ``--quiet`` haben den
  korrekten Default ``False``.
* :func:`validate_args` liefert den :class:`Path` für existierende
  Verzeichnisse und wirft :class:`ValidationError` für fehlende Pfade
  und Dateien (statt Verzeichnisse).
* :func:`main` mit gepatchtem :func:`build_or_update_index` / :func:`write_index` deckt das
  Exit-Code-Mapping (0/1/2) und die Summary-Zeilen ab. Der E2E-Test fährt die Pipeline echt durch —
  hier reicht der Mock, um die Verdrahtung zu prüfen.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from backend.cli.index_folder import (
    ValidationError,
    build_parser,
    main,
    validate_args,
)
from backend.core.index_store import (
    INDEX_FILENAME,
    INDEX_SCHEMA_VERSION,
    IndexResult,
    IndexStoreError,
    TextureIndex,
)

# --- build_parser -------------------------------------------------------------


def test_build_parser_accepts_required_folder(tmp_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(["--folder", str(tmp_path)])
    assert ns.folder == tmp_path
    assert ns.rebuild is False
    assert ns.quiet is False


def test_build_parser_rejects_missing_folder() -> None:
    """argparse hebt ``SystemExit`` bei fehlendem ``--folder``."""
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args([])


def test_build_parser_parses_rebuild_and_quiet(tmp_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(["--folder", str(tmp_path), "--rebuild", "--quiet"])
    assert ns.rebuild is True
    assert ns.quiet is True


# --- validate_args ------------------------------------------------------------


def test_validate_args_accepts_existing_directory(tmp_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(["--folder", str(tmp_path)])
    assert validate_args(ns) == tmp_path


def test_validate_args_rejects_nonexistent_folder(tmp_path: Path) -> None:
    parser = build_parser()
    missing = tmp_path / "weg"
    ns = parser.parse_args(["--folder", str(missing)])
    with pytest.raises(ValidationError, match="existiert nicht"):
        validate_args(ns)


def test_validate_args_rejects_file_instead_of_directory(tmp_path: Path) -> None:
    parser = build_parser()
    file_path = tmp_path / "datei.png"
    file_path.write_bytes(b"x")
    ns = parser.parse_args(["--folder", str(file_path)])
    with pytest.raises(ValidationError, match="kein Verzeichnis"):
        validate_args(ns)


# --- main(): Verdrahtung mit gemockter Pipeline -------------------------------


def _empty_index() -> TextureIndex:
    """Konstruiere einen leeren Index für die Mock-Pfade.

    Wir wollen nur die Exit-Code- und Output-Verdrahtung prüfen — der
    Index selbst ist hier irrelevant, solange er ein valider
    :class:`TextureIndex` ist (``write_index`` validiert die
    ``schema_version``).
    """
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={},
    )


def _result(
    *,
    new: int = 0,
    reused: int = 0,
    skipped: int = 0,
    removed: int = 0,
    errors: tuple[tuple[str, str], ...] = (),
) -> IndexResult:
    return IndexResult(
        index=_empty_index(),
        new_count=new,
        reused_count=reused,
        skipped_count=skipped,
        removed_count=removed,
        errors=errors,
    )


def test_main_happy_path_returns_zero(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    result = _result(new=3, reused=0)
    with (
        patch("backend.cli.index_folder.build_or_update_index", return_value=result),
        patch(
            "backend.cli.index_folder.write_index",
            return_value=tmp_path / INDEX_FILENAME,
        ),
    ):
        rc = main(["--folder", str(tmp_path), "--quiet"])

    assert rc == 0
    captured = capsys.readouterr()
    assert "Indexed: 3 (new: 3, reused: 0, skipped: 0, removed: 0)" in captured.out
    assert f"Index: {tmp_path / INDEX_FILENAME}" in captured.out


def test_main_summary_format_for_mixed_counts(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Total = ``new + reused`` (skipped/removed zählen nicht zum Bestand)."""
    result = _result(new=2, reused=5, skipped=1, removed=3)
    with (
        patch("backend.cli.index_folder.build_or_update_index", return_value=result),
        patch(
            "backend.cli.index_folder.write_index",
            return_value=tmp_path / INDEX_FILENAME,
        ),
    ):
        rc = main(["--folder", str(tmp_path), "--quiet"])

    assert rc == 0
    out = capsys.readouterr().out
    assert "Indexed: 7 (new: 2, reused: 5, skipped: 1, removed: 3)" in out


def test_main_validation_failure_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    rc = main(["--folder", str(tmp_path / "weg")])
    assert rc == 1
    captured = capsys.readouterr()
    assert "Fehler:" in captured.err
    assert "existiert nicht" in captured.err
    assert "Traceback" not in captured.err


def test_main_argparse_missing_required_returns_one() -> None:
    """argparse-SystemExit (fehlendes ``--folder``) → Exit 1, nicht 2."""
    rc = main([])
    assert rc == 1


def test_main_corrupt_alt_index_returns_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Alt-Index korrupt ohne ``--rebuild`` → Exit 2 + Hinweis auf ``--rebuild``."""
    with patch(
        "backend.cli.index_folder.build_or_update_index",
        side_effect=IndexStoreError("schema_version 99"),
    ):
        rc = main(["--folder", str(tmp_path), "--quiet"])

    assert rc == 2
    captured = capsys.readouterr()
    assert "Fehler:" in captured.err
    assert "--rebuild" in captured.err
    assert "Traceback" not in captured.err


def test_main_write_failure_returns_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    """``IndexStoreError`` aus ``write_index`` (Permission/Disk-voll) → Exit 2."""
    result = _result(new=3)
    with (
        patch("backend.cli.index_folder.build_or_update_index", return_value=result),
        patch(
            "backend.cli.index_folder.write_index",
            side_effect=IndexStoreError("Permission denied: /pfad"),
        ),
    ):
        rc = main(["--folder", str(tmp_path), "--quiet"])

    assert rc == 2
    captured = capsys.readouterr()
    assert "Permission denied" in captured.err
    assert "Traceback" not in captured.err


def test_main_passes_rebuild_flag_to_walker(tmp_path: Path) -> None:
    """``--rebuild`` muss an :func:`build_or_update_index` durchgereicht werden."""
    result = _result(new=3)
    with (
        patch(
            "backend.cli.index_folder.build_or_update_index",
            return_value=result,
        ) as walker,
        patch(
            "backend.cli.index_folder.write_index",
            return_value=tmp_path / INDEX_FILENAME,
        ),
    ):
        rc = main(["--folder", str(tmp_path), "--rebuild", "--quiet"])

    assert rc == 0
    _, kwargs = walker.call_args
    assert kwargs["rebuild"] is True


def test_main_logs_warnings_for_errors(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    """``IndexResult.errors`` werden defensiv noch einmal als Warning geloggt."""
    result = _result(
        new=2,
        errors=(("broken.png", "decode failed"),),
        skipped=1,
    )
    with (
        patch("backend.cli.index_folder.build_or_update_index", return_value=result),
        patch(
            "backend.cli.index_folder.write_index",
            return_value=tmp_path / INDEX_FILENAME,
        ),
        caplog.at_level("WARNING"),
    ):
        rc = main(["--folder", str(tmp_path), "--quiet"])

    assert rc == 0
    assert any(
        "broken.png" in record.message and "decode failed" in record.message
        for record in caplog.records
    )
