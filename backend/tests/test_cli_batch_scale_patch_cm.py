"""Argparse-Smoke-Tests für ``--patch-cm`` in :mod:`backend.cli.batch_scale`.

Geprüft werden ausschließlich die neu eingeführten Aspekte:

* ``--patch-cm``-Default kommt aus :data:`DEFAULTS.patch_cm`.
* Range-Check ``[3.0, 12.0]``.
* Konsistenz-Check ``patch_cm < min(source_cm)``.
* ``ValidatedArgs.patch_cm`` trägt den Wert durch.
* Flag akzeptiert + LaMa-Lauf produziert keinen Crash (LaMa-Filler ignoriert
  ``patch_cm`` stumm).
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from backend.cli import batch_scale as cli_batch
from backend.cli.batch_scale import (
    ValidationError,
    build_parser,
    main,
    validate_args,
)
from backend.cli.defaults import DEFAULTS


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    return src, out


def _argv(src: Path, out: Path, *extras: str) -> list[str]:
    return [
        "--source-folder",
        str(src),
        "--output-folder",
        str(out),
        "--source-cm",
        "60",
        "60",
        *extras,
    ]


# --- Default + Range ---------------------------------------------------------


def test_patch_cm_default_matches_defaults_singleton(folders: tuple[Path, Path]) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out))
    assert ns.patch_cm == DEFAULTS.patch_cm


@pytest.mark.parametrize("patch_cm", [3.0, 4.5, 6.0, 10.0, 12.0])
def test_patch_cm_in_range_accepted(folders: tuple[Path, Path], patch_cm: float) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--patch-cm", str(patch_cm)))
    validated = validate_args(ns)
    assert validated.patch_cm == pytest.approx(patch_cm)


@pytest.mark.parametrize("patch_cm", [0.0, 1.0, 2.9, 12.01, 99.0])
def test_patch_cm_out_of_range_rejected(folders: tuple[Path, Path], patch_cm: float) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--patch-cm", str(patch_cm)))
    with pytest.raises(ValidationError, match="--patch-cm"):
        validate_args(ns)


# --- Konsistenz-Check gegen kürzeste Sample-Kante ----------------------------


def test_patch_cm_not_smaller_than_min_source_cm_rejected(folders: tuple[Path, Path]) -> None:
    """``patch_cm >= min(source_cm)`` -> ValidationError mit Klartext."""
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(
        [
            "--source-folder",
            str(src),
            "--output-folder",
            str(out),
            "--source-cm",
            "6",
            "6",
            "--patch-cm",
            "8",
        ]
    )
    with pytest.raises(ValidationError, match="kürzeste"):
        validate_args(ns)


def test_patch_cm_equal_to_min_source_cm_rejected(folders: tuple[Path, Path]) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(
        [
            "--source-folder",
            str(src),
            "--output-folder",
            str(out),
            "--source-cm",
            "6",
            "6",
            "--patch-cm",
            "6",
        ]
    )
    with pytest.raises(ValidationError, match="kürzeste"):
        validate_args(ns)


def test_patch_cm_under_min_source_cm_accepted(folders: tuple[Path, Path]) -> None:
    """Strikt < kürzeste Kante ist OK."""
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(
        [
            "--source-folder",
            str(src),
            "--output-folder",
            str(out),
            "--source-cm",
            "6",
            "10",
            "--patch-cm",
            "5.5",
        ]
    )
    validated = validate_args(ns)
    assert validated.patch_cm == pytest.approx(5.5)


# --- LaMa-Pfad ignoriert patch_cm still --------------------------------------


def test_lama_filler_does_not_crash_with_custom_patch_cm(
    folders: tuple[Path, Path],
) -> None:
    """``--patch-cm 4`` läuft im LaMa-Pfad ohne Crash durch; der Wert wird stumm verschluckt (kein
    Warning), Pipeline und ``generate_seamless_tile`` werden trotzdem aufgerufen."""
    src, out = folders
    (src / "sample.png").touch()

    fake_pipeline = object()
    generate_calls: list[int] = []

    def _fake_generate(*args, **kwargs):
        generate_calls.append(1)
        return np.zeros((512, 512, 3), dtype=np.uint8)

    with (
        patch.object(cli_batch, "load_lama_pipeline", lambda **_k: fake_pipeline),
        patch.object(cli_batch, "load_image", lambda _p: np.zeros((128, 128, 3), dtype=np.uint8)),
        patch.object(cli_batch, "generate_seamless_tile", _fake_generate),
        patch.object(cli_batch, "save_image", lambda *_a, **_k: None),
    ):
        exit_code = main(_argv(src, out, "--filler", "lama", "--patch-cm", "4", "--quiet"))

    assert exit_code == 0
    assert generate_calls == [1]
