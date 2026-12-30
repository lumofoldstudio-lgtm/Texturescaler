"""Tests für ``GET /api/v1/thumbnail``.

Strategie:

* ``tmp_path`` als Library-Root + Cache-Root verwenden (Test-Hook in
  :func:`backend.api.routes.thumbnails.set_cache_root`).
* Zuerst ``POST /library/open`` rufen, damit der Path-Traversal-Check
  eine aktive Wurzel sieht.
* Prüfen: 200-Pfad mit JPG-Bytes, Cache-Hit-Wiederholung schnell,
  Path-Traversal-Versuch -> 400, unsupported Suffix -> 400,
  unbekannte Datei -> 404.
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
from backend.api.routes.thumbnails import set_cache_root
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_state(tmp_path: Path) -> Iterator[None]:
    reset_registry()
    reset_active_library_root()
    set_cache_root(tmp_path / "cache")
    yield
    set_cache_root(None)
    reset_active_library_root()
    reset_registry()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(_MARKER_PORT)) as c:
        yield c


def _write_png(path: Path, size: int = 400) -> None:
    """Schreibt ein ``size``-quadratisches PNG (groß genug zum Downsamplen)."""
    rng = np.random.default_rng(seed=42)
    arr = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, mode="RGB").save(path, format="PNG")


def _open_library(client: TestClient, folder: Path) -> None:
    response = client.post("/api/v1/library/open", json={"folder_path": str(folder)})
    assert response.status_code == 200


def test_thumbnail_returns_jpg_for_known_path(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    sample = library / "marmor.png"
    _write_png(sample)
    _open_library(client, library)

    response = client.get(
        "/api/v1/thumbnail",
        params={"path": str(sample), "size": 200},
    )
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("image/jpeg")
    # JPG-Magic = 0xFF 0xD8
    assert response.content[:2] == b"\xff\xd8"


def test_thumbnail_cache_hit_returns_cached_bytes(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    sample = library / "stein.png"
    _write_png(sample)
    _open_library(client, library)

    first = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert first.status_code == 200
    second = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert second.status_code == 200
    # Cache-Hit: gleiche Bytes (deterministisches Encode), Wall-Clock nicht hart geprüft
    # (Test-Maschinen-Varianz), aber Bit-Identität ist die Substanz des Cache-Hits.
    assert first.content == second.content


def test_thumbnail_rerenders_when_original_changes(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    sample = library / "wechsel.png"
    _write_png(sample, size=400)
    _open_library(client, library)

    first = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert first.status_code == 200
    first_bytes = first.content

    # Original überschreiben mit eindeutig anderem Inhalt + neuer mtime.
    time.sleep(0.01)  # Filesystem-mtime-Granularität
    arr = np.zeros((400, 400, 3), dtype=np.uint8)
    arr[:, :, 0] = 255
    Image.fromarray(arr, mode="RGB").save(sample, format="PNG")
    # mtime explizit nach vorne ziehen, damit FAT/exFAT-Granularität
    # (2 s) den Test nicht flaky macht.
    future = time.time() + 5.0
    import os

    os.utime(sample, (future, future))

    second = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert second.status_code == 200
    assert second.content != first_bytes, "Cache hätte neu gerendert werden müssen"


def test_thumbnail_sets_revalidation_headers(client: TestClient, tmp_path: Path) -> None:
    """Bibliothek-Refresh: ``Cache-Control``/``ETag``/``Last-Modified`` da.

    Ohne diese Header cacht der WebView den Thumbnail blind und zeigt nach
    einem Datei-Überschreiben das alte Bild bis zum App-Neustart.
    """
    library = tmp_path / "lib"
    library.mkdir()
    sample = library / "header.png"
    _write_png(sample)
    _open_library(client, library)

    response = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert response.status_code == 200, response.text
    assert response.headers["cache-control"] == "no-cache"
    # ETag ist HTTP-konform gequotet und kodiert die Größe, damit zwei
    # Größen derselben Datei nicht denselben Validator teilen.
    etag = response.headers["etag"]
    assert etag.startswith('"') and etag.endswith('"')
    assert etag.endswith('-200"')
    assert response.headers["last-modified"]


def test_thumbnail_etag_tracks_original_mtime(client: TestClient, tmp_path: Path) -> None:
    """Der ETag ändert sich, wenn die Originaldatei überschrieben wird —
    er leitet sich aus der Original-mtime ab, nicht aus der Cache-Datei."""
    library = tmp_path / "lib"
    library.mkdir()
    sample = library / "etag.png"
    _write_png(sample)
    _open_library(client, library)

    first = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert first.status_code == 200
    first_etag = first.headers["etag"]

    # Original mit neuer mtime überschreiben (Granularität-robust via utime).
    import os

    arr = np.zeros((400, 400, 3), dtype=np.uint8)
    arr[:, :, 1] = 255
    Image.fromarray(arr, mode="RGB").save(sample, format="PNG")
    future = time.time() + 5.0
    os.utime(sample, (future, future))

    second = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert second.status_code == 200
    assert second.headers["etag"] != first_etag


def test_thumbnail_path_traversal_rejected(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    _write_png(library / "in.png")
    # Datei außerhalb der Library.
    outside = tmp_path / "outside.png"
    _write_png(outside)
    _open_library(client, library)

    response = client.get("/api/v1/thumbnail", params={"path": str(outside), "size": 200})
    assert response.status_code == 400
    assert "library-wurzel" in response.json()["detail"].lower()


def test_thumbnail_unsupported_suffix_rejected(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    txt = library / "readme.txt"
    txt.write_text("nope", encoding="utf-8")
    _open_library(client, library)

    response = client.get("/api/v1/thumbnail", params={"path": str(txt), "size": 200})
    assert response.status_code == 400
    assert "bildformat" in response.json()["detail"].lower()


def test_thumbnail_invalid_size_rejected(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    _write_png(library / "ok.png")
    _open_library(client, library)

    response = client.get(
        "/api/v1/thumbnail",
        params={"path": str(library / "ok.png"), "size": 333},
    )
    assert response.status_code == 400
    assert "200" in response.json()["detail"]


def test_thumbnail_without_open_library_rejected(client: TestClient, tmp_path: Path) -> None:
    sample = tmp_path / "x.png"
    _write_png(sample)
    response = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": 200})
    assert response.status_code == 400
    assert "library" in response.json()["detail"].lower()


def test_thumbnail_size_512_and_1024_supported(client: TestClient, tmp_path: Path) -> None:
    library = tmp_path / "lib"
    library.mkdir()
    sample = library / "big.png"
    _write_png(sample, size=2048)
    _open_library(client, library)

    for size in (200, 512, 1024):
        response = client.get("/api/v1/thumbnail", params={"path": str(sample), "size": size})
        assert response.status_code == 200, f"size={size} fehlgeschlagen"
        assert response.content[:2] == b"\xff\xd8"
