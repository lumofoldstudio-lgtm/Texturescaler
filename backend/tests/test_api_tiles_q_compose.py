"""End-to-End-Tests für ``POST /api/v1/tiles-q-compose``.

Setup-Strategie spiegelt :mod:`backend.tests.test_api_tiles_compose`, aber **ohne LaMa-Mock** — der
Quilting-Pfad ist modell-frei. Tests laufen direkt gegen den Endpoint, mit
einem echten Quilting-Lauf auf einem kleinen Value-Noise-Sample.

* **Mini-Sample** (200x150 px, deterministisches RGB-Rauschen). Reicht
  für rechteckige Crops und verschiedene Grid-Konfigurationen.
* **Frischer Master-Dir pro Test.** ``$TEMP/texturescaler-masters`` wird vor jedem Test geleert —
  Compose-, Tiles- und Tiles-Q-Routen schreiben alle hierhin.
* **Determinismus-Test**: gleicher Seed + gleiche Eingabe = bit-
  identisches PNG (Quilting-Vertrag).

Der Test für den geteilten Master-Pool prüft, dass die GET-Endpoints
aus :mod:`backend.api.routes.compose` einen Tiles-Q-Output unverändert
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

from backend.api.workspace import masters_dir
from backend.main import create_app

_MARKER_PORT = 8000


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
    """Deterministisches Value-Noise-Sample (PNG-Bytes).

    Niederfrequenz-Patches + High-Frequency-Detail, damit der L2-Match in
    :func:`backend.core.quilting._select_patch` diskriminieren kann.
    Reines ``rng.integers(0, 256)``-Rauschen würde fast konstante
    Distances liefern.
    """
    rng = np.random.default_rng(seed)
    # Aufgerundete Coarse-Größe, damit der Kron-Tile auch bei
    # nicht-durch-8-teilbarem h oder w garantiert >= (h, w) ist; danach
    # auf (h, w) zuschneiden.
    ch = (h + 7) // 8
    cw = (w + 7) // 8
    coarse = rng.integers(40, 220, size=(ch, cw, 3), dtype=np.uint8)
    coarse = np.kron(coarse, np.ones((8, 8, 1), dtype=np.uint8))[:h, :w]
    fine = rng.integers(-20, 20, size=(h, w, 3), dtype=np.int16)
    arr = np.clip(coarse.astype(np.int16) + fine, 0, 255).astype(np.uint8)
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
    patch_px: int = 32,
    tolerance: float = 0.1,
    seed: int = 7,
) -> dict:
    """TilesQComposeRequest-Defaults — 2x2-Grid mit 100x100-Tile.

    ``patch_px=32`` passt komfortabel in den Constraint (``32 <= 100 // 2 = 50``).
    """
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
        "patch_px": patch_px,
        "tolerance": tolerance,
        "seed": seed,
    }


def _post_tiles_q_compose(
    client: TestClient,
    params: dict,
    *,
    sample_seed: int = 0,
    sample_w: int = 200,
    sample_h: int = 150,
    filename: str = "sample.png",
):
    return client.post(
        "/api/v1/tiles-q-compose",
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


def test_tiles_q_compose_returns_200_with_master_urls() -> None:
    """200-Pfad: alle Response-Felder belegt, URLs zeigen auf den Master-Pool."""
    with _client() as client:
        response = _post_tiles_q_compose(client, _default_params())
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
        assert body["patch_px"] == 32
        assert body["tolerance"] == pytest.approx(0.1)
        assert body["source_filename"] == "sample.png"
        assert body["seed"] == 7
        assert body["created_at"].endswith("Z")


def test_tiles_q_compose_passes_per_cell_zoom_and_fine_angle() -> None:
    """``zoom``/``fine_angle_deg`` werden akzeptiert und ins Sidecar durchgereicht (geteiltes
    CellTransform-Schema, Q-Route reicht sie an ``compose_grid`` weiter)."""
    with _client() as client:
        grid = [
            {
                "row": 0,
                "col": 0,
                "rot90": 0,
                "flip_x": False,
                "flip_y": False,
                "zoom": 1.5,
                "fine_angle_deg": 12.0,
            },
            {"row": 0, "col": 1, "rot90": 0, "flip_x": True, "flip_y": False},
            {"row": 1, "col": 0, "rot90": 0, "flip_x": False, "flip_y": True},
            {"row": 1, "col": 1, "rot90": 0, "flip_x": True, "flip_y": True},
        ]
        response = _post_tiles_q_compose(client, _default_params(grid=grid))
        assert response.status_code == 200, response.text
        cell = response.json()["grid"][0]
        assert cell["zoom"] == pytest.approx(1.5)
        assert cell["fine_angle_deg"] == pytest.approx(12.0)


def test_tiles_q_compose_persists_png_and_sidecar_in_master_dir() -> None:
    """Sidecar enthält alle erwarteten Felder, PNG hat Komposit-Maße."""
    with _client() as client:
        response = _post_tiles_q_compose(client, _default_params())
        master_id = response.json()["master_id"]

        master_dir = masters_dir() / master_id
        png_path = master_dir / "master.png"
        json_path = master_dir / "master.json"

        assert png_path.is_file()
        assert json_path.is_file()

        with Image.open(png_path) as img:
            assert img.size == (200, 200)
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
        assert sidecar["patch_px"] == 32
        assert sidecar["tolerance"] == pytest.approx(0.1)
        assert sidecar["source_filename"] == "sample.png"
        assert sidecar["seed"] == 7
        assert sidecar["created_at"].endswith("Z")
        # Tiles-Q-Sidecar unterscheidet sich strukturell vom Sidecar — kein soft_edge, dafür
        # patch_px + tolerance.
        assert "soft_edge" not in sidecar
        assert "tile_cm" not in sidecar
        assert "master_cm" not in sidecar


def test_tiles_q_compose_rectangular_tile_persists_correct_dimensions() -> None:
    """Rechteckige A x B-Eingangskachel — Komposit-Maße stimmen."""
    with _client() as client:
        params = _default_params(
            crop_w=80,
            crop_h=60,
            tile_w_px=80,
            tile_h_px=60,
            patch_px=24,  # <= min(80, 60) // 2 = 30 OK
        )
        response = _post_tiles_q_compose(client, params)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["tile_w_px"] == 80
        assert body["tile_h_px"] == 60
        assert body["composite_w_px"] == 160
        assert body["composite_h_px"] == 120


def test_tiles_q_compose_master_get_endpoint_returns_png_bytes() -> None:
    """GET /api/v1/master/{id} (aus compose.py) liefert den Tiles-Q-Master."""
    with _client() as client:
        response = _post_tiles_q_compose(client, _default_params())
        master_id = response.json()["master_id"]

        get_response = client.get(f"/api/v1/master/{master_id}")
        assert get_response.status_code == 200
        assert get_response.headers["content-type"] == "image/png"

        master_dir = masters_dir() / master_id
        assert get_response.content == (master_dir / "master.png").read_bytes()


def test_tiles_q_compose_master_meta_get_returns_sidecar_json() -> None:
    """GET /api/v1/master/{id}/meta (aus compose.py) liefert das Tiles-Q-Sidecar."""
    with _client() as client:
        response = _post_tiles_q_compose(client, _default_params())
        master_id = response.json()["master_id"]

        meta_response = client.get(f"/api/v1/master/{master_id}/meta")
        assert meta_response.status_code == 200
        sidecar = meta_response.json()
        assert sidecar["master_id"] == master_id
        assert sidecar["composite_w_px"] == 200
        assert "patch_px" in sidecar
        assert "tolerance" in sidecar
        assert "soft_edge" not in sidecar


# --- Determinismus ----------------------------------------------------------


def test_tiles_q_compose_same_seed_yields_identical_png() -> None:
    """Determinismus-Vertrag."""
    params = _default_params()
    with _client() as client:
        resp_a = _post_tiles_q_compose(client, params)
        master_a = resp_a.json()["master_id"]
        png_a = (masters_dir() / master_a / "master.png").read_bytes()

        resp_b = _post_tiles_q_compose(client, params)
        master_b = resp_b.json()["master_id"]
        png_b = (masters_dir() / master_b / "master.png").read_bytes()

        # PNG-Bytes müssen identisch sein — gleicher Inhalt, gleicher
        # PIL-Encoder, gleicher Header (PIL setzt nur Zeitstempel-freie
        # Felder, IDAT-Bytes hängen am Pixel-Inhalt).
        assert png_a == png_b


def test_tiles_q_compose_different_seed_produces_different_png() -> None:
    """Verschiedene Seeds → unterschiedliches Output-PNG (Sanity)."""
    with _client() as client:
        resp_a = _post_tiles_q_compose(client, _default_params(seed=1))
        resp_b = _post_tiles_q_compose(client, _default_params(seed=2))
        master_a = resp_a.json()["master_id"]
        master_b = resp_b.json()["master_id"]
        png_a = (masters_dir() / master_a / "master.png").read_bytes()
        png_b = (masters_dir() / master_b / "master.png").read_bytes()
        assert png_a != png_b


# --- Fehlerpfade ------------------------------------------------------------


def test_tiles_q_compose_with_invalid_json_in_params_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/tiles-q-compose",
            files={"source": ("sample.png", _sample_png_bytes(), "image/png")},
            data={"params": "not json"},
        )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "JSON" in body["detail"]


def test_tiles_q_compose_with_missing_patch_px_returns_400() -> None:
    """``patch_px`` ist required — Fehlen ist Schema-Verstoss."""
    with _client() as client:
        params = _default_params()
        del params["patch_px"]
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "patch_px" in body["detail"]


def test_tiles_q_compose_with_empty_grid_returns_400() -> None:
    with _client() as client:
        params = _default_params(grid=[])
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "grid" in body["detail"]


def test_tiles_q_compose_with_crop_out_of_bounds_returns_400() -> None:
    """Crop (x=150, w=100) in einem 200px-breiten Sample → x+w=250 > 200."""
    with _client() as client:
        params = _default_params(x=150, crop_w=100)
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "außerhalb" in body["detail"].lower()


def test_tiles_q_compose_patch_too_large_returns_400() -> None:
    """``patch_px > min(tile_*) // 2`` → 400 mit klarer Message."""
    with _client() as client:
        # tile=100, patch=60 → 60 > 100//2=50 → 400.
        params = _default_params(patch_px=60)
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "patch_px" in body["detail"].lower()


def test_tiles_q_compose_patch_below_min_returns_400() -> None:
    """``patch_px < MIN_PATCH_PX = 16`` → Schema-Verstoss."""
    with _client() as client:
        params = _default_params(patch_px=8)
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "patch_px" in body["detail"]


def test_tiles_q_compose_tolerance_out_of_range_returns_400() -> None:
    """``tolerance > 1.0`` ist Schema-Verstoss (Range 0..1)."""
    with _client() as client:
        params = _default_params(tolerance=2.5)
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "tolerance" in body["detail"]


def test_tiles_q_compose_exceeds_composite_limit_returns_400() -> None:
    """Komposit > ``MAX_COMPOSITE_PX`` (4096) → 400 (OffsetError)."""
    with _client() as client:
        # 5x1-Grid mit 1000-px-Tile → 5000 > 4096.
        params = _default_params(
            crop_w=100,
            crop_h=100,
            tile_w_px=1000,
            tile_h_px=400,
            patch_px=128,
            grid=[
                {"row": 0, "col": c, "rot90": 0, "flip_x": False, "flip_y": False} for c in range(5)
            ],
        )
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "4096" in body["detail"]


def test_tiles_q_compose_with_non_square_tile_and_rot90_returns_400() -> None:
    """Nicht-quadratische Kachel + rot90=1 sprengt den Slot — OffsetError → 400."""
    with _client() as client:
        params = _default_params(
            crop_w=80,
            crop_h=60,
            tile_w_px=80,
            tile_h_px=60,
            patch_px=24,
            grid=[{"row": 0, "col": 0, "rot90": 1, "flip_x": False, "flip_y": False}],
        )
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "rot90" in body["detail"].lower()


def test_tiles_q_compose_with_seam_width_below_min_returns_400() -> None:
    """``seam_width_px: 8..64`` — Wert 4 ist Schema-Verstoss."""
    with _client() as client:
        params = _default_params(seam_width_px=4)
        response = _post_tiles_q_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "seam_width_px" in body["detail"]


# --- Filename-Sanitization --------------------------------------------------


def test_tiles_q_compose_strips_path_prefix_from_filename() -> None:
    """``UploadFile.filename`` kann Pfad-Präfixe enthalten."""
    with _client() as client:
        response = _post_tiles_q_compose(
            client,
            _default_params(),
            filename=r"C:\fake\path\marble.jpg",
        )
        assert response.status_code == 200
        assert response.json()["source_filename"] == "marble.jpg"
