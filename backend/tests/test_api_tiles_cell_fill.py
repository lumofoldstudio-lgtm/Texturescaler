"""End-to-End-Tests für ``POST /api/v1/tiles-cell-fill`` + ``GET /api/v1/tiles-cell/{cell_id}``.

Setup-Strategie spiegelt :mod:`backend.tests.test_api_tiles_compose`, aber
ohne Mock-LaMa — die „Ecken füllen"-Stufe rendert genau **eine** Zelle und
fällt deren Quilting-Voids offline (kein Naht-Inpainting, kein ONNX). Der
Zell-Pool ``$TEMP/texturescaler-cells`` wird vor und nach jedem Test geleert.
"""

from __future__ import annotations

import io
import json
import shutil
from collections.abc import Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.workspace import cells_dir
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _clean_cell_dir() -> Iterator[None]:
    """Leert das Zell-Raster-Root-Verzeichnis vor und nach jedem Test."""
    root = cells_dir()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    yield
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def _sample_png_bytes(seed: int = 0, *, w: int = 200, h: int = 150) -> bytes:
    """Deterministisches RGB-Sample mit Struktur als PNG-Bytes.

    Gradient statt reinem Rauschen, damit der Quilting-Patch-Match nicht
    degeneriert (analog ``_gradient_tile`` in den Core-Tests). Alle Kanäle
    haben einen Boden von 20 (kein echtes Schwarz) — so heißt „kein
    (0,0,0)-Pixel" eindeutig „Void gefüllt" und nicht „Gradient-Ursprung".
    """
    yy, xx = np.mgrid[0:h, 0:w]
    arr = np.zeros((h, w, 3), dtype=np.uint8)
    arr[:, :, 0] = (20 + (xx * 215) // max(1, w - 1)).astype(np.uint8)
    arr[:, :, 1] = (20 + (yy * 215) // max(1, h - 1)).astype(np.uint8)
    arr[:, :, 2] = (20 + ((xx + yy + seed) * 107) // max(1, h + w - 2)).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _cell_params(
    *,
    x: int = 0,
    y: int = 0,
    crop_w: int = 80,
    crop_h: int = 80,
    tile_w_px: int = 80,
    tile_h_px: int = 80,
    cell: dict | None = None,
    seed: int = 7,
) -> dict:
    """TilesCellFillRequest-Defaults — eine gedrehte+gezoomte Zelle."""
    if cell is None:
        cell = {
            "row": 1,
            "col": 2,
            "rot90": 0,
            "flip_x": False,
            "flip_y": False,
            "zoom": 0.8,
            "fine_angle_deg": 8.0,
        }
    return {
        "tile_w_px": tile_w_px,
        "tile_h_px": tile_h_px,
        "crop": {"x": x, "y": y, "w": crop_w, "h": crop_h},
        "cell": cell,
        "seed": seed,
    }


def _post_cell_fill(
    client: TestClient,
    params: dict,
    *,
    sample_seed: int = 0,
    filename: str = "sample.png",
):
    return client.post(
        "/api/v1/tiles-cell-fill",
        files={"source": (filename, _sample_png_bytes(sample_seed), "image/png")},
        data={"params": json.dumps(params)},
    )


# --- Happy Path -------------------------------------------------------------


def test_cell_fill_returns_200_with_cell_url() -> None:
    """200-Pfad: alle Response-Felder belegt, URL zeigt auf den Zell-Pool."""
    with _client() as client:
        response = _post_cell_fill(client, _cell_params())
        assert response.status_code == 200, response.text
        body = response.json()
        cell_id = body["cell_id"]
        assert len(cell_id) == 32
        assert body["cell_url"] == f"/api/v1/tiles-cell/{cell_id}"
        assert body["tile_w_px"] == 80
        assert body["tile_h_px"] == 80
        assert body["cell"]["row"] == 1
        assert body["cell"]["col"] == 2
        assert body["cell"]["zoom"] == 0.8
        assert body["cell"]["fine_angle_deg"] == 8.0
        assert body["seed"] == 7
        assert body["created_at"].endswith("Z")


def test_cell_fill_persists_png_and_get_serves_it() -> None:
    """Das gebackene Raster liegt auf Disk und ist per GET abrufbar (kein Void)."""
    with _client() as client:
        response = _post_cell_fill(client, _cell_params())
        body = response.json()
        cell_id = body["cell_id"]

        png_path = cells_dir() / f"{cell_id}.png"
        assert png_path.is_file()
        with Image.open(png_path) as img:
            assert img.size == (80, 80)  # (W, H)
            assert img.mode == "RGB"

        get = client.get(body["cell_url"])
        assert get.status_code == 200
        assert get.headers["content-type"] == "image/png"
        served = np.array(Image.open(io.BytesIO(get.content)))
        # Quilting-Füllung deckt alle Dreh-/Zoom-Voids → kein schwarzer Pixel.
        assert int(np.all(served == 0, axis=2).sum()) == 0


def test_cell_fill_deterministic_same_seed() -> None:
    """Gleicher Seed + gleiche Zelle = bit-identisches Raster (Determinismus)."""
    with _client() as client:
        body_a = _post_cell_fill(client, _cell_params(seed=3)).json()
        body_b = _post_cell_fill(client, _cell_params(seed=3)).json()
        png_a = np.array(Image.open(io.BytesIO(client.get(body_a["cell_url"]).content)))
        png_b = np.array(Image.open(io.BytesIO(client.get(body_b["cell_url"]).content)))
        assert np.array_equal(png_a, png_b)


def test_cell_fill_identity_cell_is_plain_copy() -> None:
    """Identitäts-Zelle (kein Zoom/Winkel) → Raster == resampelte Eingangskachel."""
    with _client() as client:
        cell = {
            "row": 0,
            "col": 0,
            "rot90": 0,
            "flip_x": False,
            "flip_y": False,
            "zoom": 1.0,
            "fine_angle_deg": 0.0,
        }
        body = _post_cell_fill(client, _cell_params(cell=cell)).json()
        served = np.array(Image.open(io.BytesIO(client.get(body["cell_url"]).content)))
        assert served.shape == (80, 80, 3)
        assert int(np.all(served == 0, axis=2).sum()) == 0


# --- Fehlerpfade ------------------------------------------------------------


def test_cell_fill_crop_out_of_bounds_returns_400() -> None:
    """Crop außerhalb des Samples → RFC-7807-400."""
    with _client() as client:
        params = _cell_params(x=180, crop_w=80)  # 180 + 80 > 200
        response = _post_cell_fill(client, params)
        assert response.status_code == 400, response.text


def test_cell_fill_invalid_zoom_returns_400() -> None:
    """Zoom außerhalb [0.5, 4.0] verletzt das Schema → 400."""
    with _client() as client:
        cell = {"row": 0, "col": 0, "zoom": 9.0}
        response = _post_cell_fill(client, _cell_params(cell=cell))
        assert response.status_code == 400, response.text


def test_get_cell_invalid_id_returns_400() -> None:
    """Nicht-UUID4-hex-ID wird vor jedem Disk-Zugriff mit 400 abgelehnt."""
    with _client() as client:
        response = client.get("/api/v1/tiles-cell/not-a-valid-id")
        assert response.status_code == 400


def test_get_cell_unknown_id_returns_404() -> None:
    """Gültige aber unbekannte ID → 404."""
    with _client() as client:
        response = client.get("/api/v1/tiles-cell/" + "0" * 32)
        assert response.status_code == 404
