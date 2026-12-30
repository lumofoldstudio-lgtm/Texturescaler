"""Unit-Tests für ``backend.api.jobs.JobRegistry``.

In-Process, kein FastAPI. Pro Test wird ``reset_registry`` aufgerufen, um Singleton-State-Leakage
zwischen Tests auszuschliessen.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from backend.api.jobs import emit_done, emit_progress, get_registry, reset_registry
from backend.api.schemas.jobs import (
    CancelledEvent,
    DoneEvent,
    ErrorEvent,
    JobStatus,
    ProgressEvent,
    ServerEvent,
)
from backend.core import OperationCancelledError


@pytest.fixture(autouse=True)
def _reset_registry_per_test() -> None:
    reset_registry()
    yield
    reset_registry()


def _fast_done_worker(
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Minimaler Worker, der zwei Progress-Ticks und ein DoneEvent emittiert."""
    del cancel_token  # nicht genutzt im Fast-Path
    emit_progress(progress_cb, current=1, total=2, phase="fast")
    emit_progress(progress_cb, current=2, total=2, phase="fast")
    emit_done(
        progress_cb,
        get_registry(),
        job_id,
        preview_url=f"/api/v1/preview/{job_id}",
        result_url=f"/api/v1/download/{job_id}",
    )


def _cancellable_worker(
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Worker, der bis zu 1000 Ticks dreht und auf Cancel reagiert."""
    del job_id
    for i in range(1000):
        if cancel_token.is_set():
            raise OperationCancelledError(f"abgebrochen bei tick {i}")
        emit_progress(progress_cb, current=i, total=1000, phase="loop")
        time.sleep(0.005)


def _failing_worker(
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Worker, der absichtlich eine Exception wirft."""
    del job_id, progress_cb, cancel_token
    raise RuntimeError("absichtlicher Fehler")


def test_submit_returns_uuid4_hex_and_creates_record() -> None:
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    # UUID4 als hex: 32 Zeichen, nur 0-9 a-f, kein Dash.
    assert len(job_id) == 32
    assert all(c in "0123456789abcdef" for c in job_id)
    record = registry.get(job_id)
    assert record is not None
    assert record.future is not None


def test_submit_runs_worker_to_done_state() -> None:
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    # Pool hat den Worker beendet, finalize ist im selben Thread gelaufen.
    assert record.status == JobStatus.DONE
    assert isinstance(record.final_event, DoneEvent)


def test_cancel_sets_token_and_finalizes_worker() -> None:
    registry = get_registry()
    job_id = registry.submit(_cancellable_worker)
    # Kurz warten, damit der Worker läuft, dann cancel.
    time.sleep(0.05)
    assert registry.cancel(job_id) is True
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    assert record.status == JobStatus.CANCELLED
    assert isinstance(record.final_event, CancelledEvent)


def test_cancel_unknown_job_returns_false() -> None:
    assert get_registry().cancel("does-not-exist") is False


def test_failing_worker_yields_error_event_with_problem_detail() -> None:
    registry = get_registry()
    job_id = registry.submit(_failing_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    assert record.status == JobStatus.ERROR
    assert isinstance(record.final_event, ErrorEvent)
    assert record.final_event.problem.status == 500
    assert "RuntimeError" in record.final_event.problem.detail


def test_touch_updates_last_access() -> None:
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)

    record.last_access = 0.0
    assert registry.touch(job_id) is True
    assert record.last_access > 0.0


def test_touch_unknown_job_returns_false() -> None:
    assert get_registry().touch("does-not-exist") is False


def test_cleanup_expired_removes_done_jobs_past_idle_threshold() -> None:
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)

    # ``last_access`` weit in die Vergangenheit setzen, dann mit kurzem
    # Idle-Schwellwert räumen.
    record.last_access -= 7200
    removed = registry.cleanup_expired(idle_seconds=3600)
    assert job_id in removed
    assert registry.get(job_id) is None


def test_cleanup_expired_keeps_recent_jobs() -> None:
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)

    removed = registry.cleanup_expired(idle_seconds=3600)
    assert removed == []
    assert registry.get(job_id) is not None


def test_cleanup_expired_skips_active_jobs_even_if_idle() -> None:
    registry = get_registry()
    job_id = registry.submit(_cancellable_worker)
    record = registry.get(job_id)
    assert record is not None
    record.last_access -= 7200

    removed = registry.cleanup_expired(idle_seconds=3600)
    assert job_id not in removed
    assert registry.get(job_id) is not None

    # Aufräumen: Cancel + warten.
    registry.cancel(job_id)
    record.future.result(timeout=5)


