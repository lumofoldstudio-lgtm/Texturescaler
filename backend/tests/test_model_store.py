"""Unit-Tests für :mod:`backend.utils.model_store`.

Die externen Libs (``huggingface_hub``, ``onnxruntime``) sind installiert,
werden in den Tests aber via ``monkeypatch.setattr`` auf Modul-Ebene
ersetzt. Damit sind die Tests in < 1 s grün und brauchen weder Netz noch
ein echtes Modell.

Was hier getestet wird:

- **Cache-Helfer** (``_bundle_is_present``, ``_compute_bundle_sha256``,
  ``_bundle_sha_pinned``): Deterministischer SHA + Pin-Erkennung.
- **Label-Progress** (``_label_progress``): Einzel-Phase mit Clamping.
- **Lizenz-Check offline** (``_verify_apache_license``): Apache-2.0-
  Substring-Match, klare Fehlermeldung bei Mismatch — Defensive für
  pre-seeded Caches, im Standard-Flow wird der HF-API-Check genutzt.
- **``load_lama_pipeline``-Orchestrierung**: Cache-Hit (mit/ohne Pin),
  Cache-Miss-Full-Flow (Lizenz-API → Download → SHA-Pin → Load),
  Fehler-Pfade (Offline, Lizenz-Mismatch, Pin-Mismatch).

Nicht hier getestet: das tatsächliche Pipeline-Loading — das prüft
die Sanity-Suite gegen die geladene Pipeline (Tests mit
``@pytest.mark.ai``).
"""

from __future__ import annotations

import hashlib
import logging
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from backend.utils import model_store
from backend.utils.model_store import (
    ModelNotAvailableError,
    _bundle_is_present,
    _bundle_sha_pinned,
    _compute_bundle_sha256,
    _label_progress,
    _verify_apache_license,
    load_lama_pipeline,
)

# --- Test-Helfer ------------------------------------------------------------


def _write_bundle(bundle_dir: Path, files: dict[str, bytes]) -> None:
    bundle_dir.mkdir(parents=True, exist_ok=True)
    for rel, payload in files.items():
        target = bundle_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(payload)


# --- _bundle_is_present + _compute_bundle_sha256 -----------------------------


def test_bundle_is_present_false_for_missing_dir(tmp_path: Path) -> None:
    assert _bundle_is_present(tmp_path / "does-not-exist") is False


