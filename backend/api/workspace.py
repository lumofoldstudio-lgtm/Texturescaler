"""Temporärer Arbeitsordner dieser Backend-Instanz.

Jede Instanz bekommt einen eigenen Ordner ``$TEMP/texturescaler/<pid>-<zufall>``
mit den Unterordnern für Jobs, Master, Zell-Raster und Uploads. Eine offen
gehaltene Sperrdatei zeigt an, dass der Ordner noch benutzt wird. So räumt
eine Instanz beim Start nur Ordner auf, deren Besitzer nicht mehr läuft, und
beim Beenden nur den eigenen.

:func:`prune_pool` begrenzt Master und Zell-Raster nach Alter und
Gesamtgröße. Kürzlich benutzte Einträge bleiben immer liegen.
"""

from __future__ import annotations

import atexit
import contextlib
import logging
import os
import shutil
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import IO

logger = logging.getLogger(__name__)

_ROOT_NAME = "texturescaler"
_LOCK_NAME = ".lock"

_LEGACY_ROOTS = ("texturescaler-jobs", "texturescaler-masters", "texturescaler-cells")
"""Gemeinsame Temp-Ordner aus Versionen bis 0.2.0."""

_LEGACY_MAX_AGE_S = 24 * 3600.0

POOL_MAX_AGE_S = 3 * 24 * 3600.0
"""Master und Zell-Raster ohne Zugriff verfallen nach drei Tagen."""

POOL_MAX_BYTES = 4 * 1024**3
"""Obergrenze je Pool; älteste Einträge gehen zuerst."""

POOL_PROTECT_S = 3600.0
"""So lange nach dem letzten Zugriff wird ein Eintrag nie gelöscht."""


def _try_lock(handle: IO[bytes]) -> bool:
    """Versucht eine exklusive, nicht blockierende Betriebssystem-Sperre."""
    try:
        if sys.platform == "win32":
            import msvcrt

            handle.seek(0)
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return False
    return True


class Workspace:
    """Ein gesperrter Instanzordner. Nach :meth:`close` nicht mehr benutzen."""

    def __init__(self, base: Path) -> None:
        self.root = base / f"{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.root.mkdir(parents=True)
        self._lock_handle = (self.root / _LOCK_NAME).open("wb")
        self._lock_handle.write(b"1")
        self._lock_handle.flush()
        if not _try_lock(self._lock_handle):
            logger.warning("Arbeitsordner %s konnte nicht gesperrt werden.", self.root)

    def folder(self, name: str) -> Path:
        path = self.root / name
        path.mkdir(parents=True, exist_ok=True)
        return path

    def close(self) -> None:
        self._lock_handle.close()
        shutil.rmtree(self.root, ignore_errors=True)


_workspace: Workspace | None = None
_workspace_lock = threading.Lock()


def _base_dir() -> Path:
    return Path(tempfile.gettempdir()) / _ROOT_NAME


def get_workspace() -> Workspace:
    """Liefert den Arbeitsordner dieser Instanz (legt ihn bei Bedarf an)."""
    global _workspace
    with _workspace_lock:
        if _workspace is None:
            _workspace = Workspace(_base_dir())
        return _workspace


def close_workspace() -> None:
    """Gibt den eigenen Arbeitsordner frei und löscht ihn."""
    global _workspace
    with _workspace_lock:
        workspace, _workspace = _workspace, None
    if workspace is not None:
        workspace.close()


atexit.register(close_workspace)


def masters_dir() -> Path:
    return get_workspace().folder("masters")


def cells_dir() -> Path:
    return get_workspace().folder("cells")


def new_dir(kind: str, prefix: str) -> Path:
    """Eindeutiger neuer Ordner unter ``kind``; Löschen ist Sache des Aufrufers."""
    return Path(tempfile.mkdtemp(prefix=prefix, dir=get_workspace().folder(kind)))


@contextlib.contextmanager
def temp_dir(prefix: str) -> Iterator[Path]:
    """Kurzlebiger Ordner im Arbeitsbereich, wird am Ende immer gelöscht."""
    path = new_dir("tmp", prefix)
    try:
        yield path
    finally:
        shutil.rmtree(path, ignore_errors=True)


def clean_abandoned() -> None:
    """Löscht Ordner beendeter Instanzen und alte gemeinsame Temp-Ordner."""
    base = _base_dir()
    if base.is_dir():
        for entry in base.iterdir():
            if entry.is_dir() and _is_abandoned(entry):
                shutil.rmtree(entry, ignore_errors=True)
    now = time.time()
    for name in _LEGACY_ROOTS:
        legacy = Path(tempfile.gettempdir()) / name
        if not legacy.is_dir():
            continue
        for entry in legacy.iterdir():
            if now - _last_use(entry) > _LEGACY_MAX_AGE_S:
                _remove(entry)
        with contextlib.suppress(OSError):
            legacy.rmdir()


def _is_abandoned(folder: Path) -> bool:
    lock_path = folder / _LOCK_NAME
    try:
        with lock_path.open("r+b") as handle:
            return _try_lock(handle)
    except FileNotFoundError:
        # Gerade erst angelegt (Sperrdatei folgt sofort) oder Rest eines
        # abgebrochenen Aufräumens. Erst nach einer Stunde wegräumen.
        return time.time() - _last_use(folder) > POOL_PROTECT_S
    except OSError:
        return False


def _last_use(path: Path) -> float:
    try:
        return path.stat().st_mtime
    except OSError:
        return time.time()


def _size(path: Path) -> int:
    try:
        if path.is_file():
            return path.stat().st_size
        return sum(f.stat().st_size for f in path.rglob("*") if f.is_file())
    except OSError:
        return 0


def _remove(path: Path) -> None:
    if path.is_dir():
        shutil.rmtree(path, ignore_errors=True)
    else:
        with contextlib.suppress(OSError):
            path.unlink()


def mark_used(path: Path) -> None:
    """Merkt einen Zugriff, damit :func:`prune_pool` den Eintrag schützt."""
    with contextlib.suppress(OSError):
        os.utime(path)


def prune_pool(
    folder: Path,
    *,
    max_age_s: float = POOL_MAX_AGE_S,
    max_bytes: int = POOL_MAX_BYTES,
    protect_s: float = POOL_PROTECT_S,
    pattern: str = "*",
) -> int:
    """Entfernt verfallene Einträge, danach die ältesten über ``max_bytes``.

    Liefert die Anzahl der gelöschten Einträge.
    """
    if not folder.is_dir():
        return 0
    now = time.time()
    entries = sorted((_last_use(p), _size(p), p) for p in folder.glob(pattern))
    total = sum(size for _, size, _ in entries)
    removed = 0
    for used, size, path in entries:
        idle = now - used
        if idle <= protect_s:
            break
        if idle > max_age_s or total > max_bytes:
            _remove(path)
            total -= size
            removed += 1
    return removed
