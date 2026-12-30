"""Unit-Tests für :mod:`backend.cli.find_similar`.

Geprüft werden die isoliert testbaren Layer der CLI:

* :func:`build_parser` akzeptiert einen Happy-Path-Argv-Vektor und lehnt
  fehlendes ``--query``/``--folder`` ab; ``--top`` hat den Default 10,
  ``--quiet`` Default ``False``.
* :func:`validate_args` liefert das ``(query, folder, top)``-Tupel für
  Happy-Path-Eingaben und wirft :class:`ValidationError` für jede
  Verletzung (fehlende Query, Datei statt Ordner, ``--top < 1``).
* :func:`main` mit gepatchten ``read_index``/``compute_fingerprint``/
  ``top_n``-Aufrufen deckt das Exit-Code-Mapping (0/1/2) und das
  Output-Format ab. Der E2E-Test fährt die Pipeline echt durch — hier
  reicht der Mock, um die Verdrahtung zu prüfen.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import pytest

from backend.cli.find_similar import (
    ValidationError,
    build_parser,
    main,
    validate_args,
)
from backend.core.index_store import (
    INDEX_SCHEMA_VERSION,
    IndexStoreError,
    TextureIndex,
)
from backend.core.similarity import SearchHit

# --- build_parser -------------------------------------------------------------


def test_build_parser_accepts_required_flags(tmp_path: Path) -> None:
    parser = build_parser()
    query = tmp_path / "q.png"
    query.write_bytes(b"x")
    ns = parser.parse_args(["--query", str(query), "--folder", str(tmp_path)])
    assert ns.query == query
    assert ns.folder == tmp_path
    assert ns.top == 10
    assert ns.quiet is False


def test_build_parser_rejects_missing_query(tmp_path: Path) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--folder", str(tmp_path)])


def test_build_parser_rejects_missing_folder(tmp_path: Path) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(["--query", str(tmp_path / "q.png")])


def test_build_parser_parses_top_and_quiet(tmp_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(
        [
            "--query",
            str(tmp_path / "q.png"),
            "--folder",
            str(tmp_path),
            "--top",
            "5",
            "--quiet",
        ]
    )
    assert ns.top == 5
    assert ns.quiet is True


# --- validate_args ------------------------------------------------------------


def _ns_for(query: Path, folder: Path, top: int = 10) -> object:
    parser = build_parser()
    return parser.parse_args(["--query", str(query), "--folder", str(folder), "--top", str(top)])


def test_validate_args_happy_path(tmp_path: Path) -> None:
    query = tmp_path / "q.png"
    query.write_bytes(b"x")
    folder = tmp_path / "folder"
    folder.mkdir()
    ns = _ns_for(query, folder, top=5)
    assert validate_args(ns) == (query, folder, 5)


def test_validate_args_rejects_nonexistent_query(tmp_path: Path) -> None:
    folder = tmp_path / "folder"
    folder.mkdir()
    ns = _ns_for(tmp_path / "weg.png", folder)
    with pytest.raises(ValidationError, match="existiert nicht"):
        validate_args(ns)


def test_validate_args_rejects_query_directory(tmp_path: Path) -> None:
    """Verzeichnis als Query → Validation greift vor load_image."""
    query_dir = tmp_path / "ein_ordner"
    query_dir.mkdir()
    folder = tmp_path / "folder"
    folder.mkdir()
    ns = _ns_for(query_dir, folder)
    with pytest.raises(ValidationError, match="keine Datei"):
        validate_args(ns)


def test_validate_args_rejects_nonexistent_folder(tmp_path: Path) -> None:
    query = tmp_path / "q.png"
    query.write_bytes(b"x")
    ns = _ns_for(query, tmp_path / "weg")
    with pytest.raises(ValidationError, match="existiert nicht"):
        validate_args(ns)


def test_validate_args_rejects_file_as_folder(tmp_path: Path) -> None:
    query = tmp_path / "q.png"
    query.write_bytes(b"x")
    fake_folder = tmp_path / "datei.txt"
    fake_folder.write_text("nope", encoding="utf-8")
    ns = _ns_for(query, fake_folder)
    with pytest.raises(ValidationError, match="kein Verzeichnis"):
        validate_args(ns)


@pytest.mark.parametrize("top", [0, -1, -42])
def test_validate_args_rejects_non_positive_top(tmp_path: Path, top: int) -> None:
    query = tmp_path / "q.png"
    query.write_bytes(b"x")
    folder = tmp_path / "folder"
    folder.mkdir()
    ns = _ns_for(query, folder, top=top)
    with pytest.raises(ValidationError, match=">= 1"):
        validate_args(ns)


# --- main(): Verdrahtung mit gemockter Pipeline -------------------------------


def _empty_index() -> TextureIndex:
    return TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-10T14:23:00Z",
        root=".",
        entries={},
    )


def _setup_query_and_folder(tmp_path: Path) -> tuple[Path, Path]:
    query = tmp_path / "q.png"
    query.write_bytes(b"x")  # Inhalt egal — load_image wird gepatcht.
    folder = tmp_path / "folder"
    folder.mkdir()
    return query, folder


def test_main_happy_path_prints_hits(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    query, folder = _setup_query_and_folder(tmp_path)
    hits = [
        SearchHit(relative_path="marble_a.png", score=100.00, distance=0.00),
        SearchHit(relative_path="sub/marble_b.png", score=72.50, distance=0.275),
        SearchHit(relative_path="wood_a.png", score=45.30, distance=0.547),
    ]
    with (
        patch("backend.cli.find_similar.read_index", return_value=_empty_index()),
        patch("backend.cli.find_similar.load_image", return_value=object()),
        patch("backend.cli.find_similar.compute_fingerprint", return_value=object()),
        patch("backend.cli.find_similar.top_n", return_value=hits) as top_mock,
    ):
        rc = main(["--query", str(query), "--folder", str(folder), "--top", "3", "--quiet"])

    assert rc == 0
    out = capsys.readouterr().out.splitlines()
    assert out == [
        "1: marble_a.png  100.00%",
        "2: sub/marble_b.png   72.50%",
        "3: wood_a.png   45.30%",
    ]
    # top_n bekam das gepatchte Index-Objekt + gepatchten Fingerprint + n=3.
    args, kwargs = top_mock.call_args
    assert args[2] == 3 or kwargs.get("n") == 3


def test_main_rank_width_scales_with_double_digit_top(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    query, folder = _setup_query_and_folder(tmp_path)
    hits = [
        SearchHit(relative_path=f"t{i:02d}.png", score=10.0 - i, distance=0.0) for i in range(10)
    ]
    with (
        patch("backend.cli.find_similar.read_index", return_value=_empty_index()),
        patch("backend.cli.find_similar.load_image", return_value=object()),
        patch("backend.cli.find_similar.compute_fingerprint", return_value=object()),
        patch("backend.cli.find_similar.top_n", return_value=hits),
    ):
        rc = main(["--query", str(query), "--folder", str(folder), "--top", "10", "--quiet"])

    assert rc == 0
    out = capsys.readouterr().out.splitlines()
    # Width = 2 (für „10"), Rang 1 ist " 1: ..." mit führendem Space.
    assert out[0].startswith(" 1: t00.png")
    assert out[9].startswith("10: t09.png")


def test_main_validation_failure_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Nicht-existente Query → Exit 1, Klartext-stderr."""
    rc = main(["--query", str(tmp_path / "weg.png"), "--folder", str(tmp_path)])
    assert rc == 1
    captured = capsys.readouterr()
    assert "Fehler:" in captured.err
    assert "existiert nicht" in captured.err
    assert "Traceback" not in captured.err


