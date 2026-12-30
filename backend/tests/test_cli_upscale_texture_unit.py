"""Unit-Tests für :mod:`backend.cli.upscale_texture`.

Geprüft werden ausschließlich die isoliert testbaren Layer:

* :func:`build_parser` akzeptiert einen Happy-Path-Argv-Vektor und lehnt
  fehlende Required-Flags und unbekannte ``--mode``/``--format``-Werte ab.
* :func:`validate_args` produziert :class:`ValidatedArgs` für die Default-
  Pfade und hebt :class:`ValidationError` für jeden semantischen Bruch
  (factor ≤ 0/NaN/Inf, fehlende Datei, fehlendes Output-Dir, unbekanntes
  Suffix, Suffix/Format-Konflikt).
* :func:`_infer_format_from_path` deckt die fünf kanonischen Suffixe ab.
* :func:`main` wird mit gepatchten ``load_image``/``upscale``/``save_image``
  aufgerufen, damit die Exit-Code-Verdrahtung ohne tatsächliche Pipeline-
  Last getestet wird.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any, get_args
from unittest.mock import patch

import numpy as np
import pytest

from backend.cli.defaults import DEFAULTS
from backend.cli.upscale_texture import (
    _ALLOWED_MODES,
    ValidatedArgs,
    ValidationError,
    _infer_format_from_path,
    build_parser,
    main,
    validate_args,
)
from backend.core.upscaling import Mode, UpscaleError
from backend.utils.image_io import InvalidImageError


@pytest.fixture
def existing_input(tmp_path: Path) -> Path:
    """Erzeuge eine leere Datei, die als ``--input`` für Validierung passiert.

    ``validate_args`` prüft nur ``Path.is_file()``, nicht den Datei-Inhalt —
    eine ``touch()``-Datei reicht. File-IO ist Pipeline-Stufe.
    """
    p = tmp_path / "sample.png"
    p.touch()
    return p


@pytest.fixture
def output_path(tmp_path: Path) -> Path:
    """Output-Pfad mit existierendem Eltern-Verzeichnis."""
    return tmp_path / "result.png"


def _argv(input_path: Path, output_path: Path, *extras: str) -> list[str]:
    """Baue ein Happy-Path-Argv mit den drei Required-Flags + optionalen Extras."""
    return [
        "--input",
        str(input_path),
        "--output",
        str(output_path),
        "--factor",
        "2",
        *extras,
    ]


# --- Mode-Choice ist aus dem Core-Typ abgeleitet -----------------------------


def test_allowed_modes_match_core_type() -> None:
    """Single-Source-of-Truth: ``--mode``-Choices kommen aus ``get_args(Mode)``.

    Wenn jemand den ``Mode``-Literal im Core erweitert, muss der Test sofort
    auf den neuen Wert hinweisen, ohne dass die CLI ein zweites Set pflegt.
    """
    assert get_args(Mode) == _ALLOWED_MODES
    assert set(_ALLOWED_MODES) == {"lanczos", "bicubic"}


# --- build_parser -------------------------------------------------------------


def test_build_parser_accepts_happy_path(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    assert ns.input == existing_input
    assert ns.output == output_path
    assert ns.factor == 2.0
    # Defaults müssen aus DEFAULTS kommen, nicht inline:
    assert ns.mode == DEFAULTS.upscale_mode
    assert ns.format is None  # bei fehlendem --format wird in validate_args inferiert


@pytest.mark.parametrize("missing_flag", ["--input", "--output", "--factor"])
def test_build_parser_rejects_missing_required(
    existing_input: Path, output_path: Path, missing_flag: str
) -> None:
    """argparse hebt ``SystemExit`` bei fehlendem Required-Flag."""
    parser = build_parser()
    argv = _argv(existing_input, output_path)
    idx = argv.index(missing_flag)
    argv = argv[:idx] + argv[idx + 2 :]  # alle drei Flags haben einen Wert
    with pytest.raises(SystemExit):
        parser.parse_args(argv)


def test_build_parser_format_choice_rejects_unknown(
    existing_input: Path, output_path: Path
) -> None:
    """``--format`` ist eine Choice — fremde Werte werden von argparse abgelehnt."""
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(_argv(existing_input, output_path, "--format", "exr"))


def test_build_parser_mode_choice_rejects_unknown(existing_input: Path, output_path: Path) -> None:
    """``--mode`` ist eine Choice aus ``get_args(Mode)`` — fremde Werte raus."""
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(_argv(existing_input, output_path, "--mode", "nearest"))


# --- validate_args: Happy-Path ------------------------------------------------


def test_validate_args_happy_path_uses_defaults(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    validated = validate_args(ns)
    assert isinstance(validated, ValidatedArgs)
    assert validated.input_path == existing_input
    assert validated.output_path == output_path
    assert validated.factor == 2.0
    assert validated.mode == DEFAULTS.upscale_mode
    assert validated.output_format == "png"  # aus .png-Suffix inferiert


def test_validate_args_explicit_format_must_match_suffix(
    existing_input: Path, tmp_path: Path
) -> None:
    """Passendes ``--format`` ist ein Sanity-Check, kein Override."""
    out = tmp_path / "result.png"
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, out, "--format", "png"))
    validated = validate_args(ns)
    assert validated.output_format == "png"


def test_validate_args_picks_up_explicit_mode(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--mode", "bicubic"))
    validated = validate_args(ns)
    assert validated.mode == "bicubic"


def test_validate_args_rejects_format_suffix_mismatch(existing_input: Path, tmp_path: Path) -> None:
    """``--format jpg --output result.png`` ist ein Konflikt → ValidationError."""
    out = tmp_path / "result.png"
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, out, "--format", "jpg"))
    with pytest.raises(ValidationError, match="passt nicht zum Output-Suffix"):
        validate_args(ns)


# --- validate_args: Validierungs-Brüche --------------------------------------


@pytest.mark.parametrize(
    "bad_factor",
    ["0", "-1", "-0.5", "nan", "inf", "-inf"],
)
def test_validate_args_rejects_bad_factor(
    existing_input: Path, output_path: Path, bad_factor: str
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    ns.factor = float(bad_factor)
    with pytest.raises(ValidationError, match="--factor"):
        validate_args(ns)


def test_validate_args_factor_nan_explicitly() -> None:
    """Eigener Test, falls ``float('nan') != float('nan')`` Verwirrung stiftet."""
    ns = build_parser().parse_args(["--input", "x", "--output", "y.png", "--factor", "1"])
    ns.factor = math.nan
    with pytest.raises(ValidationError, match="--factor"):
        validate_args(ns)


def test_validate_args_rejects_nonexistent_input(tmp_path: Path, output_path: Path) -> None:
    parser = build_parser()
    missing = tmp_path / "does_not_exist.png"
    ns = parser.parse_args(_argv(missing, output_path))
    with pytest.raises(ValidationError, match="--input"):
        validate_args(ns)


def test_validate_args_rejects_missing_output_dir(existing_input: Path, tmp_path: Path) -> None:
    parser = build_parser()
    out = tmp_path / "no_such_dir" / "result.png"
    ns = parser.parse_args(_argv(existing_input, out))
    with pytest.raises(ValidationError, match="Output-Verzeichnis"):
        validate_args(ns)


def test_validate_args_rejects_unknown_suffix(existing_input: Path, tmp_path: Path) -> None:
    parser = build_parser()
    out = tmp_path / "result.exr"
    ns = parser.parse_args(_argv(existing_input, out))
    with pytest.raises(ValidationError, match="Suffix"):
        validate_args(ns)


# --- _infer_format_from_path -------------------------------------------------


@pytest.mark.parametrize(
    ("suffix", "expected"),
    [
        (".png", "png"),
        (".jpg", "jpg"),
        (".tiff", "tiff"),
        (".bmp", "bmp"),
        (".webp", "webp"),
        (".PNG", "png"),  # case-insensitiv
    ],
)
def test_infer_format_canonical_suffixes(suffix: str, expected: str) -> None:
    assert _infer_format_from_path(Path(f"out{suffix}")) == expected


@pytest.mark.parametrize("suffix", [".jpeg", ".tif", ".exr", ".gif", ""])
def test_infer_format_rejects_non_canonical(suffix: str) -> None:
    with pytest.raises(ValidationError, match="Suffix"):
        _infer_format_from_path(Path(f"out{suffix}"))


# --- main(): Pipeline-Verdrahtung mit Mocks ----------------------------------


def _fake_source(h: int = 64, w: int = 64) -> np.ndarray:
    """Mini-Sample für die Mock-Pipeline (Inhalt egal — ``upscale`` ist gepatcht)."""
    return np.zeros((h, w, 3), dtype=np.uint8)


def _patch_pipeline(
    *,
    source: np.ndarray | None = None,
    upscale_side_effect: Any = None,
    save_side_effect: Any = None,
):
    """Context-Manager-Fabrik: patcht ``load_image``/``upscale``/``save_image``."""
    if source is None:
        source = _fake_source()
    out_array = np.zeros((128, 128, 3), dtype=np.uint8)

    def _upscale(*_: Any, **__: Any) -> np.ndarray:  # noqa: ANN401
        if upscale_side_effect is not None:
            raise upscale_side_effect
        return out_array

    def _save(*_: Any, **__: Any) -> None:  # noqa: ANN401
        if save_side_effect is not None:
            raise save_side_effect

    return patch.multiple(
        "backend.cli.upscale_texture",
        load_image=lambda _path: source,
        upscale=_upscale,
        save_image=_save,
    )


@pytest.fixture
def existing_input_for_main(tmp_path: Path) -> Path:
    """``--input``-Datei, die ``Path.is_file()``-Validierung passiert.

    ``load_image`` ist im Test gepatcht, daher reicht eine Touch-Datei.
    """
    p = tmp_path / "sample.png"
    p.touch()
    return p


def test_main_happy_path_returns_zero(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Volle Mock-Pipeline → Exit 0, Output-Pfad auf stdout, Status auf stderr."""
    output_path = tmp_path / "result.png"
    with _patch_pipeline():
        rc = main(_argv(existing_input_for_main, output_path))
    assert rc == 0
    captured = capsys.readouterr()
    assert str(output_path) in captured.out
    # stderr-Status (Lanczos atomar, eine Zeile reicht):
    assert "Upscale" in captured.err
    assert "lanczos" in captured.err


