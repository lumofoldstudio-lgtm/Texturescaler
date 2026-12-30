"""Idle-Cleanup-Schleife für die :class:`JobRegistry`.

Wird vom FastAPI-Lifespan (:mod:`backend.main`) als asyncio-Task gestartet und beim Shutdown
gecancelt. Die Schleife pollt im Abstand ``interval_s`` und ruft
:meth:`JobRegistry.cleanup_expired` mit der Idle-Schwelle ``idle_s``.

Fehler in :meth:`cleanup_expired` werden geloggt, brechen die Schleife
aber nicht ab — der Reaper hat eine andere Lebenserwartung als die
Pipeline-Funktionen.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable

from backend.api.jobs import JobRegistry

logger = logging.getLogger(__name__)


async def reaper_loop(
    registry: JobRegistry,
    *,
    interval_s: float,
    idle_s: float,
    housekeeping: Callable[[], None] | None = None,
) -> None:
    """Periodischer Idle-Cleanup, bis die Task gecancelt wird.

    Args:
        registry: Die :class:`JobRegistry`-Instanz; im Production-Pfad
            kommt sie über :func:`backend.api.jobs.get_registry` aus dem
            Lifespan.
        interval_s: Wartezeit zwischen zwei Cleanups. Wird beim Start
            erst gewartet, **dann** geprüft — kurze Test-Intervalle
            ergeben deterministisches Verhalten.
        idle_s: ``last_access``-Schwelle, ab der ein abgeschlossener Job
            geräumt wird (siehe :meth:`JobRegistry.cleanup_expired`).

        housekeeping: Weitere Aufräumarbeit pro Durchlauf (Pools, Modell).
            Läuft in einem Thread, weil sie Ordner durchsucht.

    Returns:
        Niemals regulär; beendet sich nur per
        :class:`asyncio.CancelledError`.
    """
    try:
        while True:
            await asyncio.sleep(interval_s)
            try:
                await asyncio.to_thread(registry.cleanup_expired, idle_seconds=idle_s)
                if housekeeping is not None:
                    await asyncio.to_thread(housekeeping)
            except Exception:  # noqa: BLE001 — Reaper darf nicht sterben
                logger.exception("reaper-loop: cleanup_expired hat geworfen")
    except asyncio.CancelledError:
        return
