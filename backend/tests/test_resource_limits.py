"""Größen- und Speichergrenzen greifen, bevor Speicher angelegt wird."""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from pathlib import Path

import numpy as np
import pytest
from fastapi.testclient import TestClient

from backend.api import budget as budget_module
from backend.api import workspace
from backend.api.budget import MemoryBudget, ResourceLimitError, ServerBusyError, set_budget
from backend.api.jobs import get_registry
from backend.api.routes import _shared, generate, tiles_q
from backend.api.routes.generate import plan_generate
from backend.api.schemas.generate import GenerateRequest
from backend.api.workspace import Workspace, prune_pool
from backend.core import OperationCancelledError
from backend.main import create_app
from backend.utils.image_io import save_image

_GIB = 1024**3


@pytest.fixture
def client() -> Iterator[TestClient]:
    with TestClient(create_app(8000)) as test_client:
        yield test_client
    set_budget(None)


@pytest.fixture
def small_png(tmp_path: Path) -> bytes:
    path = tmp_path / "a.png"
    save_image(np.random.default_rng(0).integers(0, 255, (64, 64, 3), dtype=np.uint8), path)
    return path.read_bytes()


def _request(target: float, source: float = 60.0) -> GenerateRequest:
    return GenerateRequest(target_cm=(target, target), source_cm=(source, source))


# --- Planung ----------------------------------------------------------------


def test_audit_example_is_rejected_with_dimensions_and_alternative() -> None:
    """4096² auf 60 cm, Ziel 500 × 500 cm: über 8 GiB."""
    set_budget(MemoryBudget(4 * _GIB))
    try:
        with pytest.raises(ResourceLimitError) as caught:
            plan_generate(4096, 4096, _request(500))
        message = str(caught.value)
        assert "34133 × 34133 px" in message
        suggestion = float(message.split("zum Beispiel ")[1].split(" ×")[0])
        assert plan_generate(4096, 4096, _request(suggestion)).need_bytes <= 4 * _GIB
    finally:
        set_budget(None)


def test_flagship_format_fits_on_8_gib_machine() -> None:
    set_budget(MemoryBudget(int(8 * _GIB * 0.6)))
    try:
        params = GenerateRequest(target_cm=(80, 360), source_cm=(60, 60))
        plan = plan_generate(7087, 7087, params)
        assert (plan.target_w_px, plan.target_h_px) == (9449, 42522)
    finally:
        set_budget(None)


def test_oversized_job_fails_before_any_allocation(
    client: TestClient, small_png: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_args: object, **_kwargs: object) -> None:
        raise AssertionError("Bilddaten wurden angelegt")

    monkeypatch.setattr(generate, "quilt", forbidden)
    monkeypatch.setattr(generate, "load_source", forbidden)
    set_budget(MemoryBudget(10 * 1024**2))
    response = client.post(
        "/api/v1/generate",
        files={"source": ("a.png", small_png, "image/png")},
        data={"params": json.dumps({"target_cm": [400, 400], "source_cm": [6, 6]})},
    )
    assert response.status_code == 413
    assert response.json()["type"] == "/errors/too-large"
    assert len(get_registry()) == 0
    assert not list(workspace.get_workspace().folder("jobs").iterdir())


@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity", "1e999"])
def test_non_finite_numbers_are_rejected(client: TestClient, small_png: bytes, value: str) -> None:
    response = client.post(
        "/api/v1/generate",
        files={"source": ("a.png", small_png, "image/png")},
        data={"params": f'{{"target_cm": [{value}, 5], "source_cm": [6, 6]}}'},
    )
    assert response.status_code == 400
    assert "endlich" in response.json()["detail"]


def test_composite_limit_applies_before_loading_baked_cells(
    client: TestClient, small_png: bytes, monkeypatch: pytest.MonkeyPatch
) -> None:
    def forbidden(*_args: object) -> None:
        raise AssertionError("gebackene Zelle wurde geladen")

    monkeypatch.setattr(tiles_q, "load_baked_cell", forbidden)
    monkeypatch.setattr(_shared, "load_source", forbidden)
    cells = [{"row": r, "col": 0, "filled_cell_id": "0" * 32} for r in range(3)]
    params = {
        "crop": {"x": 0, "y": 0, "w": 64, "h": 64},
        "tile_w_px": 2048,
        "tile_h_px": 2048,
        "grid": cells,
        "seam_width_px": 24,
        "patch_px": 128,
    }
    response = client.post(
        "/api/v1/tiles-q-compose",
        files={"source": ("a.png", small_png, "image/png")},
        data={"params": json.dumps(params)},
    )
    assert response.status_code == 400
    assert "Limit" in response.json()["detail"]


# --- Budget -----------------------------------------------------------------


def test_budget_runs_large_tasks_one_after_another() -> None:
    budget = MemoryBudget(100)
    active: list[int] = []
    overlaps: list[int] = []

    def _task() -> None:
        with budget.reserve(60):
            active.append(1)
            overlaps.append(len(active))
            time.sleep(0.02)
            active.pop()

    threads = [threading.Thread(target=_task) for _ in range(5)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(timeout=5)
    assert overlaps == [1] * 5


def test_budget_releases_after_error_and_rejects_impossible_need() -> None:
    budget = MemoryBudget(100)
    with pytest.raises(RuntimeError), budget.reserve(100):
        raise RuntimeError
    with budget.reserve(100):
        pass
    with pytest.raises(ResourceLimitError), budget.reserve(101):
        pass


def test_waiting_for_budget_can_time_out_or_be_cancelled() -> None:
    budget = MemoryBudget(100)
    token = threading.Event()
    token.set()
    with budget.reserve(90):
        with pytest.raises(ServerBusyError), budget.reserve(50, timeout_s=0.0):
            pass
        with pytest.raises(OperationCancelledError), budget.reserve(50, cancel_token=token):
            pass
        # Kleine Aufgaben kommen trotzdem durch.
        with budget.reserve(5, timeout_s=0.0):
            pass


def test_default_budget_uses_physical_memory(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("TEXTURESCALER_MEMORY_MB", raising=False)
    assert budget_module._physical_memory_bytes() > _GIB
    monkeypatch.setenv("TEXTURESCALER_MEMORY_MB", "512")
    assert MemoryBudget().total == 512 * 1024**2


# --- Arbeitsordner ----------------------------------------------------------


def test_cleanup_spares_running_instances(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(workspace.tempfile, "gettempdir", lambda: str(tmp_path))
    base = tmp_path / "texturescaler"
    running, crashed = Workspace(base), Workspace(base)
    # Absturz: Sperre weg, Ordner noch da.
    crashed._lock_handle.close()
    fresh = base / "gerade-angelegt"
    fresh.mkdir()

    workspace.clean_abandoned()
    assert running.root.is_dir()
    assert fresh.is_dir()
    assert not crashed.root.exists()
    running.close()
    assert not running.root.exists()


def test_prune_removes_oldest_first_and_protects_recent(tmp_path: Path) -> None:
    import os

    now = time.time()
    for name, age in [("alt", 5000.0), ("mittel", 4000.0), ("neu", 10.0)]:
        path = tmp_path / name
        path.write_bytes(b"x" * 100)
        os.utime(path, (now - age, now - age))
    assert prune_pool(tmp_path, max_age_s=1e9, max_bytes=250) == 1
    assert sorted(p.name for p in tmp_path.iterdir()) == ["mittel", "neu"]
    assert prune_pool(tmp_path, max_age_s=0.0, max_bytes=0) == 1
    assert [p.name for p in tmp_path.iterdir()] == ["neu"]
