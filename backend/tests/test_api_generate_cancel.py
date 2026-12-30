"""Cancel-Latenz-Tests für ``POST /api/v1/generate``.

``/generate`` ist eine reine Source → Quilt → Output-Pipeline ohne LaMa-Vorbehandlung. Der
Cancel-Pfad wird in der **Quilting**-Phase getestet — das ist der teure Pipeline-Pfad mit
Poll-Punkten.

Strategie: ein größeres Target zwingt die Quilting-Phase in
messbare Wallclock-Zeit; das Cancel-Token wird via
``WebSocket {"type": "cancel"}`` gesetzt; das ``cancelled``-Event muss
nachweisbar binnen ``CANCEL_LATENCY_BUDGET_S`` (1.5 s) ankommen.
"""

from __future__ import annotations

import io
import json
import time

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import JobStatus, get_registry, reset_registry
from backend.main import create_app

_MARKER_PORT = 8000
CANCEL_LATENCY_BUDGET_S = 1.5
"""Etwas großzügiger als das 1-s-Budget — der Quilting-Lauf hat zwei Poll-Punkte pro Reihe
(Doppel-Poll-Variante); plus WebSocket-Latenz im TestClient."""


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> None:
    reset_registry()
    yield
    reset_registry()


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def _source_png_bytes() -> bytes:
    """64×64 Source als PNG-Bytes (deterministisches Rauschen)."""
    rng = np.random.default_rng(0)
    arr = rng.integers(0, 256, size=(64, 64, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _bigger_params() -> dict:
    """Target groß genug, dass Quilting mehrere Reihen produziert.

    Source ist 64×64 px bei ``source_cm=(1.0, 1.0)`` → 64 px/cm. ``target_cm=(3.7, 3.7)`` → 237×237
    px; ``patch_cm=0.156`` → ``patch_px=10``, ``overlap_px=2``, ``step=8`` → ~30 Reihen.
    """
    return {
        "target_cm": [3.7, 3.7],
        "source_cm": [1.0, 1.0],
        "seed": 7,
        "patch_cm": 0.156,
        "num_candidates": 20,
        "tolerance": 0.1,
    }


def test_cancel_message_terminates_running_job_within_budget() -> None:
    with _client() as client:
        response = client.post(
            "/api/v1/generate",
            files={"source": ("source.png", _source_png_bytes(), "image/png")},
            data={"params": json.dumps(_bigger_params())},
        )
        assert response.status_code == 202
        job_id = response.json()["job_id"]

        with client.websocket_connect(f"/api/v1/progress/{job_id}") as ws:
            # Warten auf das erste Quilting-Progress-Event, damit der
            # Cancel sicher mitten im Lauf landet (nicht während des
            # Master-Upscale oder vor Worker-Start).
            seen_quilting = False
            for _ in range(50):
                msg = ws.receive_json()
                if msg["type"] == "progress" and msg["phase"] == "quilting":
                    seen_quilting = True
                    break
                if msg["type"] in ("done", "error", "cancelled"):
                    pytest.fail(f"Job zu schnell beendet, Cancel-Pfad nicht getroffen: {msg}")
            assert seen_quilting

            cancel_send_time = time.monotonic()
            ws.send_json({"type": "cancel"})

            final_type: str | None = None
            for _ in range(200):
                msg = ws.receive_json()
                if msg["type"] in ("done", "error", "cancelled"):
                    final_type = msg["type"]
                    break
            assert final_type == "cancelled"
            latency = time.monotonic() - cancel_send_time
            assert latency < CANCEL_LATENCY_BUDGET_S, (
                f"Cancel-Latenz {latency:.2f}s überschritt Budget {CANCEL_LATENCY_BUDGET_S}s"
            )

        record = get_registry().get(job_id)
        assert record is not None
        assert record.status == JobStatus.CANCELLED
