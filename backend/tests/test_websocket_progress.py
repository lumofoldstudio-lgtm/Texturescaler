"""WebSocket-Roundtrip-Tests für ``/api/v1/progress/{job_id}``.

Nutzt :class:`fastapi.testclient.TestClient` mit Context-Manager — der
Lifespan-Start- und -Stop-Pfad wird mitgetestet (Registry-Init,
Reaper-Task-Start/-Cancel). Pro Test wird die Registry per
``reset_registry`` zurückgesetzt; die TestClient-Lifespan ruft das
ohnehin nochmal.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from backend.api.jobs import emit_done, emit_progress, get_registry, reset_registry
from backend.api.schemas.jobs import ServerEvent
from backend.core import OperationCancelledError
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> None:
    reset_registry()
    yield
    reset_registry()


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def _dummy_worker(
    steps: int,
    delay_ms: int,
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Test-Worker, der ``steps``-mal ``progress_cb`` ruft und auf Cancel reagiert."""
    for i in range(steps):
        if cancel_token.is_set():
            raise OperationCancelledError(f"Test-Job abgebrochen bei Tick {i}/{steps}.")
        emit_progress(progress_cb, current=i + 1, total=steps, phase="test")
        time.sleep(delay_ms / 1000.0)
    emit_done(
        progress_cb,
        get_registry(),
        job_id,
        preview_url=f"/api/v1/preview/{job_id}",
        result_url=f"/api/v1/download/{job_id}",
    )


def test_websocket_emits_progress_and_done_event() -> None:
    with _client() as client:
        job_id = get_registry().submit(_dummy_worker, 3, 10)

        with client.websocket_connect(f"/api/v1/progress/{job_id}") as ws:
            events: list[dict] = []
            for _ in range(20):  # max 20 Events, deckt Progress + Final
                msg = ws.receive_json()
                events.append(msg)
                if msg["type"] in ("done", "error", "cancelled"):
                    break

    types = [event["type"] for event in events]
    assert types.count("progress") >= 1
    assert types[-1] == "done"
    done = events[-1]
    assert done["preview_url"] == f"/api/v1/preview/{job_id}"
    assert done["result_url"] == f"/api/v1/download/{job_id}"


def test_websocket_cancel_message_terminates_job() -> None:
    with _client() as client:
        # 200 Schritte * 50 ms = 10 s — länger als Cancel-Latenz-Budget,
        # damit der Cancel-Pfad sicher ausgelöst wird.
        job_id = get_registry().submit(_dummy_worker, 200, 50)

        with client.websocket_connect(f"/api/v1/progress/{job_id}") as ws:
            # Erstes Progress-Event abwarten, dann Cancel schicken.
            first = ws.receive_json()
            assert first["type"] == "progress"
            ws.send_json({"type": "cancel"})

            # Final-Event sollte ``cancelled`` sein (innerhalb des Buffer-
            # Restes ggf. noch weitere Progress-Frames, dann ``cancelled``).
            final_type: str | None = None
            for _ in range(50):
                msg = ws.receive_json()
                if msg["type"] in ("done", "error", "cancelled"):
                    final_type = msg["type"]
                    break
            assert final_type == "cancelled"


def test_websocket_unknown_job_emits_error_event_and_closes() -> None:
    with (
        _client() as client,
        client.websocket_connect("/api/v1/progress/does-not-exist") as ws,
    ):
        msg = ws.receive_json()
    assert msg["type"] == "error"
    assert msg["problem"]["status"] == 404
    assert msg["problem"]["type"] == "/errors/job-not-found"


def test_late_subscriber_sees_final_event() -> None:
    """Wenn der Client erst nach Job-Ende subscribed, soll er das Final-Event sehen."""
    with _client() as client:
        job_id = get_registry().submit(_dummy_worker, 1, 0)

        # Job ist quasi sofort durch — kurz warten, dann subscriben.
        time.sleep(0.2)
        with client.websocket_connect(f"/api/v1/progress/{job_id}") as ws:
            msg = ws.receive_json()
    assert msg["type"] == "done"
