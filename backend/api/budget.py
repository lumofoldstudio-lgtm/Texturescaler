"""Gemeinsames Speicherbudget für alle rechenintensiven Anfragen.

Jede Aufgabe schätzt ihren Spitzenbedarf aus den Bildmaßen, **bevor** sie
Arrays anlegt, und reserviert ihn hier. Passt der Bedarf grundsätzlich nicht
auf diesen Rechner, wird die Aufgabe mit :class:`ResourceLimitError`
abgelehnt. Ist nur gerade zu viel belegt, wartet sie in Reihenfolge der
Anmeldung — große Aufträge laufen so nacheinander statt gleichzeitig.
"""

from __future__ import annotations

import ctypes
import os
import sys
import threading
import time
from collections import deque
from collections.abc import Iterator
from contextlib import contextmanager

from backend.core import OperationCancelledError

_GIB = 1024**3

_MIN_BUDGET_BYTES = 2 * _GIB
_RAM_SHARE = 0.6
_SMALL_SHARE = 0.05
"""Aufgaben bis zu diesem Anteil (etwa Thumbnails) stellen sich nicht hinter
einem wartenden Großauftrag an."""

_ENV_BUDGET_MB = "TEXTURESCALER_MEMORY_MB"

SYNC_WAIT_S = 120.0
"""So lange wartet eine direkt beantwortete Anfrage auf freien Speicher."""

SOURCE_BYTES_PER_PX = 11
"""Dekodieren: Pillow-Puffer (bis 4+4) plus fertiges RGB-Array (3)."""

RESULT_BYTES_PER_PX = 7
"""Ergebnis: RGB-Array (3) plus Pillow-Kopie beim Kodieren (4)."""


class ResourceLimitError(Exception):
    """Aufgabe ist für diesen Rechner zu groß (HTTP 413)."""


class ServerBusyError(Exception):
    """Zu viele Aufgaben gleichzeitig (HTTP 429)."""


def _physical_memory_bytes() -> int:
    if sys.platform == "win32":

        class _MemoryStatus(ctypes.Structure):
            _fields_ = [
                ("dwLength", ctypes.c_ulong),
                ("dwMemoryLoad", ctypes.c_ulong),
                ("ullTotalPhys", ctypes.c_ulonglong),
                ("ullAvailPhys", ctypes.c_ulonglong),
                ("ullTotalPageFile", ctypes.c_ulonglong),
                ("ullAvailPageFile", ctypes.c_ulonglong),
                ("ullTotalVirtual", ctypes.c_ulonglong),
                ("ullAvailVirtual", ctypes.c_ulonglong),
                ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
            ]

        status = _MemoryStatus()
        status.dwLength = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            return int(status.ullTotalPhys)
        return 0
    try:
        return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES")
    except (OSError, ValueError):
        return 0


def _default_budget() -> int:
    configured = os.environ.get(_ENV_BUDGET_MB, "")
    if configured.isdigit() and int(configured) > 0:
        return int(configured) * 1024**2
    return max(_MIN_BUDGET_BYTES, int(_physical_memory_bytes() * _RAM_SHARE))


def format_gib(value: int) -> str:
    return f"{value / _GIB:.1f}".replace(".", ",") + " GiB"


class MemoryBudget:
    """Zählt reservierte Bytes; Wartende kommen in Anmelde-Reihenfolge dran."""

    def __init__(self, total: int | None = None) -> None:
        self.total = total if total is not None else _default_budget()
        self._used = 0
        self._waiting: deque[object] = deque()
        self._changed = threading.Condition()

    def check(self, need: int, what: str) -> None:
        """Wirft :class:`ResourceLimitError`, wenn ``need`` nie passen kann."""
        if need > self.total:
            raise ResourceLimitError(
                f"{what} bräuchte rund {format_gib(need)} Arbeitsspeicher, "
                f"verfügbar sind höchstens {format_gib(self.total)}."
            )

    @contextmanager
    def reserve(
        self,
        need: int,
        what: str = "Diese Aufgabe",
        *,
        cancel_token: threading.Event | None = None,
        timeout_s: float | None = None,
    ) -> Iterator[None]:
        """Reserviert ``need`` Bytes für die Dauer des ``with``-Blocks.

        Pro Aufgabe nur einmal reservieren — verschachtelte Reservierungen
        könnten sich gegenseitig blockieren.
        """
        self.check(need, what)
        small = need <= self.total * _SMALL_SHARE
        ticket = object()
        deadline = None if timeout_s is None else time.monotonic() + timeout_s
        with self._changed:
            self._waiting.append(ticket)
            try:
                while (
                    not small and self._waiting[0] is not ticket
                ) or self._used + need > self.total:
                    if cancel_token is not None and cancel_token.is_set():
                        raise OperationCancelledError("beim Warten auf Speicher abgebrochen")
                    if deadline is not None and time.monotonic() >= deadline:
                        raise ServerBusyError(
                            "Der Arbeitsspeicher ist gerade durch andere Aufgaben belegt. "
                            "Bitte später erneut versuchen."
                        )
                    self._changed.wait(0.2)
                self._used += need
            finally:
                self._waiting.remove(ticket)
                self._changed.notify_all()
        try:
            yield
        finally:
            with self._changed:
                self._used -= need
                self._changed.notify_all()


_budget: MemoryBudget | None = None


def get_budget() -> MemoryBudget:
    global _budget
    if _budget is None:
        _budget = MemoryBudget()
    return _budget


def set_budget(budget: MemoryBudget | None) -> None:
    """Test-Anker: ersetzt das Budget, ``None`` stellt den Standard her."""
    global _budget
    _budget = budget
