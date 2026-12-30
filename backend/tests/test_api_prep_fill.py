"""End-to-End-Tests für ``POST /api/v1/prep-fill``.

``/prep-fill`` ist der **Job-basierte** Füll-Render mit echtem Fortschritt
(WebSocket ``/progress/{job_id}``) — das Gegenstück zum synchronen ``/prep``,
das keinen Fortschritt meldete. Gedacht für das langlaufende
``fill_voids='quilting'`` der Bibliotheks-Prep-Zone („Lücken füllen (Q)").

Setup spiegelt :mod:`backend.tests.test_api_generate`: Mini-Source + winziges
Ziel, damit der Worker in < 1 s durchläuft. Die Quelle ist Value-Noise (genug
Variation, damit das Quilting-L2-Match diskriminiert).
"""

from __future__ import annotations

import io
import json

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

import backend.api.routes.prep as prep_module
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


def _source_png_bytes(seed: int = 0, w: int = 200, h: int = 200) -> bytes:
    """Value-Noise-RGB als PNG-Bytes (genug Struktur fürs Quilting-Match)."""
    rng = np.random.default_rng(seed)
    coarse = rng.integers(40, 220, size=(h // 8, w // 8, 3), dtype=np.uint8)
    coarse = np.kron(coarse, np.ones((8, 8, 1), dtype=np.uint8))[:h, :w]
    fine = rng.integers(-20, 20, size=(h, w, 3), dtype=np.int16)
    arr = np.clip(coarse.astype(np.int16) + fine, 0, 255).astype(np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _quilting_params() -> dict:
    """PrepOperations mit echter Rotation + Quilting-Füller (Voids zu füllen)."""
    return {
        "rotate_deg": 8.0,
        "fill_voids": "quilting",
        "rotate_quarter": 0,
        "flip_h": False,
        "flip_v": False,
        "crop": None,
    }


def _post_prep_fill(client: TestClient, params: dict, *, source_seed: int = 0):
    return client.post(
        "/api/v1/prep-fill",
        files={"source": ("source.png", _source_png_bytes(source_seed), "image/png")},
        data={"params": json.dumps(params)},
    )


def test_prep_fill_returns_202_with_urls_and_finishes_to_done() -> None:
    with _client() as client:
        response = _post_prep_fill(client, _quilting_params())
        assert response.status_code == 202
        body = response.json()
        job_id = body["job_id"]
        assert len(job_id) == 32
        assert body["preview_url"] == f"/api/v1/preview/{job_id}"
        assert body["download_url"] == f"/api/v1/download/{job_id}"
        assert body["websocket_url"] == f"/api/v1/progress/{job_id}"

        record = get_registry().get(job_id)
        assert record is not None
        record.future.result(timeout=20)
        assert record.status == JobStatus.DONE


def test_prep_fill_persists_result_and_preview_files() -> None:
    with _client() as client:
        response = _post_prep_fill(client, _quilting_params())
        job_id = response.json()["job_id"]
        record = get_registry().get(job_id)
        assert record is not None
        record.future.result(timeout=20)

        assert "result" in record.paths
        assert "preview" in record.paths
        result_path = record.paths["result"]
        preview_path = record.paths["preview"]
        assert result_path.is_file() and result_path.suffix == ".png"
        assert preview_path.is_file() and preview_path.suffix == ".jpg"
        with Image.open(result_path) as img:
            assert img.format == "PNG"
        with Image.open(preview_path) as img:
            assert img.format == "JPEG"


def test_prep_fill_emits_quilting_progress_monotonic(monkeypatch) -> None:
    """Echter Fortschritt: der Worker meldet ``(current, total)`` mit Phase
    ``quilting-fill``, ``current`` monoton 1..total, ``total`` konstant > 0.

    Deterministisch über einen ``emit_progress``-Spy (unabhängig vom WS-
    Timing eines Late-Subscribers).
    """
    seen: list[tuple[int, int, str]] = []
    real_emit = prep_module.emit_progress

    def _spy(progress_cb, current, total, phase):  # type: ignore[no-untyped-def]
        seen.append((current, total, phase))
        real_emit(progress_cb, current, total, phase)

    monkeypatch.setattr(prep_module, "emit_progress", _spy)

    with _client() as client:
        response = _post_prep_fill(client, _quilting_params())
        job_id = response.json()["job_id"]
        record = get_registry().get(job_id)
        assert record is not None
        record.future.result(timeout=20)
        assert record.status == JobStatus.DONE

    assert seen, "kein Fortschritt gemeldet"
    assert all(phase == "quilting-fill" for _c, _t, phase in seen)
    totals = {t for _c, t, _p in seen}
    assert len(totals) == 1, f"total inkonsistent: {totals}"
    total = next(iter(totals))
    assert total > 0
    currents = [c for c, _t, _p in seen]
    assert currents == list(range(1, total + 1)), "current nicht monoton 1..total"


def test_prep_fill_ws_streams_terminal_done() -> None:
    """Der WebSocket liefert (mindestens als Late-Subscriber) das terminale
    ``done``-Frame; etwaige Progress-Frames tragen Phase ``quilting-fill``.
    """
    with _client() as client:
        response = _post_prep_fill(client, _quilting_params())
        job_id = response.json()["job_id"]
        frames: list[dict] = []
        with client.websocket_connect(f"/api/v1/progress/{job_id}") as ws:
            while True:
                frame = ws.receive_json()
                frames.append(frame)
                if frame["type"] in ("done", "error", "cancelled"):
                    break

    assert frames[-1]["type"] == "done"
    assert frames[-1]["result_url"] == f"/api/v1/download/{job_id}"
    for frame in frames:
        if frame["type"] == "progress":
            assert frame["phase"] == "quilting-fill"


def test_prep_fill_invalid_json_in_params_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/prep-fill",
            files={"source": ("source.png", _source_png_bytes(), "image/png")},
            data={"params": "not json"},
        )
        assert response.status_code == 400


def test_prep_fill_missing_source_returns_400() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/prep-fill",
            data={"params": json.dumps(_quilting_params())},
        )
        assert response.status_code == 400
