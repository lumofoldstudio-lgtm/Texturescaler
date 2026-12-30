"""Tests für ``POST /api/v1/prep``.

Geprüft wird:

* Identity-Pfad (``rotate_deg=0.0``) liefert die
  Original-Bytes bit-identisch zurück.
* Rotation 5° liefert ein PNG mit gleichen Maßen wie das Input und
  nicht-schwarzem Inhalt.
* ``rotate_deg`` innerhalb [-45, 45] -> 200, außerhalb -> 400.
* ``fill_voids='reflect'`` (Default) ist bit-identisch zum Pfad (Regress-Schutz).
  ``fill_voids='lama'`` ohne Modell -> 503 mit Klartext. ``fill_voids='lama'`` mit Mock-Pipeline
  ruft die Pipeline. ``fill_voids='lama'`` bei ``rotate_deg=0`` lädt die Pipeline nicht
  (Identity-Bypass schonungsvoll bei nicht-installiertem Modell).
"""

from __future__ import annotations

import io
import json
from collections.abc import Iterator
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

from backend.api.jobs import reset_registry
from backend.api.lama import set_lama_factory
from backend.api.routes.library import reset_active_library_root
from backend.main import create_app

_MARKER_PORT = 8000


@pytest.fixture(autouse=True)
def _reset_state() -> Iterator[None]:
    reset_registry()
    # Modul-globaler Pipeline-Cache zwischen Tests leeren.
    set_lama_factory(None)
    # Aktive Library-Wurzel zwischen Tests zurücksetzen.
    reset_active_library_root()
    yield
    reset_registry()
    set_lama_factory(None)
    reset_active_library_root()


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(_MARKER_PORT)) as c:
        yield c


def _make_png_bytes(size: int = 64, seed: int = 0) -> bytes:
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="PNG")
    return buf.getvalue()


def _post_prep(
    client: TestClient,
    *,
    source_bytes: bytes,
    rotate_deg: float = 0.0,
    fill_voids: str | None = None,
    rotate_quarter: int | None = None,
    flip_h: bool | None = None,
    flip_v: bool | None = None,
    crop: dict[str, float] | None = None,
) -> tuple[int, bytes]:
    params: dict[str, Any] = {"rotate_deg": rotate_deg}
    if fill_voids is not None:
        params["fill_voids"] = fill_voids
    if rotate_quarter is not None:
        params["rotate_quarter"] = rotate_quarter
    if flip_h is not None:
        params["flip_h"] = flip_h
    if flip_v is not None:
        params["flip_v"] = flip_v
    if crop is not None:
        params["crop"] = crop
    response = client.post(
        "/api/v1/prep",
        files={"source": ("sample.png", source_bytes, "image/png")},
        data={"params": json.dumps(params)},
    )
    return response.status_code, response.content


class _CountingLamaMock:
    """Mock-Pipeline, die jeden Eck-Tile pauschal mit ``fill_value`` belegt.

    Liefert ein RGB-Array mit dem Füllwert dort, wo ``mask == 255``,
    und kopiert den Original-Tile zurück, wo ``mask == 0``. Damit ist
    der Sanity-Check ``out[mask == 0] == rotated[mask == 0]`` automatisch
    erfüllt, ohne dass die Hard-Copy-Logik in ``fill_rotation_voids``
    den Test verschleiert.
    """

    def __init__(self, fill_value: int = 200) -> None:
        self.fill_value = fill_value
        self.calls = 0

    def infer(self, image: Any, mask: Any) -> Any:
        self.calls += 1
        out = image.copy()
        out[mask == 255] = self.fill_value
        return out


def test_prep_identity_bit_identical(client: TestClient) -> None:
    src = _make_png_bytes(size=64, seed=7)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=0.0)
    assert status == 200
    assert body == src, "Identity-Pfad muss Bit-Identität liefern"


def test_prep_rotation_returns_same_shape(client: TestClient) -> None:
    src = _make_png_bytes(size=64, seed=11)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=5.0)
    assert status == 200
    img = Image.open(io.BytesIO(body))
    assert img.size == (64, 64), "Rotation darf die Canvas-Größe nicht ändern"
    arr = np.array(img.convert("RGB"))
    # Nicht alles schwarz — BORDER_REFLECT_101 darf nicht entartet sein.
    assert arr.max() > 10


