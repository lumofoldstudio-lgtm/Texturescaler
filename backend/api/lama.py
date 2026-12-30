"""Gemeinsame LaMa-Sitzung für alle Routen.

Modell-Prüfsumme und Sitzungsaufbau dauern mehrere Sekunden und belegen
einige hundert MB. Vorverarbeitung, Composer und Kacheln (KI) teilen sich
deshalb **eine** Sitzung. Sie entsteht beim ersten Bedarf, rechnet immer nur
eine Inferenz gleichzeitig (ONNX Runtime nutzt dafür ohnehin alle Kerne) und
wird nach Leerlauf wieder freigegeben.

Der Aufbau blockiert — :func:`get_lama` nur aus Worker-Threads aufrufen.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable

import numpy as np

from backend.core.lama_filler import LamaSession

logger = logging.getLogger(__name__)

IDLE_RELEASE_S = 600.0
"""Nach zehn Minuten ohne Inferenz wird das Modell freigegeben."""

LAMA_BYTES = 1536 * 1024**2
"""Reservierter Speicher für Modell und Inferenz-Zwischenwerte."""


class LamaUnavailableError(Exception):
    """Modell fehlt oder ist beschädigt (HTTP 503)."""


def _load_from_store() -> LamaSession:
    # Spät importieren: zieht ``onnxruntime`` und ``huggingface_hub`` nach.
    from backend.utils import model_store

    try:
        return model_store.load_lama_pipeline()
    except model_store.ModelNotAvailableError as exc:
        raise LamaUnavailableError(
            "LaMa-Modell nicht im Cache. Einmalig "
            f"`python -m backend.cli.model_download` ausführen. ({exc})"
        ) from exc


class SharedLama:
    """Erfüllt :class:`LamaSession`; lädt die echte Sitzung bei Bedarf nach."""

    def __init__(self, factory: Callable[[], LamaSession]) -> None:
        self._factory = factory
        self._lock = threading.Lock()
        self._session: LamaSession | None = None
        self._last_use = 0.0

    def _ensure(self) -> LamaSession:
        if self._session is None:
            started = time.perf_counter()
            self._session = self._factory()
            logger.info("LaMa-Sitzung geladen in %.2f s", time.perf_counter() - started)
        self._last_use = time.monotonic()
        return self._session

    def load(self) -> None:
        with self._lock:
            self._ensure()

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        with self._lock:
            try:
                return self._ensure().infer(image, mask)
            finally:
                self._last_use = time.monotonic()

    def release_if_idle(self, idle_s: float = IDLE_RELEASE_S) -> bool:
        """Gibt das Modell frei, wenn es lange unbenutzt ist."""
        if not self._lock.acquire(blocking=False):
            return False
        try:
            if self._session is None or time.monotonic() - self._last_use < idle_s:
                return False
            self._session = None
            logger.info("LaMa-Sitzung nach Leerlauf freigegeben")
            return True
        finally:
            self._lock.release()


_shared = SharedLama(_load_from_store)


def get_lama() -> SharedLama:
    """Liefert die geladene gemeinsame Sitzung.

    Raises:
        LamaUnavailableError: Modell fehlt oder ist beschädigt.
    """
    shared = _shared
    shared.load()
    return shared


def release_idle_lama() -> bool:
    return _shared.release_if_idle()


def set_lama_factory(factory: Callable[[], LamaSession] | None) -> None:
    """Test-Anker: ersetzt die Sitzungs-Fabrik, ``None`` stellt sie zurück."""
    global _shared
    _shared = SharedLama(factory if factory is not None else _load_from_store)
