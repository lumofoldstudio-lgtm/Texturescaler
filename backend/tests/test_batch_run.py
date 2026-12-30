"""Tests für :func:`backend.core.batch.run`.

Integration auf einem 4-File-Mini-Setup (Fingerprint-Generatoren). Dünne Quilt-Targets
(``target_cm=(2, 2)``, ``dpi=72``) halten die Tests unter einer Sekunde pro Lauf.

Geprüfte Pfade:

* Happy-Path: 4 done, Resume-Datei nach Lauf gelöscht, Logfile mit
  4 ``[DONE]``-Zeilen.
* Skip: vorhandene Output-Datei ohne ``--overwrite`` → ``[SKIPPED]``-
  Eintrag.
* Overwrite: dasselbe mit ``overwrite=True`` → 4 done.
* Failure: 0-Byte-PNG als Fixture → ``[FAILED]``-Eintrag, Hauptlauf
  läuft weiter, Resume gelöscht.
* Resume-Round-Trip: Lauf wird via ``signal.raise_signal(SIGINT)`` im
  Progress-Hook unterbrochen; Resume bleibt; zweiter ``run()`` ohne
  ``rebuild`` rechnet die restlichen Files (Resume gelöscht).
* Rebuild: ignoriert vorhandene Resume-Datei.
* Korrupte Resume ohne Rebuild → :class:`BatchError`.
"""

from __future__ import annotations

import json
import signal
from pathlib import Path

import pytest

from backend.core.batch import (
    LOG_FILENAME,
    RESUME_FILENAME,
    RESUME_SCHEMA_VERSION,
    BatchError,
    build_job,
    run,
)
from backend.tests._fingerprint_sample_generators import (
    make_marble_a,
    make_marble_b,
    make_wood_a,
    make_wood_b,
)

# Kleine Targets, damit ``quilt()`` in unter einer Sekunde durchläuft — Source 256²
# (Fingerprint-Samples), Target ``cm_to_px(2, 72) = 57 px``. Bei DPI 72 bleibt
# ``default_patch_px(72) = 170 px``; quilt() canvased intern auf ≥ patch_px und cropped dann auf
# target_px.
_TARGET_CM = (2, 2)
_DPI = 72
_SEED = 0


@pytest.fixture
def src_folder(tmp_path: Path) -> Path:
    src = tmp_path / "src"
    src.mkdir()
    make_marble_a(src)
    make_marble_b(src)
    make_wood_a(src)
    make_wood_b(src)
    return src


@pytest.fixture
def out_folder(tmp_path: Path) -> Path:
    out = tmp_path / "out"
    out.mkdir()
    return out


def _make_job(src: Path, out: Path, *, overwrite: bool = False):
    return build_job(
        src,
        out,
        source_cm=(60, 60),
        target_cm=_TARGET_CM,
        dpi=_DPI,
        seed=_SEED,
        output_format="png",
        use_filename_pattern=False,
        overwrite=overwrite,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=6.0,
    )


# --- Happy Path --------------------------------------------------------------


def test_run_happy_path_processes_all_files(src_folder: Path, out_folder: Path) -> None:
    job = _make_job(src_folder, out_folder)
    result = run(job)

    assert result.done_count == 4
    assert result.skipped_count == 0
    assert result.failed_count == 0
    assert result.interrupted is False

    # Output-Dateien existieren.
    expected = {
        "marble_a_2x2cm.png",
        "marble_b_2x2cm.png",
        "wood_a_2x2cm.png",
        "wood_b_2x2cm.png",
    }
    actual = {p.name for p in out_folder.iterdir() if p.suffix == ".png"}
    assert expected.issubset(actual)

    # Resume-Datei nach vollständigem Lauf gelöscht.
    assert not (out_folder / RESUME_FILENAME).exists()

    # Logfile existiert und enthält 4 [DONE]-Zeilen.
    log_text = (out_folder / LOG_FILENAME).read_text(encoding="utf-8")
    assert log_text.count("[DONE]") == 4
    assert "Lauf gestartet" in log_text
    assert "Lauf beendet" in log_text


def test_run_progress_callback_fires_per_file(src_folder: Path, out_folder: Path) -> None:
    job = _make_job(src_folder, out_folder)
    calls: list[tuple[int, int]] = []
    run(job, on_progress=lambda d, t: calls.append((d, t)))
    assert calls == [(1, 4), (2, 4), (3, 4), (4, 4)]


# --- Skip / Overwrite -------------------------------------------------------


