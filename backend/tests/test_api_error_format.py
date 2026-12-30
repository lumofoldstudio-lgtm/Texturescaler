"""RFC 7807-Tests für den zentralen Exception-Handler.

Die Handler in :mod:`backend.main` mappen ``ValueError``, ``FileNotFoundError`` und
``OperationCancelledError`` auf eine ``ProblemDetail``-Antwort mit ``application/problem+json``. Da
die echten Endpoints, die diese Exceptions natürlich werfen, erst entstehen, mountet dieser Test
drei Hilfs-Routen direkt im App-Objekt und triggert die Pfade über sie.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from backend.core import OperationCancelledError
from backend.main import PROBLEM_DETAIL_MEDIA_TYPE, create_app

_MARKER_PORT = 8000


def _client_with_helper_routes() -> tuple[TestClient, FastAPI]:
    app = create_app(_MARKER_PORT)

    @app.get("/_test/value-error")
    async def _raise_value_error() -> None:
        raise ValueError("ungültige Eingabe foo=bar")

    @app.get("/_test/file-not-found")
    async def _raise_file_not_found() -> None:
        raise FileNotFoundError("/tmp/nope.png")

    @app.get("/_test/operation-cancelled")
    async def _raise_cancelled() -> None:
        raise OperationCancelledError("manuell abgebrochen")

    return TestClient(app), app


@pytest.mark.parametrize(
    ("path", "status", "type_uri", "title", "detail_substring"),
    [
        (
            "/_test/value-error",
            400,
            "/errors/invalid-request",
            "Anfrage ungültig",
            "foo=bar",
        ),
        (
            "/_test/file-not-found",
            404,
            "/errors/source-not-found",
            "Datei nicht gefunden",
            "nope.png",
        ),
        (
            "/_test/operation-cancelled",
            499,
            "/errors/operation-cancelled",
            "Operation abgebrochen",
            "manuell abgebrochen",
        ),
    ],
)
def test_exception_handler_emits_rfc7807_problem_detail(
    path: str,
    status: int,
    type_uri: str,
    title: str,
    detail_substring: str,
) -> None:
    client, _app = _client_with_helper_routes()
    with client:
        response = client.get(path)
    assert response.status_code == status
    assert response.headers["content-type"] == PROBLEM_DETAIL_MEDIA_TYPE
    body = response.json()
    assert body["type"] == type_uri
    assert body["title"] == title
    assert body["status"] == status
    assert detail_substring in body["detail"]


def test_problem_detail_omits_optional_instance_when_none() -> None:
    """``ProblemDetail.instance`` ist optional — bei ``None`` darf das Feld nicht im Body sein."""
    client, _app = _client_with_helper_routes()
    with client:
        response = client.get("/_test/value-error")
    body = response.json()
    assert "instance" not in body
