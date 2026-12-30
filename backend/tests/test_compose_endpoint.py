"""End-to-End-Tests für ``POST /api/v1/compose``.

Setup-Strategie spiegelt :mod:`backend.tests.test_api_generate`:

* **Mock-LaMa-Pipeline.** :class:`_FakeLamaSession` schreibt im
  Masken-Bereich konstantes Grau (Wert ``128``) und vermeidet damit
  einen 200-MB-ONNX-Download im Test. Der Mock ist deterministisch:
  identisches Input liefert identische Master-Bytes.
* **Mini-Sample** (64×64 px, deterministisches RGB-Rauschen). Reicht
  für einen quadratischen Crop ab ``size >= 16``;
  :func:`backend.core.seamless_offset.generate_seamless_tile` resampled
  ohnehin intern auf 512×512.
* **Frischer Master-Dir pro Test.** ``$TEMP/texturescaler-masters``
  wird vor jedem Test geleert, sodass ID-Kollisionen oder Reste eines
  frühen Test-Runs nichts verfälschen.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
from collections.abc import Iterator

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.lama import set_lama_factory
from backend.api.workspace import masters_dir
from backend.main import create_app

_MARKER_PORT = 8000


class _FakeLamaSession:
    """Mock-Pipeline: schreibt im Maskenbereich konstantes Grau.

    Spiegelt :class:`backend.tests.test_api_generate._FakeLamaSession`.
    """

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        out = image.copy()
        out[mask == 255] = 128
        return out


@pytest.fixture(autouse=True)
def _fake_lama() -> Iterator[None]:
    set_lama_factory(lambda: _FakeLamaSession())
    yield
    set_lama_factory(None)


@pytest.fixture(autouse=True)
def _clean_master_dir() -> Iterator[None]:
    """Leert das Master-Root-Verzeichnis vor und nach jedem Test."""
    root = masters_dir()
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)
    yield
    if root.exists():
        shutil.rmtree(root, ignore_errors=True)


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def _sample_png_bytes(seed: int = 0, size: int = 64) -> bytes:
    """Deterministisches RGB-Sample als PNG-Bytes."""
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _default_params(*, x: int = 0, y: int = 0, size: int = 32, master_cm: float = 10.0) -> dict:
    """ComposeRequest-Defaults — quadratischer 32px-Crop in einem 64px-Sample."""
    return {
        "crop": {"x": x, "y": y, "size": size},
        "master_cm": master_cm,
        "seed": 7,
    }


def _post_compose(
    client: TestClient,
    params: dict,
    *,
    sample_seed: int = 0,
    sample_size: int = 64,
    filename: str = "sample.png",
):
    return client.post(
        "/api/v1/compose",
        files={"source": (filename, _sample_png_bytes(sample_seed, sample_size), "image/png")},
        data={"params": json.dumps(params)},
    )


# --- Happy Path ------------------------------------------------------------


def test_compose_returns_200_with_master_urls() -> None:
    with _client() as client:
        response = _post_compose(client, _default_params())
        assert response.status_code == 200
        body = response.json()
        master_id = body["master_id"]
        assert len(master_id) == 32
        assert body["master_url"] == f"/api/v1/master/{master_id}"
        assert body["master_meta_url"] == f"/api/v1/master/{master_id}/meta"
        assert body["master_cm"] == 10.0
        assert body["master_size_px"] == 32
        assert body["crop_rect"] == {"x": 0, "y": 0, "size": 32}
        assert body["source_filename"] == "sample.png"
        assert body["seed"] == 7
        # Default-Pfad: pct=8 % → effective_px = round(0.08 * 512) = 41 für beide Achsen.
        assert body["seam_width_pct"] == pytest.approx(0.08)
        assert body["seam_width_px_x"] == 41
        assert body["seam_width_px_y"] == 41
        assert body["created_at"].endswith("Z")


def test_compose_persists_png_and_sidecar_in_master_dir() -> None:
    with _client() as client:
        response = _post_compose(client, _default_params())
        master_id = response.json()["master_id"]

        master_dir = masters_dir() / master_id
        png_path = master_dir / "master.png"
        json_path = master_dir / "master.json"

        assert png_path.is_file()
        assert json_path.is_file()

        with Image.open(png_path) as img:
            assert img.size == (32, 32)
            assert img.mode == "RGB"

        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
        assert sidecar["master_id"] == master_id
        assert sidecar["master_cm"] == 10.0
        assert sidecar["master_size_px"] == 32
        assert sidecar["crop_rect"] == {"x": 0, "y": 0, "size": 32}


def test_compose_master_get_endpoint_returns_png_bytes() -> None:
    with _client() as client:
        response = _post_compose(client, _default_params())
        master_id = response.json()["master_id"]

        get_response = client.get(f"/api/v1/master/{master_id}")
        assert get_response.status_code == 200
        assert get_response.headers["content-type"] == "image/png"

        master_dir = masters_dir() / master_id
        assert get_response.content == (master_dir / "master.png").read_bytes()


def test_compose_master_meta_get_returns_sidecar_json() -> None:
    with _client() as client:
        response = _post_compose(client, _default_params())
        master_id = response.json()["master_id"]

        meta_response = client.get(f"/api/v1/master/{master_id}/meta")
        assert meta_response.status_code == 200
        sidecar = meta_response.json()
        assert sidecar["master_id"] == master_id


# --- Master-Upscale Schritt 1 ----------------------------------------------


def test_compose_master_size_matches_crop_size_when_larger_than_512() -> None:
    """Master-Upscale Schritt 1: ``crop.size > 512`` → Master persistiert in ``crop.size`` Pixeln
    (Sample-Pixel-Dichte bleibt erhalten).
    """
    with _client() as client:
        params = _default_params(size=1024)
        response = _post_compose(client, params, sample_size=1024)
        assert response.status_code == 200
        body = response.json()
        assert body["master_size_px"] == 1024

        master_id = body["master_id"]
        png_path = masters_dir() / master_id / "master.png"
        with Image.open(png_path) as img:
            assert img.size == (1024, 1024)


def test_compose_master_size_matches_crop_size_when_smaller_than_512() -> None:
    """Master-Upscale Schritt 1: ``crop.size < 512`` → Master wird auf
    ``crop.size`` herunterskaliert (Sample-Pixel-Dichte bleibt erhalten).
    """
    with _client() as client:
        # 64-Sample, 16-Crop — Master persistiert in 16 px.
        params = _default_params(size=16)
        response = _post_compose(client, params)
        assert response.status_code == 200
        assert response.json()["master_size_px"] == 16

        master_id = response.json()["master_id"]
        png_path = masters_dir() / master_id / "master.png"
        with Image.open(png_path) as img:
            assert img.size == (16, 16)


# --- Determinismus ---------------------------------------------------------


def test_compose_is_deterministic_for_identical_inputs() -> None:
    """Hash-Check: gleiches Sample + gleiches Crop + gleicher Seed →
    bit-identische Master-Bytes.

    Hash-Check auf bit-identische Master bei identischem Crop+Seed``. Der Mock-LaMa ist
    deterministisch, der Roundtrip darf keine Float-Drift einbauen.
    """
    with _client() as client:
        params = _default_params()
        r1 = _post_compose(client, params)
        r2 = _post_compose(client, params)

        id1 = r1.json()["master_id"]
        id2 = r2.json()["master_id"]
        assert id1 != id2  # UUID4 — IDs unterscheiden sich pro Aufruf.

        root = masters_dir()
        bytes1 = (root / id1 / "master.png").read_bytes()
        bytes2 = (root / id2 / "master.png").read_bytes()
        assert hashlib.sha256(bytes1).hexdigest() == hashlib.sha256(bytes2).hexdigest()


# --- Fehlerpfade -----------------------------------------------------------


def test_compose_with_invalid_json_in_params_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/compose",
            files={"source": ("sample.png", _sample_png_bytes(), "image/png")},
            data={"params": "not json"},
        )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "JSON" in body["detail"]


def test_compose_with_missing_crop_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/compose",
            files={"source": ("sample.png", _sample_png_bytes(), "image/png")},
            data={"params": json.dumps({"master_cm": 10.0})},
        )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "crop" in body["detail"]


def test_compose_with_crop_out_of_bounds_returns_400() -> None:
    """Crop ``(x=50, y=0, size=32)`` in einem 64px-Sample → ``x + size = 82 > 64``."""
    with _client() as client:
        params = _default_params(x=50, size=32)
        response = _post_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "außerhalb" in body["detail"].lower()


def test_compose_with_master_cm_below_min_returns_400() -> None:
    with _client() as client:
        params = _default_params(master_cm=0.5)
        response = _post_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "master_cm" in body["detail"]


def test_compose_with_crop_size_below_min_returns_400() -> None:
    with _client() as client:
        params = _default_params(size=8)
        response = _post_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"


def test_get_master_with_invalid_id_returns_400() -> None:
    with _client() as client:
        response = client.get("/api/v1/master/not-a-uuid")
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-master-id"


def test_get_master_with_unknown_id_returns_404() -> None:
    with _client() as client:
        # Wohlgeformte aber unbekannte ID.
        response = client.get("/api/v1/master/" + "0" * 32)
    assert response.status_code == 404
    body = response.json()
    assert body["type"] == "/errors/master-not-found"


def test_get_master_meta_with_invalid_id_returns_400() -> None:
    with _client() as client:
        response = client.get("/api/v1/master/../etc-passwd/meta")
    # FastAPI-Router matcht den verschachtelten Pfad nicht auf den
    # ``master_id``-Route-Slot, daher 404 vom Router selbst — der
    # Path-Traversal-Schutz wirkt strukturell, nicht erst durch die
    # ID-Validierung. Beide Codes sind akzeptabel; wichtig ist, dass
    # der Server keine Datei außerhalb des Master-Dirs liest.
    assert response.status_code in (400, 404)


# --- Filename-Sanitization -------------------------------------------------


# --- Seam_width_px_x/y-Override -----------------------------------


def test_compose_uses_seam_width_px_override_when_both_set() -> None:
    """X/Y-Pixel-Paar im Request landet 1:1 im Response und in der Sidecar."""
    with _client() as client:
        params = _default_params()
        params["seam_width_px_x"] = 30
        params["seam_width_px_y"] = 70
        response = _post_compose(client, params)
        assert response.status_code == 200
        body = response.json()
        assert body["seam_width_px_x"] == 30
        assert body["seam_width_px_y"] == 70
        # Effektives pct = round((30 + 70) / 2) / 512 = 50 / 512.
        assert body["seam_width_pct"] == pytest.approx(50 / 512)

        master_id = body["master_id"]
        json_path = masters_dir() / master_id / "master.json"
        sidecar = json.loads(json_path.read_text(encoding="utf-8"))
        assert sidecar["seam_width_px_x"] == 30
        assert sidecar["seam_width_px_y"] == 70


def test_compose_rejects_only_one_seam_width_px_axis() -> None:
    """Nur X oder nur Y gesetzt verletzt den ``_check_seam_width_px_pair``-Validator."""
    with _client() as client:
        params = _default_params()
        params["seam_width_px_x"] = 30
        # seam_width_px_y bewusst weggelassen
        response = _post_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "seam_width_px" in body["detail"]


def test_compose_rejects_seam_width_px_out_of_range() -> None:
    with _client() as client:
        params = _default_params()
        params["seam_width_px_x"] = 5  # unter MIN_SEAM_WIDTH_PX (8)
        params["seam_width_px_y"] = 30
        response = _post_compose(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"


def test_compose_default_path_without_px_uses_pct() -> None:
    """Ohne X/Y-Pixel-Felder läuft die Pipeline weiter über den pct-Pfad."""
    with _client() as client:
        params = _default_params()
        params["seam_width_pct"] = 0.12
        response = _post_compose(client, params)
        assert response.status_code == 200
        body = response.json()
        # 0.12 * 512 = 61.44 → round → 61
        assert body["seam_width_pct"] == pytest.approx(0.12)
        assert body["seam_width_px_x"] == 61
        assert body["seam_width_px_y"] == 61


def test_compose_strips_path_prefix_from_filename() -> None:
    """``UploadFile.filename`` kann Pfad-Präfixe enthalten (Edge-Browser)."""
    with _client() as client:
        response = _post_compose(
            client,
            _default_params(),
            filename=r"C:\fake\path\marble.jpg",
        )
        assert response.status_code == 200
        assert response.json()["source_filename"] == "marble.jpg"


# Hinweis: Leerer Multipart-``filename`` wird bereits von Starlettes
# Form-Parser mit 422 abgewiesen, bevor unser Handler greift — der
# ``_sanitize_filename``-Fallback ist trotzdem als Defensive im Code
# (z. B. wenn ``UploadFile.filename`` per direktem Aufruf ohne HTTP
# ``None`` ist). Pfad-Präfix-Stripping ist via
# :func:`test_compose_strips_path_prefix_from_filename` abgedeckt.
