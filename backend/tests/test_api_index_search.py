"""Tests für ``POST /api/v1/index`` und ``POST /api/v1/search``.

Test-Strategie:

* ``/library/open`` zuerst rufen, damit die aktive Wurzel gesetzt ist. Ein Fixture ``open_library``
  baut einen ``tmp_path``-Ordner mit deterministischen Mini-PNGs und meldet ihn an.
* ``/index`` ist async (Job-Pool, 202). Tests warten über
  ``record.future.result(timeout=...)`` auf den Worker — gleicher
  Pattern wie ``test_api_generate.py``.
* ``/search`` ist synchron (200 in einem Roundtrip) — direkter
  Response-Vergleich.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import JobStatus, get_registry, reset_registry
from backend.api.routes.library import reset_active_library_root
from backend.core.index_store import INDEX_FILENAME
from backend.main import PROBLEM_DETAIL_MEDIA_TYPE, create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_state() -> Iterator[None]:
    reset_registry()
    reset_active_library_root()
    yield
    reset_active_library_root()
    reset_registry()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(_MARKER_PORT)) as c:
        yield c


def _write_png(path: Path, *, seed: int = 0, size: int = 32) -> None:
    """Schreibt ein deterministisches uint8-RGB-PNG der Kantenlänge ``size``.

    Random-Noise (statt Solid-Color) ist Pflicht, damit ``compute_fingerprint``
    nicht in den degenerierten Pfad fällt — pHash auf einer Solid-Color-
    Fläche ist 0, was die Tests an unerwartete Stellen schiebt.
    """
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, mode="RGB").save(path, format="PNG")


def _open_library(client: TestClient, folder: Path) -> None:
    """Registriert ``folder`` als aktive Library — Vorbedingung für beide Endpoints."""
    response = client.post("/api/v1/library/open", json={"folder_path": str(folder)})
    assert response.status_code == 200, response.text


def _wait_for_index_job(job_id: str, *, timeout: float = 10.0) -> JobStatus:
    """Wartet, bis der Worker des Index-Jobs durchgelaufen ist."""
    record = get_registry().get(job_id)
    assert record is not None, f"Job {job_id!r} nicht in Registry."
    assert record.future is not None, "Job-Future wurde nicht gesetzt."
    record.future.result(timeout=timeout)
    return record.status


# --- /index ------------------------------------------------------------------


def test_index_400_without_active_library(client: TestClient) -> None:
    """``/index`` ohne vorheriges ``/library/open`` → 400."""
    response = client.post("/api/v1/index", json={})
    assert response.status_code == 400
    assert PROBLEM_DETAIL_MEDIA_TYPE in response.headers["content-type"]
    body = response.json()
    assert body["type"] == "/errors/no-active-library"
    assert "/library/open" in body["detail"]


def test_index_returns_job_id_and_total_entries(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """``/index`` nach ``/library/open`` liefert 202 + IndexResponse."""
    _write_png(tmp_path / "a.png", seed=1)
    _write_png(tmp_path / "b.png", seed=2)
    _write_png(tmp_path / "sub" / "c.png", seed=3)
    _open_library(client, tmp_path)

    response = client.post("/api/v1/index", json={})
    assert response.status_code == 202, response.text
    body = response.json()
    assert len(body["job_id"]) == 32  # uuid4.hex
    # Gezählt wird erst im Worker; -1 heißt „noch unbekannt".
    assert body["total_entries"] == -1


def test_index_default_rebuild_false_is_accepted(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """Leerer Body ist erlaubt — ``rebuild`` defaultet auf ``False``."""
    _write_png(tmp_path / "a.png", seed=1)
    _open_library(client, tmp_path)

    response = client.post("/api/v1/index", json={})
    assert response.status_code == 202
    # Komplementär: explizites ``rebuild=true`` ist auch ok.
    response_rebuild = client.post("/api/v1/index", json={"rebuild": True})
    assert response_rebuild.status_code == 202


def test_index_worker_writes_textureindex_json(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """Nach erfolgreichem Job-Lauf existiert ``_textureindex.json``.

    Die Datei landet in der Library-Wurzel, nicht woanders.
    """
    _write_png(tmp_path / "a.png", seed=1)
    _write_png(tmp_path / "b.png", seed=2)
    _open_library(client, tmp_path)

    response = client.post("/api/v1/index", json={})
    job_id = response.json()["job_id"]
    status = _wait_for_index_job(job_id)
    assert status == JobStatus.DONE

    index_path = tmp_path / INDEX_FILENAME
    assert index_path.is_file()
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    assert payload["schema_version"] == 1
    assert set(payload["entries"].keys()) == {"a.png", "b.png"}


# --- /search -----------------------------------------------------------------


def test_search_400_without_active_library(client: TestClient) -> None:
    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 5},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/no-active-library"


def test_search_409_without_index(client: TestClient, tmp_path: Path) -> None:
    """``/library/open`` gerufen, aber ``/index`` noch nie → 409."""
    _write_png(tmp_path / "a.png", seed=1)
    _open_library(client, tmp_path)

    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 5},
    )
    assert response.status_code == 409
    body = response.json()
    assert body["type"] == "/errors/index-missing"
    assert "/api/v1/index" in body["detail"]


def test_search_404_on_missing_query_file(client: TestClient, tmp_path: Path) -> None:
    """Index existiert, aber ``query_relative_path`` zeigt auf nichts → 404."""
    _write_png(tmp_path / "a.png", seed=1)
    _open_library(client, tmp_path)

    # Index aufbauen.
    job_id = client.post("/api/v1/index", json={}).json()["job_id"]
    _wait_for_index_job(job_id)

    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "gibts_nicht.png", "top_n": 5},
    )
    assert response.status_code == 404
    body = response.json()
    assert body["type"] == "/errors/source-not-found"


def test_search_415_on_corrupt_query(client: TestClient, tmp_path: Path) -> None:
    """``query_relative_path`` zeigt auf eine ``.png`` mit Müll-Bytes → 415.

    Setup: ein echtes Bild für den Index-Lauf, dann das Bild durch
    Müll-Bytes ersetzen, dann /search rufen. Bild bleibt im Index
    (Cache greift: gleiches ``mtime_ns + size_bytes`` würde reusen — wir
    schreiben hier aber neue Bytes mit unterschiedlicher Größe, so dass
    der Pfad einfach am Load-Step scheitert).
    """
    image_path = tmp_path / "a.png"
    _write_png(image_path, seed=1)
    _open_library(client, tmp_path)
    job_id = client.post("/api/v1/index", json={}).json()["job_id"]
    _wait_for_index_job(job_id)

    # Datei überschreiben — Index zeigt noch auf die alte (gültige)
    # Version, aber ``/search`` liest die aktuelle (Müll-Bytes).
    image_path.write_bytes(b"\x89PNG\r\n\x1a\nKAPUTT_NICHT_DEKODIERBAR")

    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 5},
    )
    assert response.status_code == 415
    body = response.json()
    assert body["type"] == "/errors/invalid-image"


def test_search_400_on_path_traversal(client: TestClient, tmp_path: Path) -> None:
    """``query_relative_path = '../something'`` → 400 (Sandbox-Schutz)."""
    _write_png(tmp_path / "a.png", seed=1)
    _open_library(client, tmp_path)
    job_id = client.post("/api/v1/index", json={}).json()["job_id"]
    _wait_for_index_job(job_id)

    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "../escape.png", "top_n": 5},
    )
    assert response.status_code == 400
    body = response.json()
    assert body["type"] == "/errors/path-escape"


def test_search_returns_top_n_hits_with_selfmatch(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """Drei verschiedene Bilder im Index, Query == eines davon: Score 100
    für den Selbst-Match (Distanz 0).
    """
    _write_png(tmp_path / "a.png", seed=1)
    _write_png(tmp_path / "b.png", seed=2)
    _write_png(tmp_path / "c.png", seed=3)
    _open_library(client, tmp_path)
    job_id = client.post("/api/v1/index", json={}).json()["job_id"]
    _wait_for_index_job(job_id)

    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 3},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["query_relative_path"] == "a.png"
    assert len(body["hits"]) == 3

    # Erster Treffer ist Selbst-Match (Score 100, Distanz 0).
    first = body["hits"][0]
    assert first["relative_path"] == "a.png"
    assert first["score"] == pytest.approx(100.0)
    assert first["distance"] == pytest.approx(0.0)


def test_search_respects_top_n_parameter(client: TestClient, tmp_path: Path) -> None:
    """``top_n=1`` → genau ein Treffer (auch wenn der Index mehr hält)."""
    _write_png(tmp_path / "a.png", seed=1)
    _write_png(tmp_path / "b.png", seed=2)
    _write_png(tmp_path / "c.png", seed=3)
    _open_library(client, tmp_path)
    job_id = client.post("/api/v1/index", json={}).json()["job_id"]
    _wait_for_index_job(job_id)

    response = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 1},
    )
    assert response.status_code == 200
    assert len(response.json()["hits"]) == 1


def test_search_validates_top_n_range(client: TestClient, tmp_path: Path) -> None:
    """``top_n=0`` und ``top_n=101`` werden von Pydantic abgelehnt (ge=1, le=100)."""
    _write_png(tmp_path / "a.png", seed=1)
    _open_library(client, tmp_path)

    response_zero = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 0},
    )
    response_too_big = client.post(
        "/api/v1/search",
        json={"query_relative_path": "a.png", "top_n": 101},
    )
    # FastAPI default ist 422 für Pydantic-Verstöße — der RFC-7807-
    # Handler in ``backend.main`` greift nur für die explizit
    # registrierten Exception-Typen (ValueError/FileNotFoundError/...).
    assert response_zero.status_code == 422
    assert response_too_big.status_code == 422
