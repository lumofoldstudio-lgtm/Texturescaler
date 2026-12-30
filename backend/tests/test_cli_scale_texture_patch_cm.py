"""Argparse-Smoke-Tests für ``--patch-cm`` in :mod:`backend.cli.scale_texture`.

Symmetrisch zu :mod:`tests.test_cli_batch_scale_patch_cm`; deckt den
Single-File-CLI-Pfad ab.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

import numpy as np
import pytest

from backend.cli import scale_texture as cli_scale
from backend.cli.defaults import DEFAULTS
from backend.cli.scale_texture import (
    ValidationError,
    build_parser,
    main,
    validate_args,
)


@pytest.fixture
def existing_input(tmp_path: Path) -> Path:
    p = tmp_path / "sample.png"
    p.touch()
    return p


@pytest.fixture
def output_path(tmp_path: Path) -> Path:
    return tmp_path / "result.png"


def _argv(input_path: Path, output_path: Path, *extras: str) -> list[str]:
    return [
        "--input",
        str(input_path),
        "--source-cm",
        "60",
        "60",
        "--output",
        str(output_path),
        *extras,
    ]


# --- Default + Range ---------------------------------------------------------


def test_patch_cm_default_matches_defaults_singleton(
    existing_input: Path, output_path: Path
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    assert ns.patch_cm == DEFAULTS.patch_cm


@pytest.mark.parametrize("patch_cm", [3.0, 4.5, 6.0, 10.0, 12.0])
def test_patch_cm_in_range_accepted(
    existing_input: Path, output_path: Path, patch_cm: float
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--patch-cm", str(patch_cm)))
    validated = validate_args(ns)
    assert validated.patch_cm == pytest.approx(patch_cm)


@pytest.mark.parametrize("patch_cm", [0.0, 1.0, 2.9, 12.01, 99.0])
def test_patch_cm_out_of_range_rejected(
    existing_input: Path, output_path: Path, patch_cm: float
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--patch-cm", str(patch_cm)))
    with pytest.raises(ValidationError, match="--patch-cm"):
        validate_args(ns)


# --- Konsistenz-Check gegen kürzeste Sample-Kante ----------------------------


def test_patch_cm_not_smaller_than_min_source_cm_rejected(
    existing_input: Path, output_path: Path
) -> None:
    parser = build_parser()
    ns = parser.parse_args(
        [
            "--input",
            str(existing_input),
            "--source-cm",
            "6",
            "6",
            "--output",
            str(output_path),
            "--patch-cm",
            "8",
        ]
    )
    with pytest.raises(ValidationError, match="kürzeste"):
        validate_args(ns)


def test_patch_cm_under_min_source_cm_accepted(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(
        [
            "--input",
            str(existing_input),
            "--source-cm",
            "6",
            "10",
            "--output",
            str(output_path),
            "--patch-cm",
            "5.5",
        ]
    )
    validated = validate_args(ns)
    assert validated.patch_cm == pytest.approx(5.5)


# --- LaMa-Pfad ignoriert patch_cm still --------------------------------------


def test_lama_filler_does_not_crash_with_custom_patch_cm(
    existing_input: Path, output_path: Path
) -> None:
    """``--patch-cm 4`` läuft im Single-File-LaMa-Pfad ohne Crash."""
    fake_sample = np.zeros((128, 128, 3), dtype=np.uint8)
    fake_master = np.full((512, 512, 3), 200, dtype=np.uint8)

    def _fake_generate(sample, source_cm, *, pipeline, seed, seam_width_pct, master_px, seam_mask):
        return fake_master

    with (
        patch.object(cli_scale, "load_image", lambda _p: fake_sample),
        patch.object(cli_scale, "load_lama_pipeline", lambda **_k: object()),
        patch.object(cli_scale, "generate_seamless_tile", _fake_generate),
        patch.object(cli_scale, "save_image", lambda *_a, **_k: None),
    ):
        exit_code = main(
            _argv(
                existing_input,
                output_path,
                "--filler",
                "lama",
                "--patch-cm",
                "4",
            )
        )

    assert exit_code == 0