def test_run_skips_existing_output_without_overwrite(src_folder: Path, out_folder: Path) -> None:
    """Vorhandener Output ohne ``--overwrite`` → 1 skipped, 3 done."""
    (out_folder / "marble_a_2x2cm.png").write_bytes(b"placeholder")
    job = _make_job(src_folder, out_folder, overwrite=False)
    result = run(job)

    assert result.done_count == 3
    assert result.skipped_count == 1
    assert result.failed_count == 0

    log_text = (out_folder / LOG_FILENAME).read_text(encoding="utf-8")
    assert "[SKIPPED]" in log_text
    assert log_text.count("[DONE]") == 3
    # Resume gelöscht (vollständiger Lauf).
    assert not (out_folder / RESUME_FILENAME).exists()


def test_run_overwrite_replaces_existing(src_folder: Path, out_folder: Path) -> None:
    """``overwrite=True`` bricht den Skip auf — 4 done."""
    target = out_folder / "marble_a_2x2cm.png"
    target.write_bytes(b"placeholder")
    placeholder_size = target.stat().st_size
    job = _make_job(src_folder, out_folder, overwrite=True)
    result = run(job)

    assert result.done_count == 4
    assert result.skipped_count == 0
    # Datei wurde überschrieben (eine echte PNG ist deutlich größer als 11 Byte).
    assert target.stat().st_size != placeholder_size


# --- Failure ----------------------------------------------------------------


def test_run_failure_logs_and_continues(src_folder: Path, out_folder: Path) -> None:
    """0-Byte-PNG als Fixture → ``[FAILED]``-Zeile, Hauptlauf läuft weiter."""
    (src_folder / "broken.png").write_bytes(b"")
    job = _make_job(src_folder, out_folder)
    result = run(job)

    assert result.done_count == 4
    assert result.failed_count == 1
    assert result.skipped_count == 0
    assert result.interrupted is False

    log_text = (out_folder / LOG_FILENAME).read_text(encoding="utf-8")
    assert "[FAILED]" in log_text
    assert "broken.png" in log_text
    # Resume gelöscht (vollständiger Lauf, auch mit failed-Eintrag).
    assert not (out_folder / RESUME_FILENAME).exists()


# --- Resume-Round-Trip via SIGINT --------------------------------------------


def test_run_interrupts_on_sigint_and_keeps_resume(src_folder: Path, out_folder: Path) -> None:
    """Erster Lauf wird nach dem ersten File via SIGINT unterbrochen.

    SIGINT wird aus ``on_progress`` über :func:`signal.raise_signal`
    eingespeist — das ist plattformübergreifend ab Python 3.8 stabil.
    """
    job = _make_job(src_folder, out_folder)

    def cb(done: int, total: int) -> None:  # noqa: ARG001
        if done == 1:
            signal.raise_signal(signal.SIGINT)

    result = run(job, on_progress=cb)

    assert result.done_count == 1
    assert result.interrupted is True
    # Resume-Datei bleibt liegen.
    resume_path = out_folder / RESUME_FILENAME
    assert resume_path.is_file()
    data = json.loads(resume_path.read_text(encoding="utf-8"))
    done_entries = [k for k, v in data["entries"].items() if v["status"] == "done"]
    assert len(done_entries) == 1


def test_run_resume_completes_remaining_files(src_folder: Path, out_folder: Path) -> None:
    """Zweiter ``run()`` nach Interrupt rechnet nur die fehlenden Files."""
    job = _make_job(src_folder, out_folder)

    triggered = {"yes": False}

    def cb(done: int, total: int) -> None:  # noqa: ARG001
        if done == 1 and not triggered["yes"]:
            triggered["yes"] = True
            signal.raise_signal(signal.SIGINT)

    first = run(job, on_progress=cb)
    assert first.interrupted is True
    assert first.done_count == 1

    # Zweiter Lauf — kein Trigger, soll regulär durchlaufen.
    second = run(job)
    # 3 weitere Files; das erste war bereits done und wird per Resume-Skip
    # übersprungen (kein Counter-Increment).
    assert second.done_count == 3
    assert second.interrupted is False
    assert not (out_folder / RESUME_FILENAME).exists()


# --- Rebuild ----------------------------------------------------------------