def test_cleanup_expired_skips_jobs_with_active_readers() -> None:
    """Ein laufender Download/Preview-Stream (active_readers > 0) schützt
    den Job vor dem Reaper — sonst könnte die Datei mitten im Stream
    gelöscht werden (#4)."""
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    record.last_access -= 7200

    assert registry.acquire_artifact(job_id) is True
    removed = registry.cleanup_expired(idle_seconds=3600)
    assert job_id not in removed
    assert registry.get(job_id) is not None

    # Nach Stream-Ende räumt der nächste Lauf den Job.
    registry.release_artifact(job_id)
    removed = registry.cleanup_expired(idle_seconds=3600)
    assert job_id in removed


def test_acquire_release_artifact_unknown_and_underflow() -> None:
    """``acquire`` auf unbekannten Job → False; ``release`` ist idempotent
    und unterschreitet 0 nicht."""
    registry = get_registry()
    assert registry.acquire_artifact("does-not-exist") is False

    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)

    # Mehr Releases als Acquires darf nicht negativ werden.
    registry.release_artifact(job_id)
    registry.release_artifact(job_id)
    assert record.active_readers == 0


def test_progress_history_is_bounded_but_keeps_terminal() -> None:
    """Ohne Abonnent wächst der Verlauf nicht unbegrenzt, und das
    Final-Event steht trotzdem am Ende (#4)."""
    from backend.api.jobs import _PROGRESS_BUFFER

    registry = get_registry()

    def _flooding_worker(
        *,
        job_id: str,
        progress_cb: Callable[[ServerEvent], None],
        cancel_token: threading.Event,
    ) -> None:
        del cancel_token
        # Deutlich mehr Events als die Queue fasst, ohne dass jemand liest.
        for i in range(_PROGRESS_BUFFER * 3):
            emit_progress(progress_cb, current=i, total=1, phase="flood")
        emit_done(
            progress_cb,
            get_registry(),
            job_id,
            preview_url=f"/api/v1/preview/{job_id}",
            result_url=f"/api/v1/download/{job_id}",
        )

    job_id = registry.submit(_flooding_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)

    assert len(record.history) == _PROGRESS_BUFFER
    assert isinstance(record.history[-1], DoneEvent)


def test_progress_events_appear_in_history_before_final_event() -> None:
    """Worker emittiert ProgressEvents — sie stehen vor dem Final-Event im Verlauf."""
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)

    assert [type(event) for event in record.history] == [ProgressEvent, ProgressEvent, DoneEvent]


def _blocking_worker(
    gate: threading.Event,
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    del job_id, progress_cb, cancel_token
    gate.wait(5)


def test_failed_job_removes_its_workdir(tmp_path: Path) -> None:
    workdir = tmp_path / "job"
    workdir.mkdir()
    (workdir / "source.bin").write_bytes(b"x")

    def _fail(**_kwargs: object) -> None:
        raise RuntimeError("kaputt")

    registry = get_registry()
    record = registry.get(registry.submit(_fail, workdir=workdir))
    assert record is not None
    record.future.result(timeout=5)
    assert record.status is JobStatus.ERROR
    assert not workdir.exists()


def test_submit_rejects_when_too_many_jobs_are_active(tmp_path: Path) -> None:
    from backend.api.budget import ServerBusyError
    from backend.api.jobs import MAX_ACTIVE_JOBS

    gate = threading.Event()
    registry = get_registry()
    try:
        for _ in range(MAX_ACTIVE_JOBS):
            registry.submit(_blocking_worker, gate)
        workdir = tmp_path / "abgelehnt"
        workdir.mkdir()
        with pytest.raises(ServerBusyError):
            registry.submit(_blocking_worker, gate, workdir=workdir)
        assert not workdir.exists()
        assert len(registry) == MAX_ACTIVE_JOBS
    finally:
        gate.set()


def test_submit_with_same_key_returns_running_job() -> None:
    gate = threading.Event()
    registry = get_registry()
    try:
        first = registry.submit(_blocking_worker, gate, key="index:a")
        assert registry.submit(_blocking_worker, gate, key="index:a") == first
        assert registry.submit(_blocking_worker, gate, key="index:b") != first
    finally:
        gate.set()
