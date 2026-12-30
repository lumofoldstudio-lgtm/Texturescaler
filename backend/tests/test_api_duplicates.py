"""Tests für ``POST /api/v1/duplicates``.

Test-Strategie:

* ``/library/open`` zuerst rufen, damit die aktive Wurzel gesetzt ist.
* Statt einen vollen Index über ``/index`` zu generieren (das geht durch
  den ganzen Pipeline-Stack und macht die Tests langsam), schreiben wir
  einen synthetischen ``_textureindex.json`` mit hand-konstruierten
  pHashes direkt aufs Disk. So ist die Cluster-Bedingung auf das
  einzelne Bit ablesbar, und die Tests laufen in Millisekunden.
* ``/duplicates`` ist synchron (200 in einem Roundtrip) — direkter
  Response-Vergleich.
"""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import reset_registry
from backend.api.routes.library import reset_active_library_root
from backend.core.fingerprints import Fingerprint
from backend.core.index_store import (
    INDEX_FILENAME,
    INDEX_SCHEMA_VERSION,
    IndexEntry,
    TextureIndex,
    write_index,
)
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


def _touch_png(path: Path, *, size: int = 4) -> None:
    """Mini-Bild, damit ``/library/open`` überhaupt Einträge sieht.

    Inhalt egal — der Index, gegen den ``/duplicates`` läuft, wird
    danach mit synthetischen pHashes überschrieben.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(np.zeros((size, size, 3), dtype=np.uint8), mode="RGB").save(path, format="PNG")


def _open_library(client: TestClient, folder: Path) -> None:
    response = client.post("/api/v1/library/open", json={"folder_path": str(folder)})
    assert response.status_code == 200, response.text


def _entry(path: str, phash: int) -> IndexEntry:
    """IndexEntry mit synthetischem pHash; ``mtime/size`` irrelevant für
    ``/duplicates`` — der Endpoint liest nur ``fingerprint.phash``."""
    return IndexEntry(
        relative_path=path,
        mtime_ns=0,
        size_bytes=0,
        fingerprint=Fingerprint(phash=phash),
    )


def _seed_index(folder: Path, entries: list[IndexEntry]) -> None:
    """Schreibt einen synthetischen Index direkt in den Library-Ordner."""
    index = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at="2026-05-24T00:00:00Z",
        root=".",
        entries={entry.relative_path: entry for entry in entries},
    )
    write_index(folder, index)


# --- /duplicates -------------------------------------------------------------


def test_duplicates_400_without_active_library(client: TestClient) -> None:
    response = client.post("/api/v1/duplicates", json={})
    assert response.status_code == 400
    assert PROBLEM_DETAIL_MEDIA_TYPE in response.headers["content-type"]
    body = response.json()
    assert body["type"] == "/errors/no-active-library"
    assert "/library/open" in body["detail"]


def test_duplicates_409_without_index(client: TestClient, tmp_path: Path) -> None:
    """``/library/open`` gerufen, aber kein ``_textureindex.json`` → 409."""
    _touch_png(tmp_path / "a.png")
    _open_library(client, tmp_path)

    response = client.post("/api/v1/duplicates", json={})
    assert response.status_code == 409
    body = response.json()
    assert body["type"] == "/errors/index-missing"
    assert "/api/v1/index" in body["detail"]


def test_duplicates_5_dups_3_unique(client: TestClient, tmp_path: Path) -> None:
    """5 identische + 3 unique pHashes ergeben genau 1 Cluster (5 Mitglieder) + 3 Singletons."""
    _touch_png(tmp_path / "dummy.png")  # einer reicht für /library/open
    _open_library(client, tmp_path)

    # 5 identische pHashes + 3 unique mit hoher Hamming (>> 5).
    entries = [_entry(f"dup_{i}.png", 0xABCD) for i in range(5)] + [
        _entry("uniq_a.png", 0x0000),
        _entry("uniq_b.png", 0xFFFF),
        _entry("uniq_c.png", 0xFF00FF00),
    ]
    _seed_index(tmp_path, entries)

    response = client.post("/api/v1/duplicates", json={})
    assert response.status_code == 200, response.text
    body = response.json()

    assert len(body["clusters"]) == 1
    cluster = body["clusters"][0]
    assert cluster["cluster_id"] == 0
    member_paths = sorted(m["relative_path"] for m in cluster["members"])
    assert member_paths == [f"dup_{i}.png" for i in range(5)]
    # Alle identisch → hamming_to_centroid == 0 für alle.
    assert all(m["hamming_to_centroid"] == 0 for m in cluster["members"])

    assert sorted(body["singletons"]) == ["uniq_a.png", "uniq_b.png", "uniq_c.png"]
    assert body["hamming_threshold"] == 5
    assert body["total_compared"] == 8


def test_duplicates_threshold_strictness(client: TestClient, tmp_path: Path) -> None:
    """Gleicher Input, Threshold 3 vs. 10 → unterschiedliche Cluster.

    Drei pHashes mit paarweisen Hamming-Distanzen:
        A = 0
        B = 0b0000_0000_0111            (3 Bits)   → Hamming(A,B) = 3
        C = 0b0001_1111_1111            (9 Bits)   → Hamming(A,C) = 9; Hamming(B,C) = 6
                                                     (XOR = 0b1_1111_1000 → 6 Bits)

    * Threshold 3: nur (A, B) verbunden → 1 Cluster + 1 Singleton (C).
    * Threshold 10: alle drei via Transitivität → 1 Cluster (3 Mitglieder).
    """
    _touch_png(tmp_path / "dummy.png")
    _open_library(client, tmp_path)

    entries = [
        _entry("a.png", 0b0000_0000_0000),
        _entry("b.png", 0b0000_0000_0111),
        _entry("c.png", 0b0001_1111_1111),
    ]
    _seed_index(tmp_path, entries)

    response_strict = client.post("/api/v1/duplicates", json={"hamming_threshold": 3})
    body_strict = response_strict.json()
    assert len(body_strict["clusters"]) == 1
    assert len(body_strict["clusters"][0]["members"]) == 2
    assert body_strict["singletons"] == ["c.png"]

    response_loose = client.post("/api/v1/duplicates", json={"hamming_threshold": 10})
    body_loose = response_loose.json()
    assert len(body_loose["clusters"]) == 1
    assert len(body_loose["clusters"][0]["members"]) == 3
    assert body_loose["singletons"] == []


def test_duplicates_total_compared_matches_index_size(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """``total_compared`` = ``len(index.entries)`` — auch wenn alles unique ist."""
    _touch_png(tmp_path / "dummy.png")
    _open_library(client, tmp_path)

    entries = [_entry(f"u_{i}.png", 1 << (i * 8)) for i in range(4)]
    _seed_index(tmp_path, entries)

    response = client.post("/api/v1/duplicates", json={"hamming_threshold": 0})
    assert response.status_code == 200
    body = response.json()
    # Threshold 0 + alle Bits unterschiedlich → keine Cluster, 4 Singletons.
    assert body["clusters"] == []
    assert len(body["singletons"]) == 4
    assert body["total_compared"] == 4


def test_duplicates_default_threshold_is_normal(client: TestClient, tmp_path: Path) -> None:
    """Leerer Body → ``hamming_threshold = 5`` (UI „Normal")."""
    _touch_png(tmp_path / "dummy.png")
    _open_library(client, tmp_path)
    _seed_index(tmp_path, [_entry("a.png", 0)])

    response = client.post("/api/v1/duplicates", json={})
    assert response.status_code == 200
    assert response.json()["hamming_threshold"] == 5


def test_duplicates_rejects_out_of_range_threshold(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """Pydantic ``Field(ge=0, le=64)`` → 422 für -1 und 65."""
    _touch_png(tmp_path / "dummy.png")
    _open_library(client, tmp_path)

    response_low = client.post("/api/v1/duplicates", json={"hamming_threshold": -1})
    response_high = client.post("/api/v1/duplicates", json={"hamming_threshold": 65})
    assert response_low.status_code == 422
    assert response_high.status_code == 422


def test_duplicates_index_in_textureindex_json_path(
    client: TestClient,
    tmp_path: Path,
) -> None:
    """Sanity: Endpoint liest ``<library_root>/_textureindex.json`` — nicht woanders."""
    _touch_png(tmp_path / "dummy.png")
    _open_library(client, tmp_path)
    _seed_index(tmp_path, [_entry("a.png", 0), _entry("b.png", 0)])

    # Datei liegt wirklich in der Wurzel.
    assert (tmp_path / INDEX_FILENAME).is_file()

    response = client.post("/api/v1/duplicates", json={})
    assert response.status_code == 200
    body = response.json()
    assert body["total_compared"] == 2
    assert len(body["clusters"]) == 1