def test_prep_rotation_30deg_accepted(client: TestClient) -> None:
    """30° liegt im neuen ±45°-Bereich und wird akzeptiert."""
    src = _make_png_bytes(size=64, seed=43)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=30.0)
    assert status == 200, body
    img = Image.open(io.BytesIO(body))
    # ``reflect``-Pfad: Canvas-Größe bleibt (in-place-Rotation).
    assert img.size == (64, 64)
    arr = np.array(img.convert("RGB"))
    assert arr.max() > 10


def test_prep_rotation_out_of_range_rejected(client: TestClient) -> None:
    """Oberhalb ±45° weiterhin abgelehnt (neue Grenze festgeklopft)."""
    src = _make_png_bytes(size=32)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=46.0)
    assert status == 400
    detail = json.loads(body).get("detail", "").lower()
    assert "rotate_deg" in detail or "schema" in detail


def test_prep_invalid_params_json_rejected(client: TestClient) -> None:
    src = _make_png_bytes(size=16)
    response = client.post(
        "/api/v1/prep",
        files={"source": ("sample.png", src, "image/png")},
        data={"params": "not-json"},
    )
    assert response.status_code == 400
    assert "json" in response.json()["detail"].lower()


def test_prep_invalid_image_payload_rejected(client: TestClient) -> None:
    # Identity-Pfad streamt den Rohbody durch — eine kaputte Source dort
    # ist nicht prinzipiell ein Backend-Fehler. Aber sobald rotate_deg
    # != 0 ist, fällt der Load und der Endpoint muss 400 mit klarer
    # Message liefern.
    response = client.post(
        "/api/v1/prep",
        files={"source": ("broken.png", b"not-a-png", "image/png")},
        data={"params": json.dumps({"rotate_deg": 3.0})},
    )
    assert response.status_code == 400
    assert "ungültig" in response.json()["detail"].lower()


# --- Verlustfreie Ausricht-Ops (rotate_quarter/flip_h/flip_v) ------


def test_prep_lossless_quarter_flip_roundtrip(client: TestClient) -> None:
    """``rotate_quarter=1 + flip_h`` bei ``rotate_deg=0`` liefert die
    verlustfrei reorientierte Datei — Pixel-genau gegen
    ``np.flip(np.rot90(src, k=-1), axis=1)``, **kein** Resampling-Drift.
    Da eine Ausricht-Op anliegt, greift der Byte-Passthrough NICHT (das
    Bild wird wirklich neu orientiert)."""
    src = _make_png_bytes(size=48, seed=89)
    status, body = _post_prep(
        client,
        source_bytes=src,
        rotate_deg=0.0,
        rotate_quarter=1,
        flip_h=True,
    )
    assert status == 200, body
    out_arr = np.array(Image.open(io.BytesIO(body)).convert("RGB"))
    src_arr = np.array(Image.open(io.BytesIO(src)).convert("RGB"))
    expected = np.flip(np.rot90(src_arr, k=-1), axis=1)
    assert out_arr.shape == expected.shape
    assert np.array_equal(out_arr, expected), (
        "90°-Quarter + Flip muss bit-genau verlustfrei sein (kein Resampling)"
    )


# --- Crop ---------------------------------------------------------