def test_main_argparse_missing_required_returns_one() -> None:
    """argparse-SystemExit (fehlende Required-Flags) → Exit 1."""
    rc = main([])
    assert rc == 1


def test_main_top_zero_returns_one(tmp_path: Path) -> None:
    query, folder = _setup_query_and_folder(tmp_path)
    rc = main(["--query", str(query), "--folder", str(folder), "--top", "0"])
    assert rc == 1


def test_main_no_index_returns_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    query, folder = _setup_query_and_folder(tmp_path)
    with patch("backend.cli.find_similar.read_index", return_value=None):
        rc = main(["--query", str(query), "--folder", str(folder), "--quiet"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "kein _textureindex.json" in err
    assert "index_folder" in err


def test_main_corrupt_index_returns_two(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    query, folder = _setup_query_and_folder(tmp_path)
    with patch(
        "backend.cli.find_similar.read_index",
        side_effect=IndexStoreError("schema_version 99"),
    ):
        rc = main(["--query", str(query), "--folder", str(folder), "--quiet"])
    assert rc == 2
    err = capsys.readouterr().err
    assert "Fehler:" in err
    assert "--rebuild" in err
    assert "Traceback" not in err


def test_main_invalid_query_image_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Kaputtes Query-Bild → Exit 1 mit Klartext (User-Eingabe)."""
    from backend.utils.image_io import InvalidImageError

    query, folder = _setup_query_and_folder(tmp_path)
    with (
        patch("backend.cli.find_similar.read_index", return_value=_empty_index()),
        patch(
            "backend.cli.find_similar.load_image",
            side_effect=InvalidImageError(query, "decode failed"),
        ),
    ):
        rc = main(["--query", str(query), "--folder", str(folder), "--quiet"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "decode failed" in err
    assert "Traceback" not in err


def test_main_fingerprint_error_returns_one(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``FingerprintError`` (z. B. Grayscale-Eingabe) → Exit 1."""
    from backend.core.fingerprints import FingerprintError

    query, folder = _setup_query_and_folder(tmp_path)
    with (
        patch("backend.cli.find_similar.read_index", return_value=_empty_index()),
        patch("backend.cli.find_similar.load_image", return_value=object()),
        patch(
            "backend.cli.find_similar.compute_fingerprint",
            side_effect=FingerprintError("erwarte (H, W, 3)"),
        ),
    ):
        rc = main(["--query", str(query), "--folder", str(folder), "--quiet"])
    assert rc == 1
    err = capsys.readouterr().err
    assert "erwarte (H, W, 3)" in err
    assert "Traceback" not in err


def test_main_empty_hits_returns_zero_with_no_output(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Leerer Index → ``top_n`` liefert ``[]`` → Exit 0, leerer stdout."""
    query, folder = _setup_query_and_folder(tmp_path)
    with (
        patch("backend.cli.find_similar.read_index", return_value=_empty_index()),
        patch("backend.cli.find_similar.load_image", return_value=object()),
        patch("backend.cli.find_similar.compute_fingerprint", return_value=object()),
        patch("backend.cli.find_similar.top_n", return_value=[]),
    ):
        rc = main(["--query", str(query), "--folder", str(folder), "--quiet"])

    assert rc == 0
    assert capsys.readouterr().out == ""
