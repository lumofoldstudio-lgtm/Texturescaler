"""Reaper-Tests.

Direkt-Aufruf der ausgelagerten Schleife in
:func:`backend.api.reaper.reaper_loop` mit kurzem Intervall — die
Schleife schläft :data:`interval_s` Sekunden zwischen Cleanups, und
weil unser Test ``interval_s=0.05`` wählt, fired sie binnen 100 ms.

Zusätzlich verifiziert ein klassischer Cleanup-Test, dass ein Job mit ``last_access`` in der
Vergangenheit beim direkten :meth:`JobRegistry.cleanup_expired`-Aufruf entfernt wird, **und** dass
das per-Job-Verzeichnis (gefüllt via :meth:`JobRegistry.mark_paths`) mit-geraeumt wird.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Callable
from pathlib import Path

import pytest

from backend.api.jobs import (
    JobStatus,
    emit_done,
    emit_progress,
    get_registry,
    reset_registry,
)
from backend.api.reaper import reaper_loop
from backend.api.schemas.jobs import ServerEvent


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
    del cancel_token
    emit_progress(progress_cb, current=1, total=1, phase="t")
    emit_done(
        progress_cb,
        get_registry(),
        job_id,
        preview_url=f"/api/v1/preview/{job_id}",
        result_url=f"/api/v1/download/{job_id}",
    )


def test_cleanup_expired_removes_job_dir_and_files(tmp_path: Path) -> None:
    """Per-Job-Verzeichnis wird beim Cleanup mit-geraeumt."""
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    assert record.status == JobStatus.DONE

    job_dir = tmp_path / job_id
    job_dir.mkdir()
    result_path = job_dir / "result.png"
    preview_path = job_dir / "preview.jpg"
    result_path.write_bytes(b"PNG")
    preview_path.write_bytes(b"JPG")

    registry.mark_paths(
        job_id,
        job_dir=job_dir,
        paths={"result": result_path, "preview": preview_path},
    )

    # ``last_access`` weit in die Vergangenheit setzen.
    record.last_access -= 7200
    removed = registry.cleanup_expired(idle_seconds=3600)

    assert job_id in removed
    assert not result_path.exists()
    assert not preview_path.exists()
    assert not job_dir.exists()


def test_reaper_loop_invokes_cleanup_after_interval() -> None:
    """Loop fired binnen ``interval_s + epsilon`` und räumt geeignete Jobs."""
    registry = get_registry()
    job_id = registry.submit(_fast_done_worker)
    record = registry.get(job_id)
    assert record is not None
    record.future.result(timeout=5)
    record.last_access -= 7200

    async def _drive() -> None:
        task = asyncio.create_task(reaper_loop(registry, interval_s=0.05, idle_s=3600))
        try:
            # 1 s Headroom: bei 0.05-s-Intervall feuert die Schleife
            # mehrfach, der erste Pass räumt den Job.
            for _ in range(50):
                await asyncio.sleep(0.05)
                if registry.get(job_id) is None:
                    return
            pytest.fail("Reaper hat den Job nicht innerhalb von 2.5 s geräumt")
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    asyncio.run(_drive())
    assert registry.get(job_id) is None


def test_reaper_loop_keeps_running_after_cleanup_error(caplog) -> None:
    """Exception in ``cleanup_expired`` darf die Schleife nicht killen."""
    registry = get_registry()
    calls = {"n": 0}
    original = registry.cleanup_expired

    def _flaky_cleanup(idle_seconds: float) -> list[str]:
        calls["n"] += 1
        if calls["n"] == 1:
            raise RuntimeError("absichtlicher Fehler")
        return original(idle_seconds=idle_seconds)

    registry.cleanup_expired = _flaky_cleanup  # type: ignore[method-assign]

    async def _drive() -> None:
        task = asyncio.create_task(reaper_loop(registry, interval_s=0.02, idle_s=3600))
        try:
            for _ in range(50):
                await asyncio.sleep(0.02)
                if calls["n"] >= 2:
                    return
            pytest.fail("Reaper hat nach Fehler nicht erneut aufgerufen")
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    asyncio.run(_drive())
    assert calls["n"] >= 2