def test_bundle_is_present_false_without_onnx(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    bundle.mkdir()
    (bundle / "README.md").write_text("no onnx here")
    assert _bundle_is_present(bundle) is False


def test_bundle_is_present_true_with_onnx(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    _write_bundle(bundle, {"model.onnx": b"fake-onnx"})
    assert _bundle_is_present(bundle) is True


def test_compute_bundle_sha256_is_deterministic_across_dirs(tmp_path: Path) -> None:
    files = {
        "model.onnx": b"fake-onnx-bytes",
        "metadata.json": b'{"name": "lama"}',
    }
    bundle_a = tmp_path / "a"
    bundle_b = tmp_path / "b"
    _write_bundle(bundle_a, files)
    _write_bundle(bundle_b, files)

    assert _compute_bundle_sha256(bundle_a) == _compute_bundle_sha256(bundle_b)


def test_compute_bundle_sha256_changes_with_content(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    _write_bundle(bundle, {"model.onnx": b"v1"})
    sha_v1 = _compute_bundle_sha256(bundle)

    (bundle / "model.onnx").write_bytes(b"v2")
    sha_v2 = _compute_bundle_sha256(bundle)

    assert sha_v1 != sha_v2


def test_compute_bundle_sha256_changes_with_file_rename(tmp_path: Path) -> None:
    """Pfad-Beimischung schützt gegen Reorder-Kollisionen: identischer
    Content, aber unter anderem Dateinamen → andere SHA."""
    bundle_a = tmp_path / "a"
    bundle_b = tmp_path / "b"
    _write_bundle(bundle_a, {"foo.onnx": b"same-payload"})
    _write_bundle(bundle_b, {"bar.onnx": b"same-payload"})
    assert _compute_bundle_sha256(bundle_a) != _compute_bundle_sha256(bundle_b)


def test_compute_bundle_sha256_returns_hex_digest(tmp_path: Path) -> None:
    bundle = tmp_path / "bundle"
    _write_bundle(bundle, {"x.onnx": b"y"})
    sha = _compute_bundle_sha256(bundle)
    assert len(sha) == 64  # SHA256 hex
    int(sha, 16)  # parsen muss klappen


def test_compute_bundle_sha256_matches_manual_reference(tmp_path: Path) -> None:
    """Sicherheitsnetz gegen versehentliche Algorithmus-Änderung am
    SHA-Berechner. Wir bauen ein 2-Datei-Bundle und vergleichen gegen
    einen manuell berechneten Hash mit derselben Reihenfolge/Beimischung."""
    bundle = tmp_path / "ref"
    _write_bundle(
        bundle,
        {
            "model.onnx": b"a",
            "config/metadata.json": b"b",
        },
    )

    hasher = hashlib.sha256()
    for rel, payload in [
        ("config/metadata.json", b"b"),
        ("model.onnx", b"a"),
    ]:
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        hasher.update(payload)
    expected = hasher.hexdigest()

    assert _compute_bundle_sha256(bundle) == expected


# --- Pin-Helfer --------------------------------------------------------------


def test_bundle_sha_pinned_false_for_none(monkeypatch) -> None:
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    assert _bundle_sha_pinned() is False


def test_bundle_sha_pinned_true_for_real_sha(monkeypatch) -> None:
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", "a" * 64)
    assert _bundle_sha_pinned() is True


# --- _label_progress ---------------------------------------------------------


def test_label_progress_passes_label_and_fraction() -> None:
    received: list[tuple[float, str]] = []
    inner = _label_progress(lambda f, m: received.append((f, m)), label="Download")
    assert inner is not None
    inner(0.0)
    inner(0.42)
    inner(1.0)
    assert received == [(0.0, "Download"), (0.42, "Download"), (1.0, "Download")]


def test_label_progress_clamps_out_of_range() -> None:
    received: list[float] = []
    inner = _label_progress(lambda f, _m: received.append(f), label="x")
    assert inner is not None
    inner(-0.5)  # clamp → 0.0
    inner(1.5)  # clamp → 1.0
    assert received == [0.0, 1.0]


def test_label_progress_none_outer_returns_none() -> None:
    assert _label_progress(None, label="x") is None


# --- _verify_apache_license (offline-Fallback) ------------------------------


def test_verify_apache_license_accepts_apache_text(tmp_path: Path) -> None:
    (tmp_path / "LICENSE").write_text("Apache License\nVersion 2.0, January 2004\n...")
    _verify_apache_license(tmp_path)  # darf nicht werfen


def test_verify_apache_license_accepts_short_apache_2_0(tmp_path: Path) -> None:
    (tmp_path / "LICENSE.txt").write_text("Licensed under Apache-2.0")
    _verify_apache_license(tmp_path)  # darf nicht werfen


def test_verify_apache_license_rejects_other_license(tmp_path: Path) -> None:
    (tmp_path / "LICENSE").write_text("Creative Commons CC-BY-NC 4.0 — non-commercial only")
    with pytest.raises(ModelNotAvailableError, match="nicht Apache 2.0"):
        _verify_apache_license(tmp_path)


def test_verify_apache_license_rejects_missing_license(tmp_path: Path) -> None:
    with pytest.raises(ModelNotAvailableError, match="keine LICENSE"):
        _verify_apache_license(tmp_path)


# --- load_lama_pipeline: Cache-Hit-Pfad --------------------------------------


@pytest.fixture
def _bundle_in_cache(tmp_path: Path) -> Path:
    """Schreibt ein Minimal-Bundle in den Cache und liefert den Cache-Root."""
    bundle_dir = tmp_path / model_store.BUNDLE_SUBDIR
    _write_bundle(bundle_dir, {"lama_fp32.onnx": b"cached-onnx"})
    return tmp_path


def test_load_lama_pipeline_cache_hit_skips_download(_bundle_in_cache: Path, monkeypatch) -> None:
    """Cache-Hit lädt direkt — Seams für Lizenz-API/Download werden gar
    nicht aufgerufen (würden ohne Mock real-tun-wollen)."""

    def _fail_seam(*args, **kwargs):
        pytest.fail(f"Seam aufgerufen, obwohl Cache-Hit erwartet: {args}, {kwargs}")

    monkeypatch.setattr(model_store, "_verify_apache_license_hf", _fail_seam)
    monkeypatch.setattr(model_store, "_download_onnx_bundle", _fail_seam)
    monkeypatch.setattr(
        model_store,
        "_load_onnx_pipeline",
        lambda d: SimpleNamespace(loaded_from=d),
    )
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)

    pipeline = load_lama_pipeline(cache_dir=_bundle_in_cache)
    assert pipeline.loaded_from == _bundle_in_cache / model_store.BUNDLE_SUBDIR


def test_load_lama_pipeline_cache_hit_without_pin_logs_warning(
    _bundle_in_cache: Path, monkeypatch, caplog
) -> None:
    """Pin = None → Cache wird geladen, aber Warnung im Log."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    monkeypatch.setattr(model_store, "_load_onnx_pipeline", lambda d: object())

    with caplog.at_level(logging.WARNING, logger="backend.utils.model_store"):
        load_lama_pipeline(cache_dir=_bundle_in_cache)

    assert any("Pin nicht gesetzt" in rec.getMessage() for rec in caplog.records), [
        rec.getMessage() for rec in caplog.records
    ]


def test_load_lama_pipeline_cache_hit_with_pin_match_loads(
    _bundle_in_cache: Path, monkeypatch
) -> None:
    """Pin gesetzt und Bundle-SHA matched → laden ohne Exception."""
    bundle_dir = _bundle_in_cache / model_store.BUNDLE_SUBDIR
    real_sha = _compute_bundle_sha256(bundle_dir)
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", real_sha)
    monkeypatch.setattr(model_store, "_load_onnx_pipeline", lambda d: SimpleNamespace(ok=True))

    pipeline = load_lama_pipeline(cache_dir=_bundle_in_cache)
    assert pipeline.ok is True


def test_load_lama_pipeline_cache_hit_with_pin_mismatch_raises(
    _bundle_in_cache: Path, monkeypatch
) -> None:
    """Pin gesetzt, aber Bundle-SHA stimmt nicht → ModelNotAvailableError
    mit Klartext-Pfad auf den Cache."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", "0" * 64)
    monkeypatch.setattr(
        model_store,
        "_load_onnx_pipeline",
        lambda d: pytest.fail("darf nicht geladen werden bei SHA-Mismatch"),
    )

    with pytest.raises(ModelNotAvailableError, match="SHA"):
        load_lama_pipeline(cache_dir=_bundle_in_cache)


# --- load_lama_pipeline: Cache-Miss + Full-Flow ------------------------------


def _install_full_flow_fakes(
    monkeypatch,
    call_log: list[str],
    *,
    bundle_files: dict[str, bytes] | None = None,
    download_progress: list[float] | None = None,
    license_ok: bool = True,
) -> None:
    """Installiert Fakes für alle Seams und protokolliert Aufruf-Reihenfolge."""
    bundle_files = bundle_files or {"lama_fp32.onnx": b"freshly-downloaded"}

    def _fake_license(repo_id: str) -> None:
        call_log.append("license")
        if not license_ok:
            raise ModelNotAvailableError(f"Lizenz für {repo_id} nicht ok (Test-Fake)")

    def _fake_download(*, repo_id, filename, revision, dest, progress_cb=None):
        call_log.append("download")
        _write_bundle(dest, bundle_files)
        if download_progress is not None and progress_cb is not None:
            for f in download_progress:
                progress_cb(f)

    def _fake_load_onnx(bundle_dir):
        call_log.append("load_onnx")
        return SimpleNamespace(loaded_from=bundle_dir)

    monkeypatch.setattr(model_store, "_verify_apache_license_hf", _fake_license)
    monkeypatch.setattr(model_store, "_download_onnx_bundle", _fake_download)
    monkeypatch.setattr(model_store, "_load_onnx_pipeline", _fake_load_onnx)


def test_load_lama_pipeline_cache_miss_runs_full_flow_in_order(tmp_path: Path, monkeypatch) -> None:
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    call_log: list[str] = []
    _install_full_flow_fakes(monkeypatch, call_log)

    pipeline = load_lama_pipeline(cache_dir=tmp_path)

    assert call_log == ["license", "download", "load_onnx"]
    assert pipeline.loaded_from == tmp_path / model_store.BUNDLE_SUBDIR


def test_load_lama_pipeline_cache_miss_logs_first_build_sha(
    tmp_path: Path, monkeypatch, caplog
) -> None:
    """Pin = None → SHA wird zur manuellen Übernahme geloggt."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    call_log: list[str] = []
    _install_full_flow_fakes(monkeypatch, call_log)

    with caplog.at_level(logging.WARNING, logger="backend.utils.model_store"):
        load_lama_pipeline(cache_dir=tmp_path)

    bundle = tmp_path / model_store.BUNDLE_SUBDIR
    expected_sha = _compute_bundle_sha256(bundle)
    erst_build_records = [
        rec.getMessage() for rec in caplog.records if "Erst-Build" in rec.getMessage()
    ]
    assert erst_build_records, caplog.records
    assert any(expected_sha in msg for msg in erst_build_records)


def test_load_lama_pipeline_cache_miss_progress_callback_single_phase(
    tmp_path: Path, monkeypatch
) -> None:
    """Werte werden 1:1 mit dem Klartext-Label durchgereicht."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    received: list[tuple[float, str]] = []
    call_log: list[str] = []
    _install_full_flow_fakes(
        monkeypatch,
        call_log,
        download_progress=[0.0, 0.5, 1.0],
    )

    load_lama_pipeline(progress_cb=lambda f, m: received.append((f, m)), cache_dir=tmp_path)

    assert (0.0, "Schritt 1/1: Modell-Download") in received
    assert (0.5, "Schritt 1/1: Modell-Download") in received
    assert (1.0, "Schritt 1/1: Modell-Download") in received


def test_load_lama_pipeline_cache_miss_with_pin_mismatch_raises(
    tmp_path: Path, monkeypatch
) -> None:
    """Pin gesetzt, aber frisch geladenes Bundle hat andere SHA →
    ModelNotAvailableError mit Hinweis auf Pin/Repo-Variante."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", "0" * 64)
    call_log: list[str] = []
    _install_full_flow_fakes(monkeypatch, call_log)

    with pytest.raises(ModelNotAvailableError, match="Pin"):
        load_lama_pipeline(cache_dir=tmp_path)

    # Pipeline-Load wurde nicht erreicht.
    assert "load_onnx" not in call_log


# --- load_lama_pipeline: Fehlerpfade ----------------------------------------


def test_load_lama_pipeline_offline_raises_model_not_available(tmp_path: Path, monkeypatch) -> None:
    """Lizenz-API-Call wirft generische Exception → wird in
    ModelNotAvailableError mit Connectivity-Hinweis eingepackt."""

    def _offline(repo_id: str) -> None:
        raise OSError("Network unreachable")

    monkeypatch.setattr(model_store, "_verify_apache_license_hf", _offline)
    monkeypatch.setattr(
        model_store,
        "_download_onnx_bundle",
        lambda **_k: pytest.fail("Download bei Offline-Lizenz-Check nicht erreicht"),
    )

    with pytest.raises(ModelNotAvailableError, match="Lizenz-Verifikation"):
        load_lama_pipeline(cache_dir=tmp_path)


def test_load_lama_pipeline_license_mismatch_raises(tmp_path: Path, monkeypatch) -> None:
    """HF-Card-Lizenz ist nicht Apache 2.0 → ModelNotAvailableError,
    Download wird nicht erreicht."""

    call_log: list[str] = []
    _install_full_flow_fakes(monkeypatch, call_log, license_ok=False)

    with pytest.raises(ModelNotAvailableError, match="Lizenz"):
        load_lama_pipeline(cache_dir=tmp_path)

    assert "download" not in call_log


def test_load_lama_pipeline_download_failure_raises_model_not_available(
    tmp_path: Path, monkeypatch
) -> None:
    def _ok_license(repo_id: str) -> None:
        pass

    def _broken_download(**_kwargs):
        raise RuntimeError("HF returned 502")

    monkeypatch.setattr(model_store, "_verify_apache_license_hf", _ok_license)
    monkeypatch.setattr(model_store, "_download_onnx_bundle", _broken_download)
    monkeypatch.setattr(
        model_store,
        "_load_onnx_pipeline",
        lambda d: pytest.fail("nicht erreicht erwartet"),
    )

    with pytest.raises(ModelNotAvailableError, match="Onnx-Bundle-Download"):
        load_lama_pipeline(cache_dir=tmp_path)


def test_load_lama_pipeline_passes_pinned_revision_to_download(tmp_path: Path, monkeypatch) -> None:
    """Wenn LAMA_ONNX_COMMIT gesetzt, wird der konkrete SHA als
    ``revision=`` durchgereicht."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_COMMIT", "deadbeef" * 5)
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    seen_revisions: list[Any] = []

    def _ok_license(repo_id: str) -> None:
        pass

    def _capture_download(*, repo_id, filename, revision, dest, progress_cb=None):
        seen_revisions.append(revision)
        _write_bundle(dest, {filename: b"x"})

    monkeypatch.setattr(model_store, "_verify_apache_license_hf", _ok_license)
    monkeypatch.setattr(model_store, "_download_onnx_bundle", _capture_download)
    monkeypatch.setattr(model_store, "_load_onnx_pipeline", lambda d: SimpleNamespace())

    load_lama_pipeline(cache_dir=tmp_path)
    assert seen_revisions == ["deadbeef" * 5]


def test_load_lama_pipeline_passes_none_revision_when_unpinned(tmp_path: Path, monkeypatch) -> None:
    """Default-Pin (``None``) → ``revision=None`` an HF (HF-„HEAD"-Fallback)."""
    monkeypatch.setattr(model_store, "LAMA_ONNX_COMMIT", None)
    monkeypatch.setattr(model_store, "LAMA_ONNX_FP32_BUNDLE_SHA256", None)
    seen_revisions: list[Any] = []

    def _ok_license(repo_id: str) -> None:
        pass

    def _capture_download(*, repo_id, filename, revision, dest, progress_cb=None):
        seen_revisions.append(revision)
        _write_bundle(dest, {filename: b"x"})

    monkeypatch.setattr(model_store, "_verify_apache_license_hf", _ok_license)
    monkeypatch.setattr(model_store, "_download_onnx_bundle", _capture_download)
    monkeypatch.setattr(model_store, "_load_onnx_pipeline", lambda d: SimpleNamespace())

    load_lama_pipeline(cache_dir=tmp_path)
    assert seen_revisions == [None]
