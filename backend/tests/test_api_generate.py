"""End-to-End-Tests für ``POST /api/v1/generate``.

Pipeline-Split + Direct-Drop-Rückkehr: ``/generate`` ist eine reine Source → Quilt →
Output-Pipeline; die Source-Datei kommt direkt vom User (kein Composer-Master mehr). ``source_cm``
ist ein Tupel ``(width, height)``; beliebige Aspekte erlaubt.

Setup-Strategie:

* **Mini-Source** (32×32 px, deterministisches RGB-Rauschen). 32 px
  reicht, weil :func:`backend.core.quilting.quilt` mit ``patch_px=8``
  bereits ein 5×5-Patch-Raster ergibt — End-to-End < 1 s.
* **Winziges Target**: ``target_cm`` so gewählt, dass mit der
  abgeleiteten Pixel-Dichte 32 px herauskommen; ``patch_cm`` analog.
"""

from __future__ import annotations

import io
import json
import time
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import JobStatus, get_registry, reset_registry
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> None:
    reset_registry()
    yield
    reset_registry()


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


_SOURCE_PX = 32
"""Kantenlänge der Test-Source in Pixeln (32×32 RGB)."""

_SOURCE_CM = (1.0, 1.0)
"""Material-Kantenlänge der Test-Source. Ergibt mit _SOURCE_PX
eine Pixel-Dichte von ``32 px/cm`` auf beiden Achsen. Pipeline leitet
die Output-Dichte genauso ab — das macht ``target_cm`` direkt in
Pixel umrechenbar."""


def _source_png_bytes(seed: int = 0, w: int = _SOURCE_PX, h: int = _SOURCE_PX) -> bytes:
    """Deterministisches RGB-Source als PNG-Bytes (beliebiges Aspekt).

    Inhalt ist Random-Noise — für die Generate-Tests reicht es, dass
    ``quilt()`` überhaupt Patches kopieren kann.
    """
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _tiny_params(target_px: int = 32) -> dict:
    """Pipeline-Parameter, die in < 1 s durchlaufen.

    Mit ``_SOURCE_PX = 32`` und ``_SOURCE_CM = (1.0, 1.0)`` liefert die Source 32 px/cm;
    ``target_cm = target_px / 32`` ergibt direkt die Ziel-Pixel. ``patch_cm = 8/32 = 0.25`` ⇒
    ``patch_px = 8``, ``overlap_px = 2``, ``step = 6``.
    """
    px_per_cm = _SOURCE_PX / _SOURCE_CM[0]
    cm = round(target_px / px_per_cm, 4)
    return {
        "target_cm": [cm, cm],
        "source_cm": list(_SOURCE_CM),
        "seed": 7,
        "patch_cm": round(8 / px_per_cm, 4),
        "num_candidates": 5,
        "tolerance": 0.1,
    }


def _post_generate(client: TestClient, params: dict, *, source_seed: int = 0):
    return client.post(
        "/api/v1/generate",
        files={"source": ("source.png", _source_png_bytes(source_seed), "image/png")},
        data={"params": json.dumps(params)},
    )


def test_generate_returns_202_with_urls_and_finishes_to_done() -> None:
    with _client() as client:
        response = _post_generate(client, _tiny_params())
        assert response.status_code == 202
        body = response.json()
        job_id = body["job_id"]
        assert len(job_id) == 32
        assert body["preview_url"] == f"/api/v1/preview/{job_id}"
        assert body["download_url"] == f"/api/v1/download/{job_id}"
        assert body["websocket_url"] == f"/api/v1/progress/{job_id}"

        registry = get_registry()
        record = registry.get(job_id)
        assert record is not None
        assert record.future is not None

        record.future.result(timeout=10)
        assert record.status == JobStatus.DONE


def test_generate_persists_result_and_preview_files() -> None:
    with _client() as client:
        response = _post_generate(client, _tiny_params())
        job_id = response.json()["job_id"]
        registry = get_registry()
        record = registry.get(job_id)
        assert record is not None
        record.future.result(timeout=10)

        assert "result" in record.paths
        assert "preview" in record.paths
        result_path: Path = record.paths["result"]
        preview_path: Path = record.paths["preview"]
        assert result_path.is_file()
        assert preview_path.is_file()
        assert result_path.suffix == ".png"
        assert preview_path.suffix == ".jpg"

        # Result-Datei lässt sich als 32×32 PNG laden.
        with Image.open(result_path) as img:
            assert img.size == (32, 32)
        with Image.open(preview_path) as img:
            assert img.format == "JPEG"


