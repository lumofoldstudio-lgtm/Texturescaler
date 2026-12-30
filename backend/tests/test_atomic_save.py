"""Ein vorhandenes Bild übersteht jeden Fehler beim Speichern unverändert."""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

import numpy as np
import pytest
from PIL import Image

from backend.utils import atomic_io, image_io
from backend.utils.image_io import (
    ImageTooLargeError,
    InvalidImageError,
    load_image,
    load_image_reduced,
    read_image_size,
    save_image,
)

_BLACK = np.zeros((32, 32, 3), dtype=np.uint8)
_WHITE = np.full((32, 32, 3), 255, dtype=np.uint8)


@pytest.fixture(params=[".png", ".jpg", ".tif", ".bmp", ".webp"])
def existing(tmp_path: Path, request: pytest.FixtureRequest) -> Path:
    target = tmp_path / f"original{request.param}"
    save_image(_BLACK, target)
    return target


def _assert_untouched(target: Path, before: bytes) -> None:
    assert target.read_bytes() == before
    assert list(target.parent.iterdir()) == [target], "temporäre Datei blieb liegen"


def test_partial_write_keeps_original(existing: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = existing.read_bytes()

    def disk_full(_image: Image.Image, target: Path, **_kwargs: object) -> None:
        Path(target).write_bytes(b"halb")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Image.Image, "save", disk_full)
    with pytest.raises(OSError, match="No space"):
        save_image(_WHITE, existing)
    _assert_untouched(existing, before)


def test_rejected_replace_keeps_original(existing: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = existing.read_bytes()

    def denied(_source: Path, _target: Path) -> None:
        raise PermissionError("Zugriff verweigert")

    monkeypatch.setattr(atomic_io, "_REPLACE_RETRY_DELAY_S", 0.0)
    monkeypatch.setattr(atomic_io.os, "replace", denied)
    with pytest.raises(PermissionError):
        save_image(_WHITE, existing)
    _assert_untouched(existing, before)


@pytest.mark.skipif(sys.platform != "win32", reason="Dateisperren gibt es so nur unter Windows")
def test_locked_target_keeps_original(existing: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    before = existing.read_bytes()
    monkeypatch.setattr(atomic_io, "_REPLACE_RETRY_DELAY_S", 0.0)
    with existing.open("rb"), pytest.raises(PermissionError):
        save_image(_WHITE, existing)
    _assert_untouched(existing, before)


def test_success_replaces_and_leaves_no_temp_file(existing: Path) -> None:
    save_image(_WHITE, existing)
    assert load_image(existing).min() > 250
    assert list(existing.parent.iterdir()) == [existing]


def test_directory_as_target_is_rejected(tmp_path: Path) -> None:
    folder = tmp_path / "ordner.png"
    folder.mkdir()
    with pytest.raises(IsADirectoryError):
        save_image(_WHITE, folder)
    assert folder.is_dir()


def test_too_many_pixels_are_rejected_before_decoding(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "gross.png"
    save_image(_BLACK, path)
    monkeypatch.setattr(image_io, "MAX_IMAGE_PIXELS", 32 * 32 - 1)

    def no_decode(*_args: object) -> None:
        raise AssertionError("Bilddaten wurden dekodiert")

    monkeypatch.setattr(Image.Image, "load", no_decode)
    with pytest.raises(ImageTooLargeError, match="Megapixel"):
        load_image(path)


def test_other_decoders_are_disabled(tmp_path: Path) -> None:
    path = tmp_path / "getarnt.png"
    Image.fromarray(_WHITE).save(path, format="PPM")
    with pytest.raises(InvalidImageError):
        load_image(path)


@pytest.mark.parametrize("mode", ["RGBA", "LA", "P", "PA"])
def test_transparent_black_becomes_white(tmp_path: Path, mode: str) -> None:
    path = tmp_path / f"{mode}.{'tif' if mode == 'PA' else 'png'}"
    if mode == "P":
        img = Image.new("P", (4, 4), 0)
        img.putpalette([0, 0, 0, 200, 10, 10])
        img.putpixel((0, 0), 1)
        img.save(path, transparency=0)
    elif mode == "PA":
        # Kein erlaubtes Format speichert PA; die Umwandlung direkt prüfen.
        img = Image.new("RGBA", (4, 4), (0, 0, 0, 0)).convert("PA")
        assert np.asarray(image_io.to_rgb(img, path)).min() == 255
        return
    else:
        Image.new(mode, (4, 4)).save(path)
    pixels = load_image(path)
    assert pixels[2, 2].tolist() == [255, 255, 255]
    if mode == "P":
        assert pixels[0, 0].tolist() == [200, 10, 10]


def test_foreign_profile_is_reported(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    path = tmp_path / "profil.png"
    Image.fromarray(_WHITE).save(path, icc_profile=b"Display P3")
    with caplog.at_level(logging.WARNING):
        load_image(path)
    assert "Farbprofil" in caplog.text


def test_reduced_loading_keeps_requested_size_and_orientation(tmp_path: Path) -> None:
    path = tmp_path / "foto.jpg"
    exif = Image.Exif()
    exif[0x0112] = 6
    gradient = np.linspace(0, 255, 1600, dtype=np.uint8)
    pixels = np.broadcast_to(gradient[None, :, None], (1200, 1600, 3))
    Image.fromarray(np.ascontiguousarray(pixels)).save(path, exif=exif, quality=95)

    full, reduced = load_image(path), load_image_reduced(path, 400)
    assert read_image_size(path) == (1200, 1600) == full.shape[1::-1]
    assert reduced.shape == (533, 400, 3) or min(reduced.shape[:2]) >= 400
    assert reduced.shape[0] < full.shape[0]
    assert abs(float(reduced.mean()) - float(full.mean())) < 1.0


def test_atomic_text_write(tmp_path: Path) -> None:
    path = tmp_path / "daten.json"
    atomic_io.write_text_atomic(path, "Größe: ä")
    assert path.read_text(encoding="utf-8") == "Größe: ä"
    assert os.listdir(tmp_path) == ["daten.json"]