def test_prep_crop_roundtrip_returns_expected_slice(client: TestClient) -> None:
    """``crop`` ohne Rotation schneidet voll-aufloesend den erwarteten
    Ausschnitt — die rechte untere Quadrant-Hälfte eines 64²-Bildes ist
    32×32 und pixelgleich zum Original-Slice. Da ein Crop anliegt, greift
    der Byte-Passthrough NICHT (Resultat ist kleiner als die Quelle)."""
    src = _make_png_bytes(size=64, seed=51)
    status, body = _post_prep(
        client,
        source_bytes=src,
        rotate_deg=0.0,
        crop={"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5},
    )
    assert status == 200, body
    out_arr = np.array(Image.open(io.BytesIO(body)).convert("RGB"))
    src_arr = np.array(Image.open(io.BytesIO(src)).convert("RGB"))
    assert out_arr.shape[:2] == (32, 32)
    assert np.array_equal(out_arr, src_arr[32:64, 32:64])


def test_prep_crop_makes_path_non_identity(client: TestClient) -> None:
    """Ein gesetzter Crop macht den Pfad bei ``rotate_deg=0`` non-identity:
    das Resultat ist der Ausschnitt, NICHT die unveränderte Quelle."""
    src = _make_png_bytes(size=48, seed=63)
    status, body = _post_prep(
        client,
        source_bytes=src,
        rotate_deg=0.0,
        crop={"x": 0.0, "y": 0.0, "w": 0.5, "h": 1.0},
    )
    assert status == 200, body
    assert body != src
    out = Image.open(io.BytesIO(body))
    assert out.size == (24, 48)  # halbe Breite, volle Höhe


def test_prep_crop_out_of_range_rejected(client: TestClient) -> None:
    """Crop-Fraktion außerhalb [0, 1] → 400 (Schema ``ge=0, le=1``)."""
    src = _make_png_bytes(size=32)
    status, body = _post_prep(
        client,
        source_bytes=src,
        rotate_deg=0.0,
        crop={"x": 0.0, "y": 0.0, "w": 1.5, "h": 1.0},
    )
    assert status == 400
    detail = json.loads(body).get("detail", "").lower()
    assert "crop" in detail or "schema" in detail


def test_prep_rotate_quarter_out_of_range_rejected(client: TestClient) -> None:
    """``rotate_quarter`` außerhalb [0, 3] → 400 (Schema ``ge=0, le=3``)."""
    src = _make_png_bytes(size=16)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=0.0, rotate_quarter=4)
    assert status == 400
    detail = json.loads(body).get("detail", "").lower()
    assert "rotate_quarter" in detail or "schema" in detail


# --- Fill_voids ---------------------------------------------------


def test_prep_reflect_default_bit_identical_to_v1(client: TestClient) -> None:
    """Default-``fill_voids`` (Feld nicht gesetzt) liefert exakt die heutige Antwort — Bestandsclients
    ohne Update bleiben unverändert.
    """
    src = _make_png_bytes(size=64, seed=23)
    status_a, body_a = _post_prep(client, source_bytes=src, rotate_deg=5.0)
    status_b, body_b = _post_prep(client, source_bytes=src, rotate_deg=5.0, fill_voids="reflect")
    assert status_a == 200
    assert status_b == 200
    assert body_a == body_b, "fill_voids='reflect' muss bit-identisch zum Default-Pfad sein"


