"""Symmetrisch zu :mod:`test_cli_scale_texture_seam_mask` mit Fokus auf:

* Default-Pfad ohne ``--seam-mask`` -> ``validated.seam_mask is None``.
* Maske wird **einmal** geladen und an **alle** Files im Batch durchgereicht.
* ``--seam-mask <nicht existent>`` -> Exit 1, Pipeline nicht geladen.
* Help-Output enthält den Flag-Hinweis.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from backend.cli import batch_scale as cli_batch
from backend.cli.batch_scale import (
    ValidationError,
    _load_seam_mask,
    build_parser,
    main,
    validate_args,
)

# --- Fixtures ---------------------------------------------------------------


@pytest.fixture
def folders(tmp_path: Path) -> tuple[Path, Path]:
    src = tmp_path / "src"
    src.mkdir()
    out = tmp_path / "out"
    out.mkdir()
    return src, out


@pytest.fixture
def valid_seam_mask_png(tmp_path: Path) -> Path:
    arr = np.zeros((512, 512), dtype=np.uint8)
    arr[:, 250:262] = 255
    path = tmp_path / "mask.png"
    Image.fromarray(arr, mode="L").save(path)
    return path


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


# --- Default ohne --seam-mask -----------------------------------------------


def test_seam_mask_default_is_none(folders: tuple[Path, Path]) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out))
    validated = validate_args(ns)
    assert validated.seam_mask is None


# --- _load_seam_mask --------------------------------------------------------


def test_load_seam_mask_returns_uint8_grayscale(valid_seam_mask_png: Path) -> None:
    arr = _load_seam_mask(valid_seam_mask_png)
    assert isinstance(arr, np.ndarray)
    assert arr.dtype == np.uint8
    assert arr.ndim == 2


def test_load_seam_mask_rejects_missing_file(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="existierende Datei"):
        _load_seam_mask(tmp_path / "missing.png")


def test_load_seam_mask_rejects_garbage_png(tmp_path: Path) -> None:
    garbage = tmp_path / "junk.png"
    garbage.write_bytes(b"definitely not a PNG")
    with pytest.raises(ValidationError, match="PNG"):
        _load_seam_mask(garbage)


# --- argparse-Smoke ---------------------------------------------------------


def test_seam_mask_arg_default_is_none(folders: tuple[Path, Path]) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out))
    assert ns.seam_mask is None


def test_validate_args_loads_seam_mask_from_png(
    folders: tuple[Path, Path], valid_seam_mask_png: Path
) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--seam-mask", str(valid_seam_mask_png)))
    validated = validate_args(ns)
    assert validated.seam_mask is not None
    assert validated.seam_mask.dtype == np.uint8
    assert validated.seam_mask.shape == (512, 512)


def test_validate_args_seam_mask_missing_file_raises(
    folders: tuple[Path, Path], tmp_path: Path
) -> None:
    src, out = folders
    parser = build_parser()
    ns = parser.parse_args(_argv(src, out, "--seam-mask", str(tmp_path / "no.png")))
    with pytest.raises(ValidationError, match="--seam-mask"):
        validate_args(ns)


# --- Help-Output ------------------------------------------------------------


def test_help_mentions_seam_mask() -> None:
    parser = build_parser()
    help_text = parser.format_help()
    assert "--seam-mask" in help_text
    assert "Graustufen" in help_text


# --- Maske wird global an alle Files durchgereicht ---------------------


def test_seam_mask_is_shared_across_all_files_in_batch(
    folders: tuple[Path, Path], valid_seam_mask_png: Path
) -> None:
    """Die einmal geladene Maske wird an alle Files im Batch durchgereicht. Identität (``is``) ist
    der stärkste Beweis dafür, dass keine Pro-File-Re-Allokation stattfindet."""
    src, out = folders
    for name in ("a.png", "b.png", "sub/c.png"):
        path = src / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()

    fake_sample = np.zeros((128, 128, 3), dtype=np.uint8)
    fake_master = np.full((512, 512, 3), 200, dtype=np.uint8)
    fake_pipeline = object()
    seam_mask_calls: list[Any] = []

    def _fake_load_pipeline(progress_cb=None, *, cache_dir=None):
        return fake_pipeline

    def _fake_load_image(_path):
        return fake_sample

    def _fake_generate(sample, source_cm, *, pipeline, seed, seam_width_pct, master_px, seam_mask):
        seam_mask_calls.append(seam_mask)
        return fake_master

    def _fake_save(_image, _path):
        pass

    with (
        patch.object(cli_batch, "load_lama_pipeline", _fake_load_pipeline),
        patch.object(cli_batch, "load_image", _fake_load_image),
        patch.object(cli_batch, "generate_seamless_tile", _fake_generate),
        patch.object(cli_batch, "save_image", _fake_save),
    ):
        exit_code = main(_argv(src, out, "--seam-mask", str(valid_seam_mask_png), "--quiet"))

    assert exit_code == 0
    assert len(seam_mask_calls) == 3
    # Alle drei Calls bekommen genau dieselbe Maske-Instanz.
    first = seam_mask_calls[0]
    assert isinstance(first, np.ndarray)
    assert all(m is first for m in seam_mask_calls), (
        "Maske wird pro File neu geladen oder re-allokiert."
    )


def test_seam_mask_missing_file_exits_validation_before_pipeline(
    folders: tuple[Path, Path], tmp_path: Path
) -> None:
    """``--seam-mask`` mit nicht existenter Datei -> Exit 1 ohne Pipeline-Load."""
    src, out = folders
    pipeline_calls: list[int] = []

    def _fake_load_pipeline(**_kw):
        pipeline_calls.append(1)
        return object()

    with patch.object(cli_batch, "load_lama_pipeline", _fake_load_pipeline):
        exit_code = main(_argv(src, out, "--seam-mask", str(tmp_path / "missing.png"), "--quiet"))
    assert exit_code == 1
    assert pipeline_calls == []
