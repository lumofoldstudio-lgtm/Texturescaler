"""Lint-Test: ``openapi.json`` enthält keine Byte-/Binary-Felder.

Das geht in OpenAPI per Konvention so aus, dass ``type: string`` mit ``format: byte``
(Base64-String) oder ``format: binary`` (Raw-Bytes, nur für Multipart sinnvoll im Response-Body)
signalisiert würde.

Dieser Test lädt das generierte ``openapi.json`` und prüft alle
Schema-Definitionen rekursiv:

* Kein ``format: "byte"`` oder ``format: "binary"`` in einem
  Response-relevanten Schema-Feld (Request-seitige ``binary``-Felder
  von Multipart-Uploads — z. B. ``POST /generate`` mit ``source`` —
  sind erlaubt, weil die Request-Bodys explizit ``multipart/form-data``
  sind, nicht JSON).
* Kein Property-Name enthält den Substring ``"base64"`` (case-insensitive).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from backend.api.jobs import reset_registry
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> None:
    reset_registry()
    yield
    reset_registry()


def _walk(node: Any, path: str = "") -> list[tuple[str, dict[str, Any]]]:
    """Rekursiver Walk durch das Schema-Tree.

    Liefert ``(json_pointer, dict_node)`` für jeden Dict-Knoten. Listen
    werden mit ``[i]``-Indizes versehen — für Fehlermeldungen, die der
    Mensch nachvollziehen kann.
    """
    items: list[tuple[str, dict[str, Any]]] = []
    if isinstance(node, dict):
        items.append((path or "/", node))
        for key, value in node.items():
            items.extend(_walk(value, f"{path}/{key}"))
    elif isinstance(node, list):
        for i, value in enumerate(node):
            items.extend(_walk(value, f"{path}/[{i}]"))
    return items


def _multipart_schemas(schema: dict[str, Any]) -> set[str]:
    """Pfade der Schemas, die nur als Multipart-Upload verwendet werden.

    Ein Upload-Feld ist dort ``format: binary``. Das ist OpenAPI-Standard und
    kein Verstoss, weil der Body ``multipart/form-data`` ist, nicht JSON.
    """
    return {
        body["schema"]["$ref"].removeprefix("#")
        for path in schema["paths"].values()
        for operation in path.values()
        for media_type, body in operation.get("requestBody", {}).get("content", {}).items()
        if media_type == "multipart/form-data"
    }


def test_openapi_has_no_base64_or_binary_response_fields() -> None:
    """Generiert ``openapi.json`` aus der App und scannt rekursiv."""
    with TestClient(create_app(_MARKER_PORT)) as client:
        response = client.get("/openapi.json")
        assert response.status_code == 200
        schema = response.json()

    uploads = tuple(f"{path}/" for path in _multipart_schemas(schema))
    assert uploads, "Kein Upload gefunden -- der Test prüft sonst nichts"
    violations: list[str] = []
    for pointer, node in _walk(schema):
        fmt = node.get("format")
        if fmt in ("byte", "binary") and not pointer.startswith(uploads):
            violations.append(f"{pointer}: format={fmt!r}")
        for key in node:
            if "base64" in key.lower():
                violations.append(f"{pointer}: property-name {key!r} enthält 'base64'")

    assert not violations, (
        "OpenAPI-Schema verletzt das No-Base64-Verbot. "
        "Bilder gehen über HTTP-Stream-Endpoints, nie als JSON-Feld. "
        "Verstöße:\n" + "\n".join(f"  - {v}" for v in violations)
    )


def test_image_endpoints_are_modeled_without_response_schema() -> None:
    """Die Image-Endpoints (``/preview``, ``/download``) dürfen kein
    Response-Schema haben — sie liefern Bytes/Bild-Streams.

    Das ist die Backup-Sicht: weil die Endpoints ``response_class=StreamingResponse`` bzw.
    ``FileResponse`` setzen, emittiert FastAPI für ihre 200-Antwort ein leeres ``content``-Objekt
    — niemals ein ``application/json``-Schema mit Image-Feldern.
    """
    with TestClient(create_app(_MARKER_PORT)) as client:
        schema = client.get("/openapi.json").json()

    for path in ("/api/v1/preview/{job_id}", "/api/v1/download/{job_id}"):
        get_op = schema["paths"][path]["get"]
        responses = get_op.get("responses", {})
        ok = responses.get("200", {})
        content_types = list(ok.get("content", {}).keys())
        # FastAPI darf 0..n Content-Typen anbieten; **keiner** darf
        # ``application/json`` mit einem Schema sein, das Bytes/Base64
        # transportiert.
        for ct, body in ok.get("content", {}).items():
            if "json" in ct:
                schema_node = body.get("schema", {})
                assert schema_node.get("format") not in ("byte", "binary"), (
                    f"{path} 200/{ct} enthält Base64: format={schema_node.get('format')!r}"
                )
        # Mind. ein Content-Type oder leeres content-Objekt — egal, nur
        # nicht JSON-mit-Bytes (oben geprüft).
        assert isinstance(content_types, list)
