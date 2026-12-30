"""Tests für den Health-Endpoint.

Läuft in-process via ``fastapi.testclient.TestClient`` — kein echter uvicorn-Socket, kein
Port-Pick.
"""

from importlib.metadata import version

from fastapi.testclient import TestClient

from backend.main import create_app

# Marker-Port nur für den Lifespan-Print. Wir lesen die Markierungs-Zeile in diesen Tests nicht —
# sie ist Teil des stdout-Handshakes, der erst beim echten uvicorn-Lauf relevant wird.
_MARKER_PORT = 8000


def _client() -> TestClient:
    return TestClient(create_app(_MARKER_PORT))


def test_health_endpoint_returns_ok() -> None:
    with _client() as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.json() == {
        "version": version("texturescaler"),
        "status": "ok",
    }


def test_health_endpoint_cors_preflight() -> None:
    with _client() as client:
        response = client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://localhost:5173"


def test_health_endpoint_cors_unknown_origin_rejected() -> None:
    # Fremde Herkunft lehnt der ``AccessGuard`` ab, bevor eine Route läuft.
    # Zusätzlich fehlt der ``Access-Control-Allow-Origin``-Header.
    with _client() as client:
        response = client.get(
            "/api/v1/health",
            headers={"Origin": "http://evil.example"},
        )
    assert response.status_code == 403
    assert response.headers.get("access-control-allow-origin") is None


def test_health_endpoint_cors_tauri_windows_origin() -> None:
    # WebView2 unter Tauri 2.x auf Windows liefert per Default Origin ``http://tauri.localhost``
    # (HTTP, nicht HTTPS) -- DevTools-Bestätigung. Ohne diesen Eintrag in der Allowlist landete
    # der Health-Fetch in „blocked by CORS policy: No 'Access-Control-Allow-Origin' header is
    # present".
    with _client() as client:
        response = client.get(
            "/api/v1/health",
            headers={"Origin": "http://tauri.localhost"},
        )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://tauri.localhost"


def test_private_network_access_preflight_opt_in() -> None:
    # Chromium/WebView2 schickt für fetch-Aufrufe von Tauris ``http://tauri.localhost`` (public
    # origin) auf ``127.0.0.1`` (private network) einen Preflight mit
    # ``Access-Control-Request-Private-Network: true``. Der Server muss mit
    # ``Access-Control-Allow-Private-Network: true`` antworten, sonst landet die eigentliche
    # GET-Anfrage in „Failed to fetch" -- auch wenn CORS sonst korrekt wäre.
    with _client() as client:
        response = client.options(
            "/api/v1/health",
            headers={
                "Origin": "http://tauri.localhost",
                "Access-Control-Request-Method": "GET",
                "Access-Control-Request-Private-Network": "true",
            },
        )
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-origin") == "http://tauri.localhost"
    assert response.headers.get("access-control-allow-private-network") == "true"


def test_private_network_access_header_omitted_without_request() -> None:
    # Ohne ``Access-Control-Request-Private-Network: true`` darf der
    # Response-Header nicht gesetzt sein -- so bleiben Header-Sets
    # für Nicht-PNA-Clients unverändert.
    with _client() as client:
        response = client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.headers.get("access-control-allow-private-network") is None