def test_run_rebuild_ignores_existing_resume(src_folder: Path, out_folder: Path) -> None:
    """``rebuild=True`` → vorhandene Resume-Datei wird ignoriert, alle 4 neu."""
    # Pre-write eine Resume-Datei mit einem ``done``-Eintrag.
    pre = {
        "schema_version": RESUME_SCHEMA_VERSION,
        "started_at": "2026-05-10T12:00:00Z",
        "updated_at": "2026-05-10T12:00:00Z",
        "output_folder": str(out_folder),
        "entries": {
            "marble_a.png": {
                "status": "done",
                "output_relative_path": "marble_a_2x2cm.png",
                "error": None,
                "finished_at": "2026-05-10T12:00:00Z",
            }
        },
    }
    (out_folder / RESUME_FILENAME).write_text(json.dumps(pre), encoding="utf-8")

    job = _make_job(src_folder, out_folder)
    result = run(job, rebuild=True)

    assert result.done_count == 4
    # Resume nach vollständigem Lauf gelöscht.
    assert not (out_folder / RESUME_FILENAME).exists()


# --- Korrupte Resume --------------------------------------------------------


def test_run_corrupt_resume_without_rebuild_raises(src_folder: Path, out_folder: Path) -> None:
    """Korrupte Resume-Datei ohne ``rebuild`` → :class:`BatchError`."""
    (out_folder / RESUME_FILENAME).write_text("{kein json", encoding="utf-8")
    job = _make_job(src_folder, out_folder)
    with pytest.raises(BatchError, match="JSON"):
        run(job)


def test_run_schema_drift_resume_without_rebuild_raises(src_folder: Path, out_folder: Path) -> None:
    bad = {
        "schema_version": 99,
        "started_at": "x",
        "updated_at": "x",
        "output_folder": "/x",
        "entries": {},
    }
    (out_folder / RESUME_FILENAME).write_text(json.dumps(bad), encoding="utf-8")
    job = _make_job(src_folder, out_folder)
    with pytest.raises(BatchError, match="schema_version"):
        run(job)


def test_run_corrupt_resume_with_rebuild_recovers(src_folder: Path, out_folder: Path) -> None:
    """``rebuild=True`` umgeht den Korrupt-Resume-Pfad."""
    (out_folder / RESUME_FILENAME).write_text("{kein json", encoding="utf-8")
    job = _make_job(src_folder, out_folder)
    result = run(job, rebuild=True)
    assert result.done_count == 4
    assert not (out_folder / RESUME_FILENAME).exists()


# --- Logfile-Append ----------------------------------------------------


def test_run_appends_to_existing_log(src_folder: Path, out_folder: Path) -> None:
    """Zweiter Lauf hängt Zeilen unten an, überschreibt das Log nicht."""
    pre_line = "=== Vor-bestehender Eintrag ===\n"
    (out_folder / LOG_FILENAME).write_text(pre_line, encoding="utf-8")
    job = _make_job(src_folder, out_folder)
    run(job)
    content = (out_folder / LOG_FILENAME).read_text(encoding="utf-8")
    assert content.startswith(pre_line)
    assert "[DONE]" in content


# --- `patch_cm` aus dem Entry an `default_patch_px` ---------------------


def test_process_entry_threads_patch_cm_to_default_patch_px(
    src_folder: Path,
    out_folder: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """``_process_entry`` reicht ``entry.patch_cm`` als kwarg an
    :func:`backend.core.quilting.default_patch_px` weiter.

    Spy ersetzt ``default_patch_px`` im Batch-Modul und protokolliert die
    Call-Args; die echte Funktion wird weiter aufgerufen, damit
    :func:`quilt` ein valides ``patch_px`` bekommt und der Hot-Path
    durchläuft.
    """
    from backend.core import batch as batch_mod

    captured: list[dict[str, object]] = []
    real_fn = batch_mod.default_patch_px

    def spy(dpi: int, *, patch_cm: float = 6.0) -> int:
        captured.append({"dpi": dpi, "patch_cm": patch_cm})
        return real_fn(dpi, patch_cm=patch_cm)

    monkeypatch.setattr(batch_mod, "default_patch_px", spy)

    job = build_job(
        src_folder,
        out_folder,
        source_cm=(60, 60),
        target_cm=_TARGET_CM,
        dpi=_DPI,
        seed=_SEED,
        output_format="png",
        use_filename_pattern=False,
        overwrite=False,
        tolerance=0.1,
        num_candidates=50,
        patch_cm=4.0,
    )
    batch_mod._process_entry(job.entries[0])

    assert len(captured) == 1
    assert captured[0]["patch_cm"] == 4.0
    assert captured[0]["dpi"] == _DPI
