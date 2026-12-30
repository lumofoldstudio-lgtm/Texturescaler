"""Argparse-Smoke-Tests für :mod:`backend.cli.batch_scale`.

Geprüft werden die durch die CLI neu eingeführten Aspekte:

* ``--filler={lama|quilting|cv}``-Choice, Default ``lama``.
* ``--master-px``/``--seam-width``-Range-Validierung.
* ``--filler=quilting`` / ``--filler=cv`` enden mit Exit-Code 4
* Pipeline-Hoisting: ``load_lama_pipeline`` wird **einmal** geladen und für
  alle Files wiederverwendet (Counter via Mock).
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest

from backend.cli import batch_scale as cli_batch
from backend.cli.batch_scale import (
    ValidationError,
    _plan_batch,
    build_parser,
    main,
    validate_args,
)

# --- Fixtures ----------------------------------------------------------------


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


# --- --filler-Flag -----------------------------------------------------------


def test_filler_default_is_lama(folders: tuple[Path, Path]) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out))
    assert ns.filler == "lama"


@pytest.mark.parametrize("filler", ["lama", "quilting", "cv"])
def test_filler_choice_accepts_three_values(folders: tuple[Path, Path], filler: str) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--filler", filler))
    assert ns.filler == filler


def test_filler_choice_rejects_unknown(folders: tuple[Path, Path]) -> None:
    src, out = folders
    parser = build_parser()
    with pytest.raises(SystemExit):
        parser.parse_args(_argv(src, out, "--filler", "diffusion"))


# --- Range-Validierung -------------------------------------------------------


@pytest.mark.parametrize("seam_width", [3, 16, 100])
def test_seam_width_out_of_range_rejected(folders: tuple[Path, Path], seam_width: int) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--seam-width", str(seam_width)))
    with pytest.raises(ValidationError, match="--seam-width"):
        validate_args(ns)


@pytest.mark.parametrize("master_px", [256, 511, 513, 1024, 1280, 2048])
def test_master_px_out_of_range_rejected(folders: tuple[Path, Path], master_px: int) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--master-px", str(master_px)))
    with pytest.raises(ValidationError, match="--master-px"):
        validate_args(ns)


def test_source_equals_output_rejected(folders: tuple[Path, Path]) -> None:
    src, _out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, src))
    with pytest.raises(ValidationError, match="nicht identisch"):
        validate_args(ns)


# --- Noch nicht verfügbare Filler --------------------------------------------


@pytest.mark.parametrize("filler", ["quilting", "cv"])
def test_unavailable_filler_exits_without_traceback(
    folders: tuple[Path, Path], filler: str, capsys: pytest.CaptureFixture[str]
) -> None:
    src, out = folders
    assert main(_argv(src, out, "--filler", filler)) == 4
    assert filler in capsys.readouterr().err
    assert not list(out.iterdir())


# --- Zielplan ----------------------------------------------------------------


def _touch(*paths: Path) -> None:
    for path in paths:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()


def test_plan_separates_extensions_and_subfolders(tmp_path: Path) -> None:
    src, out = tmp_path / "in", tmp_path / "out"
    out.mkdir()
    _touch(src / "a.png", src / "a.jpg", src / "unter" / "a.jpg")
    plan = _plan_batch(validate_args(build_parser().parse_args(_argv(src, out))))
    assert {target.relative_to(out).as_posix() for _, target in plan} == {
        "a_png_master.png",
        "a_jpg_master.png",
        "unter/a_jpg_master.png",
    }


def test_plan_ignores_output_folder_inside_source(tmp_path: Path) -> None:
    src = tmp_path / "in"
    out = src / "fertig"
    out.mkdir(parents=True)
    _touch(src / "a.png", out / "a_png_master.png")
    plan = _plan_batch(validate_args(build_parser().parse_args(_argv(src, out))))
    assert [source.name for source, _ in plan] == ["a.png"]


def test_colliding_targets_stop_before_model_load(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from backend.cli import batch_scale

    src, out = tmp_path / "in", tmp_path / "out"
    out.mkdir()
    _touch(src / "a.png", src / "b.png")
    monkeypatch.setattr(batch_scale, "_build_output_path", lambda *_args: out / "gleich.png")
    monkeypatch.setattr(batch_scale, "load_lama_pipeline", lambda **_kw: pytest.fail("geladen"))
    assert main(_argv(src, out)) == 1
    assert "dieselbe Datei" in capsys.readouterr().err


# --- Pipeline-Hoisting -------------------------------------------------------


def test_lama_batch_hoists_pipeline_load_outside_file_loop(
    folders: tuple[Path, Path], tmp_path: Path
) -> None:
    """``load_lama_pipeline`` darf nur **einmal** aufgerufen werden, egal wie viele Files in der
    Schleife landen."""
    src, out = folders
    # Drei Dummy-Sample-Dateien mit Image-Suffix (Inhalt egal, weil load_image
    # gemockt wird).
    for name in ("a.png", "b.png", "sub/c.png"):
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    fake_sample = np.zeros((128, 128, 3), dtype=np.uint8)
    fake_master = np.full((512, 512, 3), 200, dtype=np.uint8)
    fake_pipeline = object()

    load_pipeline_calls = 0
    generate_calls: list[dict[str, Any]] = []
    save_calls: list[Path] = []

    def _fake_load_pipeline(progress_cb=None, *, cache_dir=None):
        nonlocal load_pipeline_calls
        load_pipeline_calls += 1
        return fake_pipeline

    def _fake_load_image(path):
        return fake_sample

    def _fake_generate(sample, source_cm, *, pipeline, seed, seam_width_pct, master_px, seam_mask):
        generate_calls.append(
            {
                "pipeline": pipeline,
                "seed": seed,
                "master_px": master_px,
                "seam_mask": seam_mask,
            }
        )
        return fake_master

    def _fake_save(image, path):
        save_calls.append(path)

    with (
        patch.object(cli_batch, "load_lama_pipeline", _fake_load_pipeline),
        patch.object(cli_batch, "load_image", _fake_load_image),
        patch.object(cli_batch, "generate_seamless_tile", _fake_generate),
        patch.object(cli_batch, "save_image", _fake_save),
    ):
        exit_code = main(_argv(src, out, "--filler", "lama", "--quiet"))

    assert exit_code == 0
    assert load_pipeline_calls == 1, (
        f"Pipeline-Hoisting verletzt: load_lama_pipeline {load_pipeline_calls}× aufgerufen"
    )
    assert len(generate_calls) == 3
    assert all(call["pipeline"] is fake_pipeline for call in generate_calls)
    # Ohne --seam-mask soll der Default-Pfad (None) bei allen Files greifen.
    assert all(call["seam_mask"] is None for call in generate_calls)
    assert len(save_calls) == 3


def test_lama_batch_skip_existing_without_overwrite(
    folders: tuple[Path, Path], tmp_path: Path
) -> None:
    """Output existiert bereits + kein ``--overwrite`` → File wird
    übersprungen, ``generate_seamless_tile`` nicht aufgerufen."""
    src, out = folders
    (src / "sample.png").touch()
    # Pre-existing Output mit Master-Naming-Schema.
    (out / "sample_png_master.png").touch()

    fake_pipeline = object()
    generate_calls: list[int] = []

    def _fake_generate(*args, **kwargs):
        generate_calls.append(1)
        return np.zeros((128, 128, 3), dtype=np.uint8)

    with (
        patch.object(cli_batch, "load_lama_pipeline", lambda **_k: fake_pipeline),
        patch.object(cli_batch, "load_image", lambda _p: np.zeros((128, 128, 3), dtype=np.uint8)),
        patch.object(cli_batch, "generate_seamless_tile", _fake_generate),
        patch.object(cli_batch, "save_image", lambda *_a, **_k: None),
    ):
        exit_code = main(_argv(src, out, "--quiet"))

    assert exit_code == 0
    assert generate_calls == [], "Skip-Logik hat nicht gegriffen"
