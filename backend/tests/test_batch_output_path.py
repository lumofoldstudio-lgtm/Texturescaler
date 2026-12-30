"""Tests für :func:`backend.core.batch.build_output_path`.

Schema: ``<rel-dir>/<stem>_<int W>x<int H>cm.<suffix>``. Die Quell-
Unterordner-Struktur wird relativ zu ``source_folder`` gespiegelt.
Float-Targets werden über Pythons :func:`round` (Banker-Rounding) auf
int gerundet. Suffix kommt aus dem internen Format→Suffix-Mapping.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from backend.core.batch import build_output_path


def test_int_targets_use_compact_filename(tmp_path: Path) -> None:
    src = tmp_path / "src"
    out = build_output_path(
        src / "marmor.jpg", src, tmp_path, target_cm=(80, 360), output_format="png"
    )
    assert out == tmp_path / "marmor_80x360cm.png"


@pytest.mark.parametrize(
    ("output_format", "expected_suffix"),
    [
        ("png", ".png"),
        ("jpg", ".jpg"),
        ("tiff", ".tiff"),
        ("bmp", ".bmp"),
        ("webp", ".webp"),
    ],
)
def test_format_to_suffix(tmp_path: Path, output_format: str, expected_suffix: str) -> None:
    src = tmp_path / "src"
    out = build_output_path(
        src / "foo.jpg", src, tmp_path, target_cm=(60, 60), output_format=output_format
    )
    assert out.suffix == expected_suffix


def test_decimal_target_rounds_with_banker_rounding(tmp_path: Path) -> None:
    """Banker-Rounding: ``80.4`` → 80, ``360.6`` → 361."""
    src = tmp_path / "src"
    out = build_output_path(
        src / "marmor.jpg", src, tmp_path, target_cm=(80.4, 360.6), output_format="png"
    )
    assert out == tmp_path / "marmor_80x361cm.png"


def test_input_suffix_is_irrelevant_for_output_suffix(tmp_path: Path) -> None:
    """Output-Suffix kommt aus ``output_format``, nicht aus dem Input-Pfad."""
    src = tmp_path / "src"
    out = build_output_path(
        src / "photo.JPEG",
        src,
        tmp_path,
        target_cm=(60, 60),
        output_format="png",
    )
    assert out == tmp_path / "photo_60x60cm.png"


def test_subfolder_structure_is_mirrored(tmp_path: Path) -> None:
    """Quell-Unterordner bleiben relativ zu ``source_folder`` erhalten."""
    src = tmp_path / "src"
    out_folder = tmp_path / "out"
    out = build_output_path(
        src / "level1" / "level2" / "marble.png",
        src,
        out_folder,
        target_cm=(80, 360),
        output_format="png",
    )
    assert out == out_folder / "level1" / "level2" / "marble_80x360cm.png"


def test_same_stem_in_different_subfolders_does_not_collide(tmp_path: Path) -> None:
    """Regression: gleicher Stem aus zwei Quell-Ordnern → zwei Output-Pfade.

    Vor dem Fix mappten ``wood/oak.jpg`` und ``stone/oak.jpg`` beide auf
    dieselbe flache Datei ``oak_…cm.png`` → stiller Datenverlust.
    """
    src = tmp_path / "src"
    out_folder = tmp_path / "out"
    wood = build_output_path(
        src / "wood" / "oak.jpg", src, out_folder, target_cm=(80, 80), output_format="png"
    )
    stone = build_output_path(
        src / "stone" / "oak.jpg", src, out_folder, target_cm=(80, 80), output_format="png"
    )
    assert wood != stone
    assert wood == out_folder / "wood" / "oak_80x80cm.png"
    assert stone == out_folder / "stone" / "oak_80x80cm.png"


def test_unknown_format_raises_value_error(tmp_path: Path) -> None:
    """Unbekanntes Format ist Programmierfehler — :class:`ValueError`."""
    src = tmp_path / "src"
    with pytest.raises(ValueError, match="Unbekanntes Output-Format"):
        build_output_path(
            src / "marmor.jpg", src, tmp_path, target_cm=(80, 360), output_format="gif"
        )
