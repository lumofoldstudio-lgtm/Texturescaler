"""End-to-End-Tests für ``POST /api/v1/tiles-q-cell-fill``.

Q-Pendant zu :mod:`backend.tests.test_api_tiles_cell_fill`. Der Per-Zellen-Void-Fill ist
modus-agnostisch (geteilter :func:`backend.api.routes.tiles.run_tiles_cell_fill`) — die Q-Route ist
eine dünne Hülle, die ins **geteilte** Cell-Pool schreibt und auf den geteilten GET
``/api/v1/tiles-cell/{id}`` zeigt. Zusätzlich geprüft: der ``tiles-q-compose``-Lauf platziert ein
gebackenes Raster über ``filled_cell_id``.

Der Zell-Pool ``$TEMP/texturescaler-cells`` und das Master-Root werden vor und
nach jedem Test geleert.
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

from backend.api.workspace import cells_dir, masters_dir
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _clean_pools() -> Iterator[None]:
    """Leert Cell-Pool + Master-Root vor und nach jedem Test."""
    roots = [
        cells_dir(),
        masters_dir(),
    ]
    for root in roots:
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)
    yield
    for root in roots:
        if root.exists():
            shutil.rmtree(root, ignore_errors=True)


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def _sample_png_bytes(seed: int = 0, *, w: int = 200, h: int = 150) -> bytes:
    """Deterministisches RGB-Sample mit Struktur (Gradient, Boden 20)."""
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
    crop_w: int = 80,
    crop_h: int = 80,
    tile_w_px: int = 80,
    tile_h_px: int = 80,
    cell: dict | None = None,
    seed: int = 7,
) -> dict:
    """TilesQCellFillRequest-Defaults — eine gedrehte+gezoomte Zelle."""
    if cell is None:
        cell = {
            "row": 1,
            "col": 1,
            "rot90": 0,
            "flip_x": False,
            "flip_y": False,
            "zoom": 0.8,
            "fine_angle_deg": 8.0,
        }
    return {
        "tile_w_px": tile_w_px,
        "tile_h_px": tile_h_px,
        "crop": {"x": 0, "y": 0, "w": crop_w, "h": crop_h},
        "cell": cell,
        "seed": seed,
    }


def _post_cell_fill(client: TestClient, params: dict, *, filename: str = "sample.png"):
    return client.post(
        "/api/v1/tiles-q-cell-fill",
        files={"source": (filename, _sample_png_bytes(0), "image/png")},
        data={"params": json.dumps(params)},
    )


def _compose_params(grid: list[dict], *, tile: int = 80, patch_px: int = 24) -> dict:
    return {
        "tile_w_px": tile,
        "tile_h_px": tile,
        "crop": {"x": 0, "y": 0, "w": tile, "h": tile},
        "grid": grid,
        "seam_width_px": 16,
        "patch_px": patch_px,
        "tolerance": 0.1,
        "seed": 7,
    }


def _post_compose(client: TestClient, params: dict):
    return client.post(
        "/api/v1/tiles-q-compose",
        files={"source": ("sample.png", _sample_png_bytes(0), "image/png")},
        data={"params": json.dumps(params)},
    )


# --- Happy Path -------------------------------------------------------------


def test_q_cell_fill_returns_200_with_shared_cell_url() -> None:
    """200-Pfad: ``cell_url`` zeigt auf den geteilten Cell-Pool-GET."""
    with _client() as client:
        response = _post_cell_fill(client, _cell_params())
        assert response.status_code == 200, response.text
        body = response.json()
        cell_id = body["cell_id"]
        assert len(cell_id) == 32
        assert body["cell_url"] == f"/api/v1/tiles-cell/{cell_id}"
        assert body["tile_w_px"] == 80
        assert body["cell"]["row"] == 1
        assert body["cell"]["zoom"] == 0.8
        assert body["cell"]["fine_angle_deg"] == 8.0
        assert body["seed"] == 7
        assert body["created_at"].endswith("Z")


def test_q_cell_fill_persists_and_shared_get_serves_it() -> None:
    """Gebackenes Q-Raster ist über den geteilten GET abrufbar + Void gefüllt."""
    with _client() as client:
        body = _post_cell_fill(client, _cell_params()).json()
        cell_id = body["cell_id"]

        get_response = client.get(f"/api/v1/tiles-cell/{cell_id}")
        assert get_response.status_code == 200
        assert get_response.headers["content-type"] == "image/png"

        with Image.open(io.BytesIO(get_response.content)) as img:
            assert img.size == (80, 80)
            arr = np.asarray(img.convert("RGB"))
        # Quilting-Void-Fill: keine reinen (0,0,0)-Voids mehr (Sample-Boden=20).
        assert not (arr == 0).all(axis=-1).any(), "gebackenes Raster dürfte keinen Void haben"


def test_q_cell_fill_deterministic_same_seed() -> None:
    """Gleicher Seed + gleiche Zelle → identisches Raster (Determinismus)."""
    with _client() as client:
        a = _post_cell_fill(client, _cell_params(seed=3)).json()["cell_id"]
        b = _post_cell_fill(client, _cell_params(seed=3)).json()["cell_id"]
        bytes_a = client.get(f"/api/v1/tiles-cell/{a}").content
        bytes_b = client.get(f"/api/v1/tiles-cell/{b}").content
        assert bytes_a == bytes_b


def test_q_compose_places_baked_cell_via_filled_cell_id() -> None:
    """``tiles-q-compose`` platziert das gebackene Raster (filled_cell_id).

    Ohne ``filled_cell_id`` behält die fein-gedrehte Ecken-Zelle ihre
    schwarzen Voids; mit gesetzter ``filled_cell_id`` werden sie durch das
    gebackene Quilting-Raster ersetzt → das Komposit hat keine reinen
    (0,0,0)-Voids mehr in diesem Slot.
    """
    with _client() as client:
        rotated = {
            "row": 1,
            "col": 1,
            "rot90": 0,
            "flip_x": False,
            "flip_y": False,
            "zoom": 1.0,
            "fine_angle_deg": 20.0,
        }
        base_grid = [
            {"row": 0, "col": 0, "rot90": 0, "flip_x": False, "flip_y": False},
            {"row": 0, "col": 1, "rot90": 0, "flip_x": True, "flip_y": False},
            {"row": 1, "col": 0, "rot90": 0, "flip_x": False, "flip_y": True},
            rotated,
        ]

        # 1) Ohne Bake: die gedrehte Slot-Ecke hat schwarze Voids.
        unfilled = _post_compose(client, _compose_params(base_grid))
        assert unfilled.status_code == 200, unfilled.text
        master_unfilled = client.get(unfilled.json()["master_url"]).content
        arr_unfilled = np.asarray(Image.open(io.BytesIO(master_unfilled)).convert("RGB"))
        slot = arr_unfilled[80:160, 80:160]
        assert (slot == 0).all(axis=-1).any(), "erwartet schwarze Voids ohne Bake"

        # 2) Zelle backen, filled_cell_id setzen, neu komponieren.
        bake = _post_cell_fill(client, _cell_params(cell=rotated, seed=7)).json()
        filled_grid = [dict(c) for c in base_grid[:3]] + [
            {**rotated, "filled_cell_id": bake["cell_id"]}
        ]
        filled = _post_compose(client, _compose_params(filled_grid))
        assert filled.status_code == 200, filled.text
        master_filled = client.get(filled.json()["master_url"]).content
        arr_filled = np.asarray(Image.open(io.BytesIO(master_filled)).convert("RGB"))
        slot_filled = arr_filled[80:160, 80:160]
        assert not (slot_filled == 0).all(axis=-1).any(), "Bake müsste Voids füllen"


# --- Fehlerpfade ------------------------------------------------------------


def test_q_compose_unknown_filled_cell_id_returns_400() -> None:
    """Stale/unbekannte ``filled_cell_id`` → 400 (Client soll neu backen)."""
    with _client() as client:
        grid = [
            {
                "row": 0,
                "col": 0,
                "rot90": 0,
                "flip_x": False,
                "flip_y": False,
                "fine_angle_deg": 15.0,
                "filled_cell_id": "0" * 32,
            },
        ]
        response = _post_compose(client, _compose_params(grid))
        assert response.status_code == 400
        assert "filled_cell_id" in response.json()["detail"]


def test_q_cell_fill_crop_out_of_bounds_returns_400() -> None:
    """Crop außerhalb des Samples → 400."""
    with _client() as client:
        params = _cell_params(crop_w=400, crop_h=400, tile_w_px=400, tile_h_px=400)
        response = _post_cell_fill(client, params)
        assert response.status_code == 400


def test_q_cell_fill_invalid_zoom_returns_400() -> None:
    """Zoom außerhalb der Bounds → 400 (geteiltes CellTransform-Schema)."""
    with _client() as client:
        cell = {"row": 0, "col": 0, "rot90": 0, "flip_x": False, "flip_y": False, "zoom": 99.0}
        response = _post_cell_fill(client, _cell_params(cell=cell))
        assert response.status_code == 400
