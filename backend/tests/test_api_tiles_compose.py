"""End-to-End-Tests für ``POST /api/v1/tiles-compose``.

Setup-Strategie spiegelt :mod:`backend.tests.test_compose_endpoint`:

* **Mock-LaMa-Pipeline** vermeidet den 200-MB-ONNX-Download im Test.
  :class:`_FakeLamaSession` schreibt im Maskenbereich konstantes Grau,
  damit Tests sehen können, dass LaMa an den Naht-Linien tatsächlich
  Pixel überschrieben hat.
* **Mini-Sample** (200x150 px, deterministisches RGB-Rauschen). Reicht
  für rechteckige Crops und verschiedene Grid-Konfigurationen.
* **Frischer Master-Dir pro Test.** ``$TEMP/texturescaler-masters`` wird vor jedem Test geleert —
  sowohl Tiles- als auch Compose-Routen schreiben hierhin.

Der Test für den geteilten Master-Pool prüft, dass die GET-Endpoints
aus :mod:`backend.api.routes.compose` einen Tiles-Output unverändert
ausliefern.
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

from backend.api.lama import set_lama_factory
from backend.api.workspace import cells_dir, masters_dir
from backend.main import create_app

_MARKER_PORT = 8000


class _FakeLamaSession:
    """Mock-Pipeline: schreibt im Maskenbereich konstantes Grau (200).

    Werte ``200`` ist deutlich vom Sample-Rauschen unterscheidbar, sodass
    Pixel-Assertions an den Naht-Linien eindeutig sind.
    """

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        out = image.copy()
        out[mask == 255] = 200
        return out


@pytest.fixture(autouse=True)
def _fake_lama() -> Iterator[None]:
    set_lama_factory(lambda: _FakeLamaSession())
    yield
    set_lama_factory(None)


@pytest.fixture(autouse=True)
def _clean_master_dir() -> Iterator[None]:
    """Leert das geteilte Master-Root-Verzeichnis vor und nach jedem Test."""
    root = masters_dir()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    yield
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def _sample_png_bytes(seed: int = 0, *, w: int = 200, h: int = 150) -> bytes:
    """Deterministisches RGB-Sample als PNG-Bytes."""
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _default_params(
    *,
    x: int = 0,
    y: int = 0,
    crop_w: int = 100,
    crop_h: int = 100,
    tile_w_px: int = 100,
    tile_h_px: int = 100,
    grid: list[dict] | None = None,
    seam_width_px: int = 24,
    soft_edge: bool = False,
    seed: int = 7,
) -> dict:
    """TilesComposeRequest-Defaults — 2x2-Grid mit 100x100-Tile."""
    if grid is None:
        grid = [
            {"row": 0, "col": 0, "rot90": 0, "flip_x": False, "flip_y": False},
            {"row": 0, "col": 1, "rot90": 0, "flip_x": True, "flip_y": False},
            {"row": 1, "col": 0, "rot90": 0, "flip_x": False, "flip_y": True},
            {"row": 1, "col": 1, "rot90": 0, "flip_x": True, "flip_y": True},
        ]
    return {
        "tile_w_px": tile_w_px,
        "tile_h_px": tile_h_px,
        "crop": {"x": x, "y": y, "w": crop_w, "h": crop_h},
        "grid": grid,
        "seam_width_px": seam_width_px,
        "soft_edge": soft_edge,
        "seed": seed,
    }


def _post_tiles_compose(
    client: TestClient,
    params: dict,
    *,
    sample_seed: int = 0,
    sample_w: int = 200,
    sample_h: int = 150,
    filename: str = "sample.png",
):
    return client.post(
        "/api/v1/tiles-compose",
        files={
            "source": (
                filename,
                _sample_png_bytes(sample_seed, w=sample_w, h=sample_h),
                "image/png",
            )
        },
        data={"params": json.dumps(params)},
    )


# --- Happy Path -------------------------------------------------------------


def test_tiles_compose_returns_200_with_master_urls() -> None:
    """200-Pfad: alle Response-Felder belegt, URLs zeigen auf den Master-Pool."""
    with _client() as client:
        response = _post_tiles_compose(client, _default_params())
        assert response.status_code == 200, response.text
        body = response.json()
        master_id = body["master_id"]
        assert len(master_id) == 32
        assert body["master_url"] == f"/api/v1/master/{master_id}"
        assert body["master_meta_url"] == f"/api/v1/master/{master_id}/meta"
        assert body["tile_w_px"] == 100
        assert body["tile_h_px"] == 100
        assert body["composite_w_px"] == 200
        assert body["composite_h_px"] == 200
        assert body["crop_rect"] == {"x": 0, "y": 0, "w": 100, "h": 100}
        assert len(body["grid"]) == 4
        assert body["seam_width_px"] == 24
        assert body["soft_edge"] is False
        assert body["source_filename"] == "sample.png"
        assert body["seed"] == 7
        assert body["created_at"].endswith("Z")


def test_tiles_compose_persists_png_and_sidecar_in_master_dir() -> None:
    """Sidecar enthält alle erwarteten Felder, PNG hat Komposit-Maße."""
    with _client() as client:
        response = _post_tiles_compose(client, _default_params())
        master_id = response.json()["master_id"]

        master_dir = masters_dir() / master_id
        png_path = master_dir / "master.png"
        json_path = master_dir / "master.json"

        assert png_path.is_file()
        assert json_path.is_file()

        with Image.open(png_path) as img:
            assert img.size == (200, 200)  # (W, H)
            assert img.mode == "RGB"

        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
        assert sidecar["master_id"] == master_id
        assert sidecar["tile_w_px"] == 100
        assert sidecar["tile_h_px"] == 100
        assert sidecar["composite_w_px"] == 200
        assert sidecar["composite_h_px"] == 200
        assert sidecar["crop_rect"] == {"x": 0, "y": 0, "w": 100, "h": 100}
        assert len(sidecar["grid"]) == 4
        assert sidecar["seam_width_px"] == 24
        assert sidecar["soft_edge"] is False
        assert sidecar["source_filename"] == "sample.png"
        assert sidecar["seed"] == 7
        assert sidecar["created_at"].endswith("Z")
        # Kein tile_cm/master_cm im Tiles-Sidecar.
        assert "tile_cm" not in sidecar
        assert "master_cm" not in sidecar


def test_tiles_compose_rectangular_tile_persists_correct_dimensions() -> None:
    """Rechteckige A x B-Eingangskachel (rot90=0 erzwingt sich nicht zu drehen)."""
    with _client() as client:
        params = _default_params(
            crop_w=80,
            crop_h=60,
            tile_w_px=80,
            tile_h_px=60,
            grid=[
                {"row": 0, "col": 0, "rot90": 0, "flip_x": False, "flip_y": False},
                {"row": 0, "col": 1, "rot90": 0, "flip_x": True, "flip_y": False},
                {"row": 1, "col": 0, "rot90": 0, "flip_x": False, "flip_y": True},
                {"row": 1, "col": 1, "rot90": 2, "flip_x": False, "flip_y": False},
            ],
        )
        response = _post_tiles_compose(client, params)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["tile_w_px"] == 80
        assert body["tile_h_px"] == 60
        # Komposit = 2 * 80 (W) x 2 * 60 (H)
        assert body["composite_w_px"] == 160
        assert body["composite_h_px"] == 120


def test_tiles_compose_master_get_endpoint_returns_png_bytes() -> None:
    """GET /api/v1/master/{id} (aus compose.py) liefert den Tiles-Master."""
    with _client() as client:
        response = _post_tiles_compose(client, _default_params())
        master_id = response.json()["master_id"]

        get_response = client.get(f"/api/v1/master/{master_id}")
        assert get_response.status_code == 200
        assert get_response.headers["content-type"] == "image/png"

        master_dir = masters_dir() / master_id
        assert get_response.content == (master_dir / "master.png").read_bytes()


def test_tiles_compose_master_meta_get_returns_sidecar_json() -> None:
    """GET /api/v1/master/{id}/meta (aus compose.py) liefert das Tiles-Sidecar."""
    with _client() as client:
        response = _post_tiles_compose(client, _default_params())
        master_id = response.json()["master_id"]

        meta_response = client.get(f"/api/v1/master/{master_id}/meta")
        assert meta_response.status_code == 200
        sidecar = meta_response.json()
        assert sidecar["master_id"] == master_id
        assert sidecar["composite_w_px"] == 200
        # Tiles-spezifisch: kein master_cm wie im Compose-Sidecar.
        assert "tile_w_px" in sidecar
        assert "master_cm" not in sidecar


# --- Soft-Edge / Naht-Pixel -------------------------------------------------


def test_tiles_compose_writes_grey_at_inner_seam() -> None:
    """An der inneren Naht-Linie schreibt LaMa Marker-Pixel (200)."""
    with _client() as client:
        response = _post_tiles_compose(client, _default_params())
        master_id = response.json()["master_id"]
        png_path = masters_dir() / master_id / "master.png"
        with Image.open(png_path) as img:
            arr = np.array(img)

        # Naht-Mittelpunkte: x=100 (vertikale Naht), y=100 (horizontale Naht).
        # Marker = 200 ist der einzige Wert, den die Mock-Pipeline schreibt.
        assert (arr[100, 50] == 200).all(), "Pixel auf horizontaler Naht muss Marker tragen"
        assert (arr[50, 100] == 200).all(), "Pixel auf vertikaler Naht muss Marker tragen"


def test_tiles_compose_soft_edge_blends_at_seam() -> None:
    """Soft-Edge: Naht-Pixel sind nicht hart 200, sondern geblendet."""
    with _client() as client:
        params = _default_params(soft_edge=True)
        response = _post_tiles_compose(client, params)
        assert response.status_code == 200
        master_id = response.json()["master_id"]
        png_path = masters_dir() / master_id / "master.png"
        with Image.open(png_path) as img:
            arr = np.array(img)

        # Naht-Mittelpunkt: nahe an 200, aber nicht zwingend exakt 200
        # (Soft-Edge-Maske auf seam_width=24 reicht weiter als der Marker-Bereich).
        center = arr[100, 50]
        # Pixel 30 px von der Naht entfernt (außerhalb seam_width + 3*sigma = 24+18 = 42 wäre weiter,
        # also bei y=50 ist die Naht 50 px weg -> außerhalb Korridor -> Sample-Rauschen).
        edge = arr[20, 50]
        assert (center != edge).any(), "Soft-Edge-Output zeigt Blend, nicht identische Pixel"


# --- Fehlerpfade ------------------------------------------------------------


def test_tiles_compose_with_invalid_json_in_params_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/tiles-compose",
            files={"source": ("sample.png", _sample_png_bytes(), "image/png")},
            data={"params": "not json"},
        )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "JSON" in body["detail"]


def test_tiles_compose_with_missing_grid_returns_400() -> None:
    with _client() as client:
        params = _default_params()
        del params["grid"]
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "grid" in body["detail"]


def test_tiles_compose_with_empty_grid_returns_400() -> None:
    """min_length=1 im Schema — leere Liste wirft Pydantic-ValidationError."""
    with _client() as client:
        params = _default_params(grid=[])
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "grid" in body["detail"]


def test_tiles_compose_with_negative_row_returns_400() -> None:
    """row: int = Field(..., ge=0) — negativer Index ist Schema-Verstoss."""
    with _client() as client:
        params = _default_params(
            grid=[{"row": -1, "col": 0, "rot90": 0, "flip_x": False, "flip_y": False}]
        )
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"


def test_tiles_compose_with_rot90_out_of_range_returns_400() -> None:
    """rot90: 0..3 — Wert 4 ist Schema-Verstoss."""
    with _client() as client:
        params = _default_params(
            grid=[{"row": 0, "col": 0, "rot90": 4, "flip_x": False, "flip_y": False}]
        )
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"


def test_tiles_compose_fine_angle_at_limit_45_ok() -> None:
    """Fine_angle_deg=45 liegt auf der neuen Grenze (le=45) → 200."""
    with _client() as client:
        params = _default_params(
            grid=[
                {
                    "row": 0,
                    "col": 0,
                    "rot90": 0,
                    "flip_x": False,
                    "flip_y": False,
                    "fine_angle_deg": 45.0,
                }
            ]
        )
        response = _post_tiles_compose(client, params)
    assert response.status_code == 200, response.text


def test_tiles_compose_fine_angle_over_45_returns_400() -> None:
    """Fine_angle_deg=46 verletzt le=45 → Schema-Verstoss (400)."""
    with _client() as client:
        params = _default_params(
            grid=[
                {
                    "row": 0,
                    "col": 0,
                    "rot90": 0,
                    "flip_x": False,
                    "flip_y": False,
                    "fine_angle_deg": 46.0,
                }
            ]
        )
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"


def test_tiles_compose_with_crop_out_of_bounds_returns_400() -> None:
    """Crop (x=150, w=100) in einem 200px-breiten Sample → x+w=250 > 200."""
    with _client() as client:
        params = _default_params(x=150, crop_w=100)
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "außerhalb" in body["detail"].lower()


def test_tiles_compose_exceeds_canvas_limit_returns_400() -> None:
    """5x1-Grid mit 1000-px-Tile → 5000 px Breite > MAX_CANVAS_PX (4096)."""
    with _client() as client:
        params = _default_params(
            crop_w=100,
            crop_h=100,
            tile_w_px=1000,
            tile_h_px=400,
            grid=[
                {"row": 0, "col": c, "rot90": 0, "flip_x": False, "flip_y": False} for c in range(5)
            ],
        )
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "4096" in body["detail"]


def test_tiles_compose_with_non_square_tile_and_rot90_returns_400() -> None:
    """Nicht-quadratische Kachel + rot90=1 sprengt den Slot — OffsetError → 400."""
    with _client() as client:
        params = _default_params(
            crop_w=80,
            crop_h=60,
            tile_w_px=80,
            tile_h_px=60,
            grid=[{"row": 0, "col": 0, "rot90": 1, "flip_x": False, "flip_y": False}],
        )
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "rot90" in body["detail"].lower()


def test_tiles_compose_with_seam_width_below_min_returns_400() -> None:
    """seam_width_px: 8..64 — Wert 4 ist Schema-Verstoss."""
    with _client() as client:
        params = _default_params(seam_width_px=4)
        response = _post_tiles_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "seam_width_px" in body["detail"]


# --- Filename-Sanitization --------------------------------------------------


def test_tiles_compose_strips_path_prefix_from_filename() -> None:
    """UploadFile.filename kann Pfad-Präfixe enthalten."""
    with _client() as client:
        response = _post_tiles_compose(
            client,
            _default_params(),
            filename=r"C:\fake\path\marble.jpg",
        )
        assert response.status_code == 200
        assert response.json()["source_filename"] == "marble.jpg"


# --- Compose konsumiert gebackene Zellen ------------------------


@pytest.fixture(autouse=True)
def _clean_cell_dir() -> Iterator[None]:
    """Leert das Zell-Raster-Root-Verzeichnis vor und nach jedem Test."""
    root = cells_dir()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    yield
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


def _bake_cell(client: TestClient, *, sample_seed: int = 0, seed: int = 7) -> dict:
    """Backt eine gedrehte+gezoomte 1x1-Zelle über ``POST /tiles-cell-fill``."""
    params = {
        "tile_w_px": 80,
        "tile_h_px": 80,
        "crop": {"x": 0, "y": 0, "w": 80, "h": 80},
        "cell": {
            "row": 0,
            "col": 0,
            "rot90": 0,
            "flip_x": False,
            "flip_y": False,
            "zoom": 0.8,
            "fine_angle_deg": 8.0,
        },
        "seed": seed,
    }
    response = client.post(
        "/api/v1/tiles-cell-fill",
        files={"source": ("sample.png", _sample_png_bytes(sample_seed, w=200, h=150), "image/png")},
        data={"params": json.dumps(params)},
    )
    assert response.status_code == 200, response.text
    return response.json()


def _compose_single_cell(client: TestClient, *, filled_cell_id: str | None) -> dict:
    """Komponiert ein 1x1-Grid mit gedrehter+gezoomter Zelle (keine Naht)."""
    cell: dict = {
        "row": 0,
        "col": 0,
        "rot90": 0,
        "flip_x": False,
        "flip_y": False,
        "zoom": 0.8,
        "fine_angle_deg": 8.0,
    }
    if filled_cell_id is not None:
        cell["filled_cell_id"] = filled_cell_id
    params = _default_params(crop_w=80, crop_h=80, tile_w_px=80, tile_h_px=80, grid=[cell])
    return _post_tiles_compose(client, params).json()


def _png_array(client: TestClient, url: str) -> np.ndarray:
    resp = client.get(url)
    assert resp.status_code == 200, resp.text
    return np.array(Image.open(io.BytesIO(resp.content)))


def test_compose_unbaked_cell_keeps_black_void() -> None:
    """Ohne ``filled_cell_id`` füllt Compose die Voids nicht mehr."""
    with _client() as client:
        body = _compose_single_cell(client, filled_cell_id=None)
        master = _png_array(client, body["master_url"])
        assert int(np.all(master == 0, axis=2).sum()) > 0, "erwartet schwarzen Void"


def test_compose_baked_cell_is_placed() -> None:
    """Mit ``filled_cell_id`` platziert Compose das gebackene Raster
    (kein Void) — bit-identisch zum gebackenen PNG (1x1-Grid, keine Naht).
    """
    with _client() as client:
        bake = _bake_cell(client, seed=7)
        baked_png = _png_array(client, bake["cell_url"])

        body = _compose_single_cell(client, filled_cell_id=bake["cell_id"])
        master = _png_array(client, body["master_url"])

        assert np.array_equal(master, baked_png)
        assert int(np.all(master == 0, axis=2).sum()) == 0


def test_compose_stale_filled_cell_id_returns_400() -> None:
    """Unbekannte ``filled_cell_id`` (z. B. nach Neustart) → 400, neu backen."""
    with _client() as client:
        body_resp = _post_tiles_compose(
            client,
            _default_params(
                crop_w=80,
                crop_h=80,
                tile_w_px=80,
                tile_h_px=80,
                grid=[
                    {
                        "row": 0,
                        "col": 0,
                        "zoom": 0.8,
                        "fine_angle_deg": 8.0,
                        "filled_cell_id": "0" * 32,
                    }
                ],
            ),
        )
        assert body_resp.status_code == 400, body_resp.text
        assert body_resp.json()["type"] == "/errors/invalid-request"