def test_main_explicit_mode_appears_in_status_line(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``--mode bicubic`` taucht in der stderr-Statuszeile auf."""
    output_path = tmp_path / "result.png"
    with _patch_pipeline():
        rc = main(_argv(existing_input_for_main, output_path, "--mode", "bicubic"))
    assert rc == 0
    assert "bicubic" in capsys.readouterr().err


def test_main_validation_failure_returns_one(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Negativer ``--factor`` → Exit 1, klare stderr-Meldung, kein Traceback."""
    output_path = tmp_path / "result.png"
    argv = [
        "--input",
        str(existing_input_for_main),
        "--output",
        str(output_path),
        "--factor",
        "-1",
    ]
    with _patch_pipeline():
        rc = main(argv)
    assert rc == 1
    captured = capsys.readouterr()
    assert "Fehler:" in captured.err
    assert "--factor" in captured.err
    assert "Traceback" not in captured.err


def test_main_argparse_missing_required_returns_one(
    tmp_path: Path,
) -> None:
    """argparse-SystemExit (fehlendes Required-Flag) wird auf 1 statt 2 gemappt."""
    rc = main(["--output", str(tmp_path / "result.png"), "--factor", "2"])
    assert rc == 1


def test_main_invalid_image_returns_two(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``InvalidImageError`` aus ``load_image`` → Exit 2."""
    output_path = tmp_path / "result.png"

    def _raise(_p: Path) -> np.ndarray:
        raise InvalidImageError(_p, "korrupt")

    with patch("backend.cli.upscale_texture.load_image", _raise):
        rc = main(_argv(existing_input_for_main, output_path))
    assert rc == 2
    assert "korrupt" in capsys.readouterr().err


def test_main_save_failure_returns_two(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``OSError`` aus ``save_image`` → Exit 2 (Permission/Volume-voll-Domäne)."""
    output_path = tmp_path / "result.png"
    with _patch_pipeline(save_side_effect=OSError("Permission denied")):
        rc = main(_argv(existing_input_for_main, output_path))
    assert rc == 2
    assert "Permission denied" in capsys.readouterr().err


def test_main_save_value_error_returns_two(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``ValueError`` aus ``save_image`` (z. B. unbekanntes Suffix) → Exit 2."""
    output_path = tmp_path / "result.png"
    with _patch_pipeline(save_side_effect=ValueError("unbekanntes Suffix")):
        rc = main(_argv(existing_input_for_main, output_path))
    assert rc == 2
    assert "unbekanntes Suffix" in capsys.readouterr().err


def test_main_upscale_error_returns_three(
    existing_input_for_main: Path, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """``UpscaleError`` aus ``upscale`` → Exit 3."""
    output_path = tmp_path / "result.png"
    with _patch_pipeline(upscale_side_effect=UpscaleError("source shape kaputt")):
        rc = main(_argv(existing_input_for_main, output_path))
    assert rc == 3
    assert "source shape kaputt" in capsys.readouterr().err