def test_prep_lama_without_model_returns_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``fill_voids='lama'`` ohne installiertes Modell -> 503 mit Klartext."""
    from backend.utils import model_store

    def _raise(*_args: Any, **_kwargs: Any) -> Any:
        raise model_store.ModelNotAvailableError("kein Cache, kein Netz")

    monkeypatch.setattr(model_store, "load_lama_pipeline", _raise)
    src = _make_png_bytes(size=64, seed=29)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=4.0, fill_voids="lama")
    assert status == 503
    detail = json.loads(body).get("detail", "")
    assert "model_download" in detail.lower() or "modell" in detail.lower()


def test_prep_lama_with_mock_pipeline(client: TestClient) -> None:
    """Mock-Pipeline wird gerufen; Pixel innerhalb der Crop-Region (Maske
    ``0``) bleiben bit-identisch zum ``BORDER_CONSTANT=0``-rotierten Frame.

    Wir vergleichen den ``fill_voids='lama'``-Output mit dem Output, den
    :func:`apply_prep` direkt aus ``cv2.warpAffine`` mit ``BORDER_CONSTANT``
    liefert (Maske-komplementaere Region) — die LaMa-Füller-Pipeline darf
    dort nichts verändern (Hard-Copy-Property).
    """
    import cv2

    from backend.core.prep import _rotation_transform, compute_rotation_void_mask

    mock = _CountingLamaMock(fill_value=180)
    set_lama_factory(lambda: mock)

    src = _make_png_bytes(size=64, seed=37)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=6.0, fill_voids="lama")
    assert status == 200
    out_arr = np.array(Image.open(io.BytesIO(body)).convert("RGB"))

    src_arr = np.array(Image.open(io.BytesIO(src)).convert("RGB"))
    h, w = src_arr.shape[:2]
    # LaMa expandiert die Leinwand; Frame + Maske mit derselben expand=True-Geometrie
    # rekonstruieren wie apply_prep intern.
    matrix, out_w, out_h = _rotation_transform(h, w, 6.0, expand=True)
    rotated_const = cv2.warpAffine(
        src_arr,
        matrix,
        (out_w, out_h),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    mask = compute_rotation_void_mask((h, w), 6.0, expand=True)

    inside = mask == 0
    assert np.array_equal(out_arr[inside], rotated_const[inside]), (
        "Pixel außerhalb der Void-Maske dürfen vom LaMa-Pfad nicht "
        "verändert werden (Hard-Copy-Property)"
    )
    # Die Mock-Pipeline muss tatsächlich gerufen worden sein.
    assert mock.calls >= 1, "Mock-Pipeline wurde nicht gerufen"


def test_prep_lama_rotate_zero_skips_pipeline_load(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``fill_voids='lama'`` bei ``rotate_deg=0`` darf die Pipeline nicht
    laden — keine Voids, kein Lade-Aufwand, kein 503 bei fehlendem Modell.
    """
    from backend.utils import model_store

    def _raise(*_args: Any, **_kwargs: Any) -> Any:
        pytest.fail("load_lama_pipeline darf bei rotate_deg=0 nicht aufgerufen werden")

    monkeypatch.setattr(model_store, "load_lama_pipeline", _raise)
    src = _make_png_bytes(size=32, seed=41)
    status, body = _post_prep(
        client,
        source_bytes=src,
        rotate_deg=0.0,
        fill_voids="lama",
    )
    assert status == 200
    # rotate_deg=0 → Identity-Bypass: Original-Bytes 1:1 zurück (kein Crop).
    assert body == src
    img = Image.open(io.BytesIO(body))
    assert img.size == (32, 32)


# --- Fill_voids='mirror' ------------------------------------------


def test_prep_mirror_with_mock_pipeline(client: TestClient) -> None:
    """``fill_voids='mirror'`` ruft die LaMa-Pipeline und liefert die zum
    ``lama``-Pfad **deckungsgleiche** (expandierte) Bounding-Box.
    """
    from backend.core.prep import _rotation_transform

    mock = _CountingLamaMock(fill_value=180)
    set_lama_factory(lambda: mock)

    src = _make_png_bytes(size=128, seed=61)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=6.0, fill_voids="mirror")
    assert status == 200
    img = Image.open(io.BytesIO(body))
    _m, out_w, out_h = _rotation_transform(128, 128, 6.0, expand=True)
    assert img.size == (out_w, out_h), (
        "mirror-Output muss deckungsgleich zur lama-Bounding-Box sein"
    )
    assert mock.calls >= 1, "Mock-Pipeline wurde nicht gerufen"


