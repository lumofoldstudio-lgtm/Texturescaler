"""Tests für ``POST /api/v1/library/open``.

Pipeline pro Test:

* ``tmp_path``-Ordner mit ein paar Mini-PNGs und Non-Bild-Dateien
  bauen.
* ``POST /library/open`` mit dem Ordner-Pfad.
* Prüfen: 200-Status, ``entries`` enthält nur die Bilder, Pfade
  sind absolut und kanonisiert, ``mtime``/``bytes`` plausibel.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import reset_registry
from backend.api.routes.library import reset_active_library_root
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_state() -> Iterator[None]:
    reset_registry()
    reset_active_library_root()
    yield
    reset_active_library_root()
    reset_registry()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(_MARKER_PORT)) as c:
        yield c


def _write_png(path: Path, size: int = 16, color: int = 128) -> None:
    arr = np.full((size, size, 3), color, dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, mode="RGB").save(path, format="PNG")


def test_open_returns_entries_for_image_folder(client: TestClient, tmp_path: Path) -> None:
    _write_png(tmp_path / "marmor_60x60.png")
    _write_png(tmp_path / "holz_30x60.jpg")
    _write_png(tmp_path / "sub" / "stoff_20x20.png")

    response = client.post(
        "/api/v1/library/open",
        json={"folder_path": str(tmp_path)},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert Path(body["folder_path"]) == tmp_path.resolve()
    filenames = sorted(e["filename"] for e in body["entries"])
    assert filenames == ["holz_30x60.jpg", "marmor_60x60.png", "stoff_20x20.png"]
    now = time.time()
    for entry in body["entries"]:
        assert Path(entry["absolute_path"]).is_file()
        assert entry["bytes"] > 0
        assert entry["mtime"] > 0
        # Ctime gesetzt + plausibel (> 0, nicht in der Zukunft).
        assert entry["ctime"] > 0
        assert entry["ctime"] <= now + 1.0
        assert "\\" not in entry["relative_path"], "relative_path muss POSIX-Separator nutzen"


def test_open_filters_non_image_suffixes(client: TestClient, tmp_path: Path) -> None:
    _write_png(tmp_path / "ok.png")
    (tmp_path / "readme.txt").write_text("kein Bild", encoding="utf-8")
    (tmp_path / "doc.pdf").write_bytes(b"%PDF-1.4 fake")

    response = client.post(
        "/api/v1/library/open",
        json={"folder_path": str(tmp_path)},
    )
    assert response.status_code == 200
    filenames = [e["filename"] for e in response.json()["entries"]]
    assert filenames == ["ok.png"]


def test_open_404_on_nonexistent_folder(client: TestClient, tmp_path: Path) -> None:
    response = client.post(
        "/api/v1/library/open",
        json={"folder_path": str(tmp_path / "gibts_nicht")},
    )
    assert response.status_code == 404
    body = response.json()
    assert "nicht gefunden" in body["detail"].lower()


def test_open_400_on_file_instead_of_folder(client: TestClient, tmp_path: Path) -> None:
    file_path = tmp_path / "single.png"
    _write_png(file_path)
    response = client.post(
        "/api/v1/library/open",
        json={"folder_path": str(file_path)},
    )
    assert response.status_code == 400
    assert "verzeichnis" in response.json()["detail"].lower()


def test_open_registers_active_root_for_thumbnail_check(client: TestClient, tmp_path: Path) -> None:
    """Folgeruf von ``/thumbnail`` muss die Root sehen — siehe test_api_thumbnails."""
    _write_png(tmp_path / "x.png")
    response = client.post(
        "/api/v1/library/open",
        json={"folder_path": str(tmp_path)},
    )
    assert response.status_code == 200

    from backend.api.routes.library import get_active_library_root

    assert get_active_library_root() == tmp_path.resolve()
