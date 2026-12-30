"""Zugriffsschutz: Ohne gültige Sitzung läuft keine Route und keine Dateioperation."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from backend.api import grants as grants_module
from backend.api import security
from backend.api.grants import GrantStore, PathNotGrantedError, grants
from backend.api.jobs import emit_done, get_registry
from backend.api.routes.library import get_active_library_root, reset_active_library_root
from backend.api.security import sign_target
from backend.main import create_app
from backend.utils.image_io import load_image, save_image

_TOKEN = "test-sitzung"
_AUTH = {"Authorization": f"Bearer {_TOKEN}"}
_APP_ORIGIN = "http://tauri.localhost"


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    monkeypatch.setattr(grants_module, "_ARRIVAL_WAIT_S", 0.0)
    reset_active_library_root()
    with TestClient(create_app(0, session_token=_TOKEN)) as test_client:
        yield test_client
    reset_active_library_root()
    grants.reset(enforced=False)


@pytest.fixture
def picture(tmp_path: Path) -> Path:
    path = tmp_path / "library" / "bild.png"
    path.parent.mkdir()
    save_image(np.full((24, 24, 3), 90, dtype=np.uint8), path)
    return path


def _signed(target: str, method: str = "GET", token: str = _TOKEN) -> str:
    return f"{target}{'&' if '?' in target else '?'}sig={sign_target(token, method, target)}"


def _save(client: TestClient, target: Path, picture: Path, headers: dict[str, str]):
    return client.post(
        "/api/v1/prep-save",
        data={"save_path": str(target)},
        files={"rendered": ("r.png", picture.read_bytes(), "image/png")},
        headers=headers,
    )


# --- Sitzung ----------------------------------------------------------------


@pytest.mark.parametrize(
    "headers", [{}, {"Authorization": "Bearer alt"}, {"Authorization": _TOKEN}]
)
def test_requests_without_valid_session_touch_no_file(
    client: TestClient, picture: Path, tmp_path: Path, headers: dict[str, str]
) -> None:
    target = tmp_path / "neu.png"
    grants.allow_write(target)
    grants.allow_root(picture.parent)

    assert _save(client, target, picture, headers).status_code == 401
    opened = client.post(
        "/api/v1/library/open", json={"folder_path": str(picture.parent)}, headers=headers
    )
    assert opened.status_code == 401
    assert not target.exists()
    assert get_active_library_root() is None


def test_session_header_is_accepted(client: TestClient) -> None:
    assert client.get("/api/v1/health").status_code == 401
    assert client.get("/api/v1/health", headers=_AUTH).status_code == 200


def test_signed_url_is_valid_for_exactly_one_read(client: TestClient, picture: Path) -> None:
    grants.allow_root(picture.parent)
    client.post("/api/v1/library/open", json={"folder_path": str(picture.parent)}, headers=_AUTH)
    query = str(picture).replace("\\", "%5C").replace(":", "%3A").replace("/", "%2F")
    target = f"/api/v1/thumbnail?path={query}&size=200"

    assert client.get(_signed(target)).status_code == 200
    assert client.get(target).status_code == 401
    assert client.get(_signed(target, token="alt")).status_code == 401
    # Signatur auf eine andere Adresse oder Methode übertragen
    signature = _signed(target).rpartition("&sig=")[2]
    other = target.replace("size=200", "size=512")
    assert client.get(f"{other}&sig={signature}").status_code == 401
    assert client.get(f"{target}&sig={signature}&size=512").status_code == 401
    assert client.get(_signed(target, method="WS")).status_code == 401
    assert client.post(_signed("/api/v1/index", method="GET"), json={}).status_code == 401


@pytest.mark.parametrize(
    ("method", "target", "expected"),
    [
        (
            "GET",
            "/api/v1/thumbnail?path=C%3A%5Cb+c.png&size=200",
            "751cf2a82f027b47a055fd7fed865ea934cca3350261e501a289c14651537563",
        ),
        (
            "WS",
            "/api/v1/progress/abc",
            "c26e65e647a127e63618cb75b023959357d8f638cd0bedc3d6f32239b25416bf",
        ),
    ],
)
def test_signature_matches_frontend(method: str, target: str, expected: str) -> None:
    """Dieselben Werte prüft ``src/api/__tests__/client.test.ts``."""
    assert sign_target("sitzung-ä", method, target) == expected


def test_api_description_is_not_served_in_managed_mode(client: TestClient) -> None:
    assert client.get("/openapi.json", headers=_AUTH).status_code == 404
    assert client.get("/docs", headers=_AUTH).status_code == 404


# --- Host und Herkunft ------------------------------------------------------


def test_foreign_host_is_rejected(client: TestClient) -> None:
    headers = {**_AUTH, "Host": "evil.example:8000"}
    assert client.get("/api/v1/health", headers=headers).status_code == 403


@pytest.mark.parametrize("origin", ["http://evil.example", "null", "http://localhost:5173"])
def test_foreign_and_dev_origins_are_rejected_in_release(client: TestClient, origin: str) -> None:
    response = client.get("/api/v1/health", headers={**_AUTH, "Origin": origin})
    assert response.status_code == 403
    assert "access-control-allow-origin" not in response.headers


def test_dev_server_origin_works_only_in_dev_mode() -> None:
    with TestClient(create_app(8000)) as dev_client:
        allowed = dev_client.get("/api/v1/health", headers={"Origin": "http://localhost:5173"})
        denied = dev_client.post(
            "/api/v1/index", json={}, headers={"Origin": "http://evil.example"}
        )
    assert allowed.status_code == 200
    assert denied.status_code == 403


def test_preflight_needs_no_session(client: TestClient) -> None:
    response = client.options(
        "/api/v1/index",
        headers={
            "Origin": _APP_ORIGIN,
            "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "authorization",
        },
    )
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == _APP_ORIGIN


# --- WebSocket --------------------------------------------------------------


def _finished_job() -> str:
    def _work(*, job_id: str, progress_cb, cancel_token) -> None:
        del cancel_token
        emit_done(progress_cb, get_registry(), job_id, preview_url="/p", result_url="/r")

    job_id = get_registry().submit(_work)
    record = get_registry().get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    return job_id


def test_websocket_requires_session_and_app_origin(client: TestClient) -> None:
    target = f"/api/v1/progress/{_finished_job()}"
    with client.websocket_connect(_signed(target, "WS"), headers={"Origin": _APP_ORIGIN}) as ws:
        assert ws.receive_json()["type"] == "done"

    for url, origin in [
        (target, _APP_ORIGIN),
        (_signed(target, "GET"), _APP_ORIGIN),
        (_signed(target, "WS"), "http://evil.example"),
    ]:
        with (
            pytest.raises(WebSocketDisconnect),
            client.websocket_connect(url, headers={"Origin": origin}),
        ):
            pass


# --- Freigaben --------------------------------------------------------------


def test_write_grant_is_valid_once(client: TestClient, picture: Path, tmp_path: Path) -> None:
    target = tmp_path / "ziel.png"
    assert _save(client, target, picture, _AUTH).status_code == 403
    assert not target.exists()

    grants.allow_write(target)
    assert _save(client, target, picture, _AUTH).status_code == 200
    saved = target.read_bytes()

    assert _save(client, target, picture, _AUTH).status_code == 403
    assert target.read_bytes() == saved


def test_expired_write_grant_is_rejected(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(grants_module, "WRITE_GRANT_TTL_S", -1.0)
    store = GrantStore()
    store.reset(enforced=True)
    store.allow_write(tmp_path / "a.png")
    with pytest.raises(PathNotGrantedError):
        store.consume_write(tmp_path / "a.png", wait_s=0.0)


def test_grant_covers_canonical_path_only(tmp_path: Path) -> None:
    store = GrantStore()
    store.reset(enforced=True)
    store.allow_write(tmp_path / "x" / ".." / "a.png")
    with pytest.raises(PathNotGrantedError):
        store.consume_write(tmp_path / "b.png", wait_s=0.0)
    store.consume_write(tmp_path / "a.png", wait_s=0.0)


def test_library_root_needs_grant(client: TestClient, picture: Path) -> None:
    body = {"folder_path": str(picture.parent)}
    assert client.post("/api/v1/library/open", json=body, headers=_AUTH).status_code == 403
    grants.allow_root(picture.parent)
    # Aktualisieren öffnet denselben Ordner erneut.
    for _ in range(2):
        assert client.post("/api/v1/library/open", json=body, headers=_AUTH).status_code == 200


# --- Größe ------------------------------------------------------------------


def test_declared_oversize_body_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(security, "MAX_JSON_BYTES", 100)
    response = client.post("/api/v1/index", content=b"x" * 101, headers=_AUTH)
    assert response.status_code == 413
    assert response.headers["content-type"] == "application/problem+json"


def test_streamed_oversize_upload_is_rejected(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, picture: Path
) -> None:
    """Ohne ``Content-Length`` zählt das tatsächlich Empfangene."""
    monkeypatch.setattr(security, "MAX_UPLOAD_BYTES", 5000)
    boundary = "grenze"
    head = (
        f'--{boundary}\r\nContent-Disposition: form-data; name="rendered"; filename="a.png"\r\n'
        "Content-Type: image/png\r\n\r\n"
    ).encode()

    def _chunks() -> Iterator[bytes]:
        yield head
        for _ in range(20):
            yield b"\0" * 1000
        yield f"\r\n--{boundary}--\r\n".encode()

    response = client.post(
        "/api/v1/prep-save",
        content=_chunks(),
        headers={**_AUTH, "Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    assert response.status_code == 413


# --- Verwalteter Prozess ----------------------------------------------------


def test_managed_process_announces_session_and_follows_parent(tmp_path: Path) -> None:
    source = tmp_path / "quelle.png"
    target = tmp_path / "ziel mit Umlaut ä.png"
    save_image(np.full((16, 16, 3), 50, dtype=np.uint8), source)
    log_path = tmp_path / "stderr.log"
    env = {**os.environ, "TEMP": str(tmp_path), "TMP": str(tmp_path), "TMPDIR": str(tmp_path)}
    with log_path.open("wb") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "backend.main", "--port", "0", "--managed"],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log,
            env=env,
        )
    try:
        assert process.stdout is not None and process.stdin is not None
        fields = process.stdout.readline().decode().split()
        assert fields[0] == "BACKEND_READY"
        values = dict(field.split("=", 1) for field in fields[1:])
        base = f"http://127.0.0.1:{values['port']}/api/v1"
        auth = {"Authorization": f"Bearer {values['session']}"}

        # READY kommt nach dem Binden: Die erste Anfrage klappt ohne Warten.
        with urllib.request.urlopen(
            urllib.request.Request(f"{base}/health", headers=auth), timeout=10
        ) as response:
            assert json.load(response)["status"] == "ok"
        with pytest.raises(urllib.error.HTTPError) as denied:
            urllib.request.urlopen(f"{base}/health", timeout=10)
        assert denied.value.code == 401

        grant = json.dumps({"grant": "write", "path": str(target)}, ensure_ascii=False)
        process.stdin.write(b"kein json\n" + grant.encode() + b"\n")
        process.stdin.flush()
        boundary = "g"
        body = io.BytesIO()
        body.write(
            f'--{boundary}\r\nContent-Disposition: form-data; name="save_path"\r\n\r\n'
            f"{target}\r\n--{boundary}\r\nContent-Disposition: form-data; "
            'name="rendered"; filename="a.png"\r\nContent-Type: image/png\r\n\r\n'.encode()
        )
        body.write(source.read_bytes() + f"\r\n--{boundary}--\r\n".encode())
        request = urllib.request.Request(
            f"{base}/prep-save",
            data=body.getvalue(),
            headers={**auth, "Content-Type": f"multipart/form-data; boundary={boundary}"},
        )
        with urllib.request.urlopen(request, timeout=20) as response:
            assert response.status == 200
        assert load_image(target).tolist() == load_image(source).tolist()

        # Kanal zu = App beendet: Das Backend fährt selbst herunter.
        started = time.monotonic()
        process.stdin.close()
        assert process.wait(timeout=10) == 0
        assert time.monotonic() - started < 5
        assert values["session"] not in log_path.read_text(encoding="utf-8", errors="replace")
        assert not list((tmp_path / "texturescaler").iterdir()), "Arbeitsordner blieb liegen"
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=5)
