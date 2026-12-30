"""Argparse-Smoke-Tests für die CLI-Migration.

Geprüft werden ausschließlich die durch die CLI neu eingeführten Aspekte:

* ``--filler={lama|quilting|cv}``-Choice mit Default ``lama``.
* ``--seam-width``-Range-Validierung (Prozent, [4, 15]).
* ``--master-px``-Range-Validierung.

Die Lama-Pipeline ist gemockt — die Tests rühren weder Modell-Cache noch
Netz an.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

from backend.cli import scale_texture as cli_scale
from backend.cli.scale_texture import (
    ValidationError,
    build_parser,
    main,
    validate_args,
)

# --- Fixtures ----------------------------------------------------------------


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


# --- --filler-Flag -----------------------------------------------------------


def test_filler_default_is_lama(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    assert ns.filler == "lama"


@pytest.mark.parametrize("filler", ["lama", "quilting", "cv"])
def test_filler_choice_accepts_three_values(
    existing_input: Path, output_path: Path, filler: str
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--filler", filler))
    assert ns.filler == filler


def test_filler_choice_rejects_unknown(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(_argv(existing_input, output_path, "--filler", "diffusion"))


# --- --seam-width-Range ------------------------------------------------------


def test_seam_width_default_is_8(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    assert ns.seam_width == 8


@pytest.mark.parametrize("seam_width", [4, 8, 15])
def test_seam_width_in_range_accepted(
    existing_input: Path, output_path: Path, seam_width: int
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--seam-width", str(seam_width)))
    validated = validate_args(ns)
    assert validated.seam_width_pct == pytest.approx(seam_width / 100.0)


@pytest.mark.parametrize("seam_width", [3, 0, -1, 16, 100])
def test_seam_width_out_of_range_rejected(
    existing_input: Path, output_path: Path, seam_width: int
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--seam-width", str(seam_width)))
    with pytest.raises(ValidationError, match="--seam-width"):
        validate_args(ns)


# --- --master-px-Range -------------------------------------------------------


def test_master_px_default_is_512(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    assert ns.master_px == 512


def test_master_px_512_accepted(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--master-px", "512"))
    validated = validate_args(ns)
    assert validated.master_px == 512


@pytest.mark.parametrize("master_px", [256, 511, 513, 1024, 1280, 2048])
def test_master_px_out_of_range_rejected(
    existing_input: Path, output_path: Path, master_px: int
) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path, "--master-px", str(master_px)))
    with pytest.raises(ValidationError, match="--master-px"):
        validate_args(ns)


# --- Noch nicht verfügbare Ausgaben -------------------------------------------


@pytest.mark.parametrize(
    "request_args", [["--filler", "quilting"], ["--filler", "cv"], ["--target-cm", "80", "360"]]
)
def test_unavailable_request_exits_before_any_work(
    existing_input: Path,
    output_path: Path,
    request_args: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    from backend.cli import scale_texture

    monkeypatch.setattr(scale_texture, "load_lama_pipeline", lambda **_kw: pytest.fail("geladen"))
    assert main(_argv(existing_input, output_path, *request_args)) == 4
    assert request_args[0] in capsys.readouterr().err
    assert not output_path.exists()


# --- Lama-Default-Pfad lädt Pipeline + ruft generate_seamless_tile auf -------


def test_filler_lama_invokes_pipeline_load_and_generate(
    existing_input: Path, output_path: Path
) -> None:
    """End-to-End-Smoke-Test: --filler=lama läuft durch, lädt Pipeline,
    ruft ``generate_seamless_tile`` mit den geparsten Hyperparametern auf
    und schreibt das Ergebnis."""
    fake_sample = np.zeros((128, 128, 3), dtype=np.uint8)
    fake_master = np.full((512, 512, 3), 200, dtype=np.uint8)
    fake_pipeline = object()
    captured: dict[str, Any] = {}

    def _fake_load_image(path):
        captured["load_image"] = path
        return fake_sample

    def _fake_load_pipeline(progress_cb=None, *, cache_dir=None):
        captured["load_pipeline"] = (progress_cb, cache_dir)
        return fake_pipeline

    def _fake_generate(sample, source_cm, *, pipeline, seed, seam_width_pct, master_px, seam_mask):
        captured["generate"] = {
            "sample": sample,
            "source_cm": source_cm,
            "pipeline": pipeline,
            "seed": seed,
            "seam_width_pct": seam_width_pct,
            "master_px": master_px,
            "seam_mask": seam_mask,
        }
        return fake_master

    def _fake_save(image, path):
        captured["save"] = (image, path)

    with (
        patch.object(cli_scale, "load_image", _fake_load_image),
        patch.object(cli_scale, "load_lama_pipeline", _fake_load_pipeline),
        patch.object(cli_scale, "generate_seamless_tile", _fake_generate),
        patch.object(cli_scale, "save_image", _fake_save),
    ):
        exit_code = main(
            _argv(
                existing_input,
                output_path,
                "--filler",
                "lama",
                "--master-px",
                "512",
                "--seam-width",
                "10",
                "--seed",
                "42",
            )
        )

    assert exit_code == 0
    assert captured["generate"]["pipeline"] is fake_pipeline
    assert captured["generate"]["seam_width_pct"] == pytest.approx(0.10)
    assert captured["generate"]["master_px"] == 512
    assert captured["generate"]["seed"] == 42
    # Ohne --seam-mask soll der Default-Pfad (None) durchgereicht werden.
    assert captured["generate"]["seam_mask"] is None
    assert captured["save"][0] is fake_master
    assert captured["save"][1] == output_path