def test_prep_mirror_without_model_returns_503(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``fill_voids='mirror'`` ohne installiertes Modell -> 503 (wie lama)."""
    from backend.utils import model_store

    def _raise(*_args: Any, **_kwargs: Any) -> Any:
        raise model_store.ModelNotAvailableError("kein Cache, kein Netz")

    monkeypatch.setattr(model_store, "load_lama_pipeline", _raise)
    src = _make_png_bytes(size=64, seed=63)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=4.0, fill_voids="mirror")
    assert status == 503
    detail = json.loads(body).get("detail", "")
    assert "model_download" in detail.lower() or "modell" in detail.lower()


def test_prep_mirror_rotate_zero_skips_pipeline_load(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``fill_voids='mirror'`` bei ``rotate_deg=0`` lädt die Pipeline nicht
    (keine Voids — Identity-Bypass, wie beim lama-Pfad).
    """
    from backend.utils import model_store

    def _raise(*_args: Any, **_kwargs: Any) -> Any:
        pytest.fail("load_lama_pipeline darf bei rotate_deg=0 nicht aufgerufen werden")

    monkeypatch.setattr(model_store, "load_lama_pipeline", _raise)
    src = _make_png_bytes(size=32, seed=67)
    status, body = _post_prep(
        client,
        source_bytes=src,
        rotate_deg=0.0,
        fill_voids="mirror",
    )
    assert status == 200
    # rotate_deg=0 → Identity-Bypass: Original-Bytes 1:1 zurück (kein Crop).
    assert body == src
    img = Image.open(io.BytesIO(body))
    assert img.size == (32, 32)


# --- Fill_voids='quilting' (ohne LaMa) ----------------------------


def test_prep_quilting_without_model_succeeds(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``fill_voids='quilting'`` braucht **kein** Modell — auch ohne LaMa-Cache
    liefert es 200 (anders als lama/mirror, die dort 503 geben) und ruft die
    Pipeline-Lade-Funktion nie auf.
    """
    from backend.core.prep import _rotation_transform
    from backend.utils import model_store

    def _fail(*_args: Any, **_kwargs: Any) -> Any:
        pytest.fail("quilting darf load_lama_pipeline nie aufrufen")

    monkeypatch.setattr(model_store, "load_lama_pipeline", _fail)
    src = _make_png_bytes(size=128, seed=71)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=6.0, fill_voids="quilting")
    assert status == 200, body
    img = Image.open(io.BytesIO(body))
    _m, out_w, out_h = _rotation_transform(128, 128, 6.0, expand=True)
    assert img.size == (out_w, out_h), (
        "quilting-Output muss deckungsgleich zur lama/mirror-Bounding-Box sein"
    )


# --- Source_path (Voll-Auflösungs-Pfad) --------------------------


def _write_png_file(path, w: int, h: int, seed: int = 0) -> None:
    """Schreibt ein ``w x h`` PNG nach ``path`` (anlegt Parent-Dir)."""
    from pathlib import Path as _Path

    p = _Path(path)
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)
    p.parent.mkdir(parents=True, exist_ok=True)
    Image.fromarray(arr, mode="RGB").save(p, format="PNG")


def _open_library(client: TestClient, folder) -> None:
    resp = client.post("/api/v1/library/open", json={"folder_path": str(folder)})
    assert resp.status_code == 200, resp.text


def _post_prep_source_path(
    client: TestClient,
    *,
    source_path: str,
    rotate_deg: float = 0.0,
    fill_voids: str | None = None,
) -> tuple[int, bytes]:
    """POST /prep ohne Upload-Blob, nur mit ``source_path`` im FormData."""
    params: dict[str, Any] = {"rotate_deg": rotate_deg}
    if fill_voids is not None:
        params["fill_voids"] = fill_voids
    response = client.post(
        "/api/v1/prep",
        data={"params": json.dumps(params), "source_path": source_path},
    )
    return response.status_code, response.content


def test_post_prep_source_path_loads_original(client: TestClient, tmp_path) -> None:
    """``source_path`` lädt die Datei in ihrer echten Auflösung (kein
    Thumbnail) und verarbeitet sie mit LaMa (Mock-Pipeline)."""
    library = tmp_path / "lib"
    sample = library / "dekor_xl.png"
    _write_png_file(sample, w=700, h=500, seed=5)
    _open_library(client, library)

    set_lama_factory(lambda: _CountingLamaMock(fill_value=180))
    status, body = _post_prep_source_path(
        client,
        source_path=str(sample),
        rotate_deg=6.0,
        fill_voids="lama",
    )
    assert status == 200, body
    img = Image.open(io.BytesIO(body))
    # Voll-Auflösung (kein 1024er-Thumbnail) UND Eck-Erhalt: die Leinwand wächst auf die gedrehte
    # Bounding-Box des 700x500-Originals.
    from backend.core.prep import _rotation_transform

    _matrix, out_w, out_h = _rotation_transform(500, 700, 6.0, expand=True)
    assert img.size == (out_w, out_h)
    assert out_w > 700 and out_h > 500


def test_post_prep_source_path_outside_root_rejected(client: TestClient, tmp_path) -> None:
    """Pfad außerhalb der Library-Wurzel → 400 (Path-Traversal-Schutz)."""
    library = tmp_path / "lib"
    library.mkdir(parents=True)
    _open_library(client, library)

    outside = tmp_path / "geheim" / "secret.png"
    _write_png_file(outside, w=64, h=64, seed=9)

    status, body = _post_prep_source_path(
        client,
        source_path=str(outside),
        rotate_deg=5.0,
        fill_voids="reflect",
    )
    assert status == 400
    assert "library-wurzel" in json.loads(body).get("detail", "").lower()


def test_post_prep_source_path_no_library_open(client: TestClient, tmp_path) -> None:
    """Keine Library geöffnet → klarer 400-Fehler."""
    sample = tmp_path / "irgendwo.png"
    _write_png_file(sample, w=64, h=64, seed=1)

    status, body = _post_prep_source_path(
        client,
        source_path=str(sample),
        rotate_deg=5.0,
        fill_voids="reflect",
    )
    assert status == 400
    assert "library" in json.loads(body).get("detail", "").lower()


def test_post_prep_upload_path_still_works(client: TestClient) -> None:
    """Ohne ``source_path`` bleibt der Upload-Blob-Pfad funktional
    (Regress-Schutz)."""
    src = _make_png_bytes(size=64, seed=51)
    status, body = _post_prep(client, source_bytes=src, rotate_deg=5.0)
    assert status == 200
    img = Image.open(io.BytesIO(body))
    assert img.size == (64, 64)


def _make_jpeg_bytes(size: int = 64, seed: int = 0) -> bytes:
    rng = np.random.default_rng(seed)
    arr = rng.integers(0, 256, size=(size, size, 3), dtype=np.uint8)
    buf = io.BytesIO()
    Image.fromarray(arr, mode="RGB").save(buf, format="JPEG", quality=90)
    return buf.getvalue()


def test_prep_identity_source_path_jpeg_content_type(client: TestClient, tmp_path) -> None:
    """Identity-Pfad (``rotate_deg=0``) etikettiert eine JPG-Library-Datei
    als ``image/jpeg`` — nicht pauschal ``image/png`` (sonst landen die
    durchgereichten Original-Bytes mit falschem Content-Type)."""
    library = tmp_path / "lib"
    sample = library / "dekor.jpg"
    sample.parent.mkdir(parents=True, exist_ok=True)
    sample.write_bytes(_make_jpeg_bytes(size=48, seed=3))

    _open_library(client, library)
    response = client.post(
        "/api/v1/prep",
        data={"params": json.dumps({"rotate_deg": 0.0}), "source_path": str(sample)},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/jpeg")
    # Identity = Bit-Identität: durchgereichte Bytes == Datei-Bytes.
    assert response.content == sample.read_bytes()


def test_prep_identity_upload_jpeg_content_type(client: TestClient) -> None:
    """Identity-Upload eines JPG-Blobs wird als ``image/jpeg`` ausgeliefert
    (Content-Type aus der ``filename``-Endung, nicht pauschal PNG)."""
    src = _make_jpeg_bytes(size=48, seed=4)
    response = client.post(
        "/api/v1/prep",
        files={"source": ("sample.jpg", src, "image/jpeg")},
        data={"params": json.dumps({"rotate_deg": 0.0})},
    )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/jpeg")
    assert response.content == src


# --- POST /prep-save (Render + Schreiben an Ziel-Pfad) ------------


def test_prep_save_writes_expected_slice_from_source_path(client: TestClient, tmp_path) -> None:
    """``/prep-save`` mit ``source_path`` + Crop schreibt voll-aufloesend den erwarteten Ausschnitt an
    ``save_path`` — pixelgleich zum Original-Slice. Antwort echo't Pfad + Größe."""
    library = tmp_path / "lib"
    sample = library / "marmor.png"
    _write_png_file(sample, w=64, h=64, seed=51)
    _open_library(client, sample.parent)

    out = tmp_path / "out" / "marmor_prep.png"
    resp = client.post(
        "/api/v1/prep-save",
        data={
            "save_path": str(out),
            "source_path": str(sample),
            "params": json.dumps(
                {"rotate_deg": 0.0, "crop": {"x": 0.5, "y": 0.5, "w": 0.5, "h": 0.5}}
            ),
        },
    )
    assert resp.status_code == 200, resp.text
    payload = resp.json()
    assert payload["saved_path"] == str(out)
    assert payload["bytes"] > 0
    assert out.is_file()

    out_arr = np.array(Image.open(out).convert("RGB"))
    src_arr = np.array(Image.open(sample).convert("RGB"))
    assert out_arr.shape[:2] == (32, 32)
    assert np.array_equal(out_arr, src_arr[32:64, 32:64])


def test_prep_save_format_follows_extension(client: TestClient, tmp_path) -> None:
    """Die Ziel-Endung bestimmt das Format: ``.jpg`` → JPEG, auch wenn der Render intern PNG-nah ist."""
    library = tmp_path / "lib"
    sample = library / "foto.jpg"
    _write_png_file(sample, w=48, h=48, seed=7)  # Pillow wählt Format über Endung
    _open_library(client, sample.parent)

    out = tmp_path / "kopie.jpg"
    resp = client.post(
        "/api/v1/prep-save",
        data={
            "save_path": str(out),
            "source_path": str(sample),
            "params": json.dumps({"rotate_deg": 3.0, "fill_voids": "reflect"}),
        },
    )
    assert resp.status_code == 200, resp.text
    with Image.open(out) as written:
        assert written.format == "JPEG"


def test_prep_save_bad_suffix_rejected(client: TestClient, tmp_path) -> None:
    """``save_path`` mit nicht-schreibbarer Endung → 400 (kein Render-Crash)."""
    library = tmp_path / "lib"
    sample = library / "x.png"
    _write_png_file(sample, w=32, h=32, seed=1)
    _open_library(client, sample.parent)

    resp = client.post(
        "/api/v1/prep-save",
        data={
            "save_path": str(tmp_path / "out.txt"),
            "source_path": str(sample),
            "params": json.dumps({"rotate_deg": 5.0}),
        },
    )
    assert resp.status_code == 400
    detail = resp.json().get("detail", "").lower()
    assert "endung" in detail or "suffix" in detail


def test_prep_save_rendered_upload_written_through(client: TestClient, tmp_path) -> None:
    """``rendered``-Upload wird unverändert durchgeschrieben: die geschriebenen Pixel sind identisch
    zu den hochgeladenen (PNG→PNG), ohne erneuten Render. ``params``/``source`` werden dabei nicht
    gebraucht."""
    rendered_bytes = _make_png_bytes(size=80, seed=123)
    out = tmp_path / "ergebnis.png"
    resp = client.post(
        "/api/v1/prep-save",
        data={"save_path": str(out)},
        files={"rendered": ("rendered.png", rendered_bytes, "image/png")},
    )
    assert resp.status_code == 200, resp.text
    assert out.is_file()
    written = np.array(Image.open(out).convert("RGB"))
    uploaded = np.array(Image.open(io.BytesIO(rendered_bytes)).convert("RGB"))
    assert np.array_equal(written, uploaded)


def test_prep_save_deterministic(client: TestClient, tmp_path) -> None:
    """Zwei identische ``/prep-save``-Aufrufe (reflect, Seed implizit über
    Quelle) schreiben bit-identische Dateien — Determinismus bleibt."""
    library = tmp_path / "lib"
    sample = library / "det.png"
    _write_png_file(sample, w=64, h=64, seed=99)
    _open_library(client, sample.parent)

    def _save(dest) -> None:
        resp = client.post(
            "/api/v1/prep-save",
            data={
                "save_path": str(dest),
                "source_path": str(sample),
                "params": json.dumps({"rotate_deg": 7.0, "fill_voids": "reflect"}),
            },
        )
        assert resp.status_code == 200, resp.text

    a = tmp_path / "a.png"
    b = tmp_path / "b.png"
    _save(a)
    _save(b)
    assert a.read_bytes() == b.read_bytes()


def test_prep_save_requires_params_or_rendered(client: TestClient, tmp_path) -> None:
    """Ohne ``rendered``-Upload UND ohne ``params`` → 400 (klare Meldung)."""
    resp = client.post(
        "/api/v1/prep-save",
        data={"save_path": str(tmp_path / "out.png")},
    )
    assert resp.status_code == 400
    assert "params" in resp.json().get("detail", "").lower()
