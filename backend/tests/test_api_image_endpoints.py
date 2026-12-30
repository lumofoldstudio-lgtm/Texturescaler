"""Tests für ``GET /preview``, ``GET /download``, ``GET /thumbnail``.

Strategie: kein End-to-End-Lauf der Quilting-Pipeline pro Test —
stattdessen wird ein leichtgewichtiger Dummy-Worker an
:meth:`JobRegistry.submit` übergeben, der schon nach < 50 ms ein
Per-Job-Verzeichnis, eine ``result.png``- und eine ``preview.jpg``-
Datei sowie einen ETag setzt. Damit bleiben die Endpoint-Tests
schnell und unabhängig vom LaMa-/Quilting-Pfad (der in
:mod:`backend.tests.test_api_generate` separat verifiziert wird).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import (
    JobStatus,
    emit_done,
    get_registry,
    reset_registry,
)
from backend.api.routes.images import (
    DOWNLOAD_MEDIA_TYPE,
    PREVIEW_CACHE_CONTROL,
    PREVIEW_MEDIA_TYPE,
)
from backend.api.schemas.errors import PROBLEM_DETAIL_MEDIA_TYPE
from backend.api.schemas.jobs import ServerEvent
from backend.main import create_app

_MARKER_PORT = 8000

# Result-Bytes klein, aber > 1024, damit Range-Tests Sinn ergeben.
_RESULT_W, _RESULT_H = 64, 64


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> Iterator[None]:
    reset_registry()
    yield
    reset_registry()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(_MARKER_PORT)) as c:
        yield c


def _write_artifact_files(job_dir: Path) -> tuple[Path, Path, bytes, bytes]:
    """Erzeugt eine kleine PNG- und JPEG-Datei im Per-Job-Verzeichnis.

    Liefert ``(result_path, preview_path, result_bytes, preview_bytes)``.
    """
    rng = np.random.default_rng(42)
    arr = rng.integers(0, 256, size=(_RESULT_H, _RESULT_W, 3), dtype=np.uint8)
    result_path = job_dir / "result.png"
    preview_path = job_dir / "preview.jpg"
    Image.fromarray(arr, mode="RGB").save(result_path, format="PNG")
    Image.fromarray(arr, mode="RGB").save(preview_path, format="JPEG", quality=85)
    return result_path, preview_path, result_path.read_bytes(), preview_path.read_bytes()


def _make_dummy_worker(
    job_dir: Path,
    etag: str,
) -> Callable[..., None]:
    """Baut einen Worker, der das Artefakt-Setup an die Registry meldet."""

    def _worker(
        *,
        job_id: str,
        progress_cb: Callable[[ServerEvent], None],
        cancel_token: threading.Event,
    ) -> None:
        del cancel_token
        result_path, preview_path, _, _ = _write_artifact_files(job_dir)
        registry = get_registry()
        registry.set_etag(job_id, etag)
        registry.mark_paths(
            job_id,
            job_dir=job_dir,
            paths={"result": result_path, "preview": preview_path},
        )
        emit_done(
            progress_cb,
            registry,
            job_id,
            preview_url=f"/api/v1/preview/{job_id}",
            result_url=f"/api/v1/download/{job_id}",
        )

    return _worker


def _submit_done_job(tmp_path: Path, etag: str = "test-etag-abc123") -> tuple[str, bytes, bytes]:
    """Submitted einen Dummy-Job und wartet auf Done. Liefert
    ``(job_id, result_bytes, preview_bytes)``."""
    job_dir = tmp_path / "job"
    job_dir.mkdir()
    registry = get_registry()
    job_id = registry.submit(_make_dummy_worker(job_dir, etag))
    record = registry.get(job_id)
    assert record is not None
    assert record.future is not None
    record.future.result(timeout=5)
    assert record.status == JobStatus.DONE
    return (
        job_id,
        (job_dir / "result.png").read_bytes(),
        (job_dir / "preview.jpg").read_bytes(),
    )


# --- /preview ---------------------------------------------------------------


def test_preview_returns_jpeg_with_cache_headers(client: TestClient, tmp_path: Path) -> None:
    job_id, _, preview_bytes = _submit_done_job(tmp_path)
    response = client.get(f"/api/v1/preview/{job_id}")
    assert response.status_code == 200
    assert PREVIEW_MEDIA_TYPE in response.headers["content-type"]
    assert response.headers["cache-control"] == PREVIEW_CACHE_CONTROL
    assert response.headers["etag"] == '"test-etag-abc123"'
    assert response.content == preview_bytes


def test_preview_returns_304_when_etag_matches(client: TestClient, tmp_path: Path) -> None:
    job_id, _, _ = _submit_done_job(tmp_path, etag="deadbeef")
    response = client.get(
        f"/api/v1/preview/{job_id}",
        headers={"If-None-Match": '"deadbeef"'},
    )
    assert response.status_code == 304
    assert response.content == b""
    assert response.headers["etag"] == '"deadbeef"'
    assert response.headers["cache-control"] == PREVIEW_CACHE_CONTROL


def test_preview_returns_200_when_etag_does_not_match(client: TestClient, tmp_path: Path) -> None:
    job_id, _, preview_bytes = _submit_done_job(tmp_path, etag="newetag")
    response = client.get(
        f"/api/v1/preview/{job_id}",
        headers={"If-None-Match": '"different-etag"'},
    )
    assert response.status_code == 200
    assert response.content == preview_bytes


def test_preview_accepts_weak_etag_in_if_none_match(client: TestClient, tmp_path: Path) -> None:
    """RFC 7232: ``W/"etag"`` darf vom Client geschickt werden; Server matcht."""
    job_id, _, _ = _submit_done_job(tmp_path, etag="weaketag")
    response = client.get(
        f"/api/v1/preview/{job_id}",
        headers={"If-None-Match": 'W/"weaketag"'},
    )
    assert response.status_code == 304


def test_preview_unknown_job_returns_404_problem_detail(client: TestClient) -> None:
    response = client.get("/api/v1/preview/" + "f" * 32)
    assert response.status_code == 404
    assert PROBLEM_DETAIL_MEDIA_TYPE in response.headers["content-type"]
    body = response.json()
    assert body["type"] == "/errors/job-not-found"
    assert body["status"] == 404


def test_preview_touch_updates_last_access(client: TestClient, tmp_path: Path) -> None:
    """``GET /preview`` setzt :meth:`JobRegistry.touch` (Reaper-Idle-Reset)."""
    job_id, _, _ = _submit_done_job(tmp_path)
    record = get_registry().get(job_id)
    assert record is not None
    record.last_access -= 1000  # rückwirkend "alt"
    before = record.last_access
    client.get(f"/api/v1/preview/{job_id}")
    after = get_registry().get(job_id).last_access  # type: ignore[union-attr]
    assert after > before


# --- /download --------------------------------------------------------------


def test_download_returns_full_png_with_content_disposition(
    client: TestClient, tmp_path: Path
) -> None:
    job_id, result_bytes, _ = _submit_done_job(tmp_path)
    response = client.get(f"/api/v1/download/{job_id}")
    assert response.status_code == 200
    assert DOWNLOAD_MEDIA_TYPE in response.headers["content-type"]
    cd = response.headers["content-disposition"]
    assert "attachment" in cd
    assert "filename=" in cd
    assert ".png" in cd
    assert response.content == result_bytes


def test_download_supports_range_request(client: TestClient, tmp_path: Path) -> None:
    """``Range: bytes=0-1023`` → ``206`` mit den ersten 1024 Bytes."""
    job_id, result_bytes, _ = _submit_done_job(tmp_path)
    response = client.get(
        f"/api/v1/download/{job_id}",
        headers={"Range": "bytes=0-1023"},
    )
    assert response.status_code == 206
    assert len(response.content) == 1024
    assert response.content == result_bytes[:1024]
    # Starlette setzt ``Content-Range: bytes 0-1023/<total>``.
    cr = response.headers["content-range"]
    assert cr.startswith("bytes 0-1023/")


def test_download_unknown_job_returns_404_problem_detail(client: TestClient) -> None:
    response = client.get("/api/v1/download/" + "a" * 32)
    assert response.status_code == 404
    body = response.json()
    assert body["type"] == "/errors/job-not-found"


# --- /thumbnail --------------------------------------------------------------
#
# Der Stub ``/thumbnail/{path_hash}`` ist entfallen — die Library nutzt eine
# Query-Parameter-Variante (``/thumbnail?path=...&size=...``) statt Hash-Routing. Tests für den
# neuen Endpoint liegen in ``backend/tests/test_api_thumbnails.py``.