def test_generate_finishes_in_under_one_second() -> None:
    """Mini-Source + 16×16-Target läuft in < 1 s.

    Gemessen wird die Worker-Restlaufzeit ab Erhalt des
    ``GenerateResponse``; der Worker hat seit dem ``submit`` schon
    gelaufen, daher fällt die TestClient-/Multipart-Overhead **nicht**
    in das Budget. Eine erste, leere Warm-up-Submission absorbiert
    Module-Lazy-Imports von OpenCV/scikit-image, die in einem frischen
    Test-Prozess sonst den allerersten Lauf um 100–200 ms verschieben.
    """
    perf_params = _tiny_params(target_px=16)

    with _client() as client:
        # Warm-up: einmal komplett durchlaufen lassen, damit
        # OpenCV-/scikit-image-/Pillow-Lazy-Imports im selben Prozess
        # gecachet sind.
        warm = _post_generate(client, perf_params)
        warm_id = warm.json()["job_id"]
        warm_record = get_registry().get(warm_id)
        assert warm_record is not None
        warm_record.future.result(timeout=5)

        # Messlauf.
        response = _post_generate(client, perf_params)
        job_id = response.json()["job_id"]
        record = get_registry().get(job_id)
        assert record is not None
        start = time.monotonic()
        record.future.result(timeout=5)
        duration = time.monotonic() - start
        assert duration < 1.0, f"E2E-Lauf zu langsam: {duration:.2f}s"


def test_generate_with_invalid_json_in_params_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/generate",
            files={"source": ("source.png", _source_png_bytes(), "image/png")},
            data={"params": "not json"},
        )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "JSON" in body["detail"]


def test_generate_with_invalid_params_schema_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/generate",
            files={"source": ("source.png", _source_png_bytes(), "image/png")},
            # source_cm fehlt — Pflichtfeld.
            data={"params": json.dumps({"target_cm": [0.16, 0.16]})},
        )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "source_cm" in body["detail"]


def test_generate_with_non_positive_target_cm_returns_400() -> None:
    params = _tiny_params()
    params["target_cm"] = [0.0, 0.16]
    with _client() as client:
        response = _post_generate(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "target_cm" in body["detail"]


def test_generate_accepts_non_square_source() -> None:
    """Beliebige Source-Aspekte erlaubt (kein Quadrat-Check).

    Composer und Generieren sind entkoppelt — Generieren akzeptiert
    rohe Fotos, die typischerweise rechteckig sind (60×40-cm-Fliese,
    Brett-Scan mit langem Aspekt). Der Worker leitet die Pixel-Dichte
    pro Achse aus ``source_cm`` ab.
    """
    rng = np.random.default_rng(0)
    # 64 (w) × 32 (h) Pixel-Source. Aspekt 2:1 — mit passendem source_cm.
    arr = rng.integers(0, 256, size=(32, 64, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    params = _tiny_params()
    # 64 px / 2.0 cm = 32 px/cm horizontal; 32 px / 1.0 cm = 32 px/cm
    # vertikal — beide Achsen 32 px/cm, target_cm bleibt symmetrisch.
    params["source_cm"] = [2.0, 1.0]
    with _client() as client:
        response = client.post(
            "/api/v1/generate",
            files={"source": ("source.png", buf.getvalue(), "image/png")},
            data={"params": json.dumps(params)},
        )
        assert response.status_code == 202
        job_id = response.json()["job_id"]
        record = get_registry().get(job_id)
        assert record is not None
        record.future.result(timeout=10)
        assert record.status == JobStatus.DONE


def test_generate_rejects_source_cm_below_min() -> None:
    """``source_cm < MIN_SOURCE_CM`` wird per Achse abgefangen.

    Pydantic-``Field(ge=...)`` greift bei Tupel-Komponenten nicht — der
    Endpoint-Handler validiert beide Achsen explizit.
    """
    params = _tiny_params()
    params["source_cm"] = [0.5, 1.0]  # width unter MIN_SOURCE_CM=1.0
    with _client() as client:
        response = _post_generate(client, params)
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/invalid-request"
    assert "source_cm" in body["detail"]


def test_generate_request_drops_legacy_fields() -> None:
    """``dpi``, ``compose_mode``, ``master_cm``, ``seam_width_pct`` und ``master_px`` sind aus dem
    Schema raus.

    Wenn das Schema diese Felder versehentlich wieder einsammelt, erkennen wir das hier statt erst
    beim UI-Smoke. Pydantic-Default ist ``extra='ignore'`` — d. h. die Felder werden
    stillschweigend verworfen; der Test prüft daher die ``model_fields``-Liste, nicht den
    Validator.
    """
    from backend.api.schemas.generate import GenerateRequest

    fields = set(GenerateRequest.model_fields.keys())
    assert "dpi" not in fields, "dpi gehört nicht in die Anfrage."
    assert "compose_mode" not in fields, "compose_mode-Flag durch Pipeline-Split obsolet."
    assert "master_cm" not in fields, "master_cm durch source_cm ersetzt."
    assert "seam_width_pct" not in fields, "seam_width_pct lebt nur noch in /compose."
    assert "master_px" not in fields, "master_px lebt nur noch in /compose."
    # ``source_cm`` ist das aktive Feld.
    assert "source_cm" in fields, "source_cm fehlt — Schema unvollständig."
