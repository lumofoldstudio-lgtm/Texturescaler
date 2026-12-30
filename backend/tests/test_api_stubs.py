"""501-Stub-Tests für ``/upscale`` und ``/batch``.

Jeder verbleibende Stub muss:

* Status ``501`` liefern.
* RFC-7807-Body mit ``type=/errors/not-implemented`` und
  ``status=501`` ausgeben.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from backend.api.jobs import reset_registry
from backend.main import PROBLEM_DETAIL_MEDIA_TYPE, create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> None:
    reset_registry()
    yield
    reset_registry()


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


@pytest.mark.parametrize(
    ("path"),
    [
        "/api/v1/upscale",
        "/api/v1/batch",
    ],
)
def test_stub_returns_501_problem_detail(path: str) -> None:
    with _client() as client:
        response = client.post(path, json={})
    assert response.status_code == 501
    # FastAPI/Starlette appendiert ggf. ``; charset=utf-8`` — substring-
    # statt Gleichheits-Check.
    assert PROBLEM_DETAIL_MEDIA_TYPE in response.headers["content-type"]
    body = response.json()
    assert body["type"] == "/errors/not-implemented"
    assert body["status"] == 501
    assert body["title"] == "Endpoint noch nicht freigegeben"
    assert "noch nicht verfügbar" in body["detail"]
    assert body["instance"] == path
