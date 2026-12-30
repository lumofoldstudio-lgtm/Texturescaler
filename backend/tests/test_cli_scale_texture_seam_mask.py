"""Geprüft werden:

* Default-Pfad ohne ``--seam-mask`` -> ``ValidatedArgs.seam_mask is None``.
* ``--seam-mask <gültiges PNG>`` -> PNG wird als uint8-Graustufen-Array
  geladen und an ``generate_seamless_tile`` durchgereicht.
* ``--seam-mask <nicht existent>`` -> Exit-Code 1 (Validation) mit
  Klartext-Fehler.
* Help-Output enthält den Flag-Hinweis.

PIL/Pillow ist via OpenCV-Stack transitiv installiert. Echte PNG-Dateien via ``tmp_path`` +
``PIL.Image.new`` — Pillow zu mocken wäre Overengineering.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from PIL import Image

from backend.cli import scale_texture as cli_scale
from backend.cli.scale_texture import (
    ValidationError,
    _load_seam_mask,
    build_parser,
    main,
    validate_args,
)

# --- Fixtures ---------------------------------------------------------------


@pytest.fixture
def existing_input(tmp_path: Path) -> Path:
    p = tmp_path / "sample.png"
    p.touch()
    return p


@pytest.fixture
def output_path(tmp_path: Path) -> Path:
    return tmp_path / "result.png"


@pytest.fixture
def valid_seam_mask_png(tmp_path: Path) -> Path:
    """Erzeugt eine 512x512 Graustufen-PNG-Datei mit einem mittigen Streifen."""
    arr = np.zeros((512, 512), dtype=np.uint8)
    arr[:, 250:262] = 255
    path = tmp_path / "mask.png"
    Image.fromarray(arr, mode="L").save(path)
    return path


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


# --- Default ohne --seam-mask -----------------------------------------------


def test_seam_mask_default_is_none(existing_input: Path, output_path: Path) -> None:
    """Ohne ``--seam-mask`` bleibt ``ValidatedArgs.seam_mask`` auf ``None`` (Pfad)."""
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    validated = validate_args(ns)
    assert validated.seam_mask is None


# --- _load_seam_mask --------------------------------------------------------


def test_load_seam_mask_returns_uint8_grayscale(valid_seam_mask_png: Path) -> None:
    """Loader liefert ``np.ndarray`` mit ``dtype=uint8`` und ``ndim=2``."""
    arr = _load_seam_mask(valid_seam_mask_png)
    assert isinstance(arr, np.ndarray)
    assert arr.dtype == np.uint8
    assert arr.ndim == 2
    assert arr.shape == (512, 512)


def test_load_seam_mask_rejects_missing_file(tmp_path: Path) -> None:
    """Nicht existente Datei -> ValidationError mit Klartext."""
    missing = tmp_path / "does_not_exist.png"
    with pytest.raises(ValidationError, match="existierende Datei"):
        _load_seam_mask(missing)


def test_load_seam_mask_rejects_garbage_png(tmp_path: Path) -> None:
    """Datei existiert, ist aber kein PNG -> ValidationError."""
    garbage = tmp_path / "not_a_png.png"
    garbage.write_bytes(b"this is not a PNG header")
    with pytest.raises(ValidationError, match="PNG"):
        _load_seam_mask(garbage)


def test_load_seam_mask_converts_rgb_to_grayscale(tmp_path: Path) -> None:
    """RGB-PNG wird automatisch zu Graustufen reduziert (``.convert('L')``)."""
    rgb = np.zeros((512, 512, 3), dtype=np.uint8)
    rgb[:, 250:262, 0] = 255  # rote Streifen
    rgb[:, 250:262, 1] = 255
    rgb[:, 250:262, 2] = 255
    path = tmp_path / "rgb_mask.png"
    Image.fromarray(rgb, mode="RGB").save(path)
    arr = _load_seam_mask(path)
    assert arr.ndim == 2
    assert arr.dtype == np.uint8


# --- argparse-Smoke ---------------------------------------------------------


def test_seam_mask_arg_default_is_none(existing_input: Path, output_path: Path) -> None:
    parser = build_parser()
    ns = parser.parse_args(_argv(existing_input, output_path))
    assert ns.seam_mask is None


def test_seam_mask_arg_path_is_parsed(
    existing_input: Path, output_path: Path, valid_seam_mask_png: Path
) -> None:
    parser = build_parser()
    ns = parser.parse_args(
        _argv(existing_input, output_path, "--seam-mask", str(valid_seam_mask_png))
    )
    assert ns.seam_mask == valid_seam_mask_png


def test_validate_args_loads_seam_mask_from_png(
    existing_input: Path, output_path: Path, valid_seam_mask_png: Path
) -> None:
    """``validate_args`` lädt die PNG-Datei in ``seam_mask`` als uint8-Array."""
    parser = build_parser()
    ns = parser.parse_args(
        _argv(existing_input, output_path, "--seam-mask", str(valid_seam_mask_png))
    )
    validated = validate_args(ns)
    assert validated.seam_mask is not None
    assert validated.seam_mask.dtype == np.uint8
    assert validated.seam_mask.shape == (512, 512)
    # Streifen aus der Fixture muss erhalten sein.
    assert (validated.seam_mask[:, 250:262] == 255).all()


def test_validate_args_seam_mask_missing_file_raises(
    existing_input: Path, output_path: Path, tmp_path: Path
) -> None:
    parser = build_parser()
    ns = parser.parse_args(
        _argv(
            existing_input,
            output_path,
            "--seam-mask",
            str(tmp_path / "no.png"),
        )
    )
    with pytest.raises(ValidationError, match="--seam-mask"):
        validate_args(ns)


# --- Help-Output ------------------------------------------------------------


def test_help_mentions_seam_mask() -> None:
    parser = build_parser()
    help_text = parser.format_help()
    assert "--seam-mask" in help_text
    assert "Graustufen-Maske" in help_text or "Graustufen" in help_text


# --- End-to-End-Smoke: --seam-mask wird an generate_seamless_tile durchgereicht


def test_lama_run_passes_seam_mask_to_generate(
    existing_input: Path, output_path: Path, valid_seam_mask_png: Path
) -> None:
    """Bei aktivem ``--seam-mask`` muss die geladene Maske als ``np.ndarray``
    an ``generate_seamless_tile`` durchgereicht werden."""
    fake_sample = np.zeros((128, 128, 3), dtype=np.uint8)
    fake_master = np.full((512, 512, 3), 200, dtype=np.uint8)
    fake_pipeline = object()
    captured: dict[str, Any] = {}

    def _fake_load_image(_path):
        return fake_sample

    def _fake_load_pipeline(progress_cb=None, *, cache_dir=None):
        return fake_pipeline

    def _fake_generate(sample, source_cm, *, pipeline, seed, seam_width_pct, master_px, seam_mask):
        captured["seam_mask"] = seam_mask
        return fake_master

    def _fake_save(_image, _path):
        pass

    with (
        patch.object(cli_scale, "load_image", _fake_load_image),
        patch.object(cli_scale, "load_lama_pipeline", _fake_load_pipeline),
        patch.object(cli_scale, "generate_seamless_tile", _fake_generate),
        patch.object(cli_scale, "save_image", _fake_save),
    ):
        exit_code = main(
            _argv(existing_input, output_path, "--seam-mask", str(valid_seam_mask_png))
        )

    assert exit_code == 0
    received = captured["seam_mask"]
    assert isinstance(received, np.ndarray)
    assert received.shape == (512, 512)
    assert received.dtype == np.uint8


def test_lama_run_missing_seam_mask_exits_validation(
    existing_input: Path, output_path: Path, tmp_path: Path
) -> None:
    """``--seam-mask`` zeigt auf nicht existente Datei -> Exit 1
    (Validation) mit Klartext, **ohne** dass Pipeline geladen wird."""
    pipeline_calls: list[int] = []

    def _fake_load_pipeline(**_kw):
        pipeline_calls.append(1)
        return object()

    with patch.object(cli_scale, "load_lama_pipeline", _fake_load_pipeline):
        exit_code = main(
            _argv(
                existing_input,
                output_path,
                "--seam-mask",
                str(tmp_path / "missing.png"),
            )
        )
    assert exit_code == 1
    assert pipeline_calls == [], "Pipeline darf bei Validation-Fehler nicht geladen werden."
