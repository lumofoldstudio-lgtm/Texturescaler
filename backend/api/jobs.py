"""Job-Pool, Registry und WebSocket-Bridge.

Architektur-Skizze:

* Ein **Modul-Singleton** :class:`JobRegistry` hält einen
  ``ThreadPoolExecutor`` und ein Dict ``job_id → JobRecord`` im RAM.
* :meth:`submit` startet eine Pipeline-Funktion im Pool, injiziert ``job_id``, ``progress_cb`` und
  ``cancel_token`` als Keyword-Parameter und liefert die ``job_id`` zurück. Die Pipeline-Funktion
  **muss** diese drei Parameter akzeptieren — das ist der Worker-Vertrag.
* :meth:`cancel` setzt das ``threading.Event`` des Jobs; der nächste
  Pipeline-Poll wirft :class:`backend.core.OperationCancelledError`.
* :meth:`touch` aktualisiert ``last_access`` und wird von den Image-Endpoints gerufen, damit
  Idle-Timer korrekt zählen.
* :meth:`cleanup_expired` räumt Jobs samt Dateien, deren ``last_access``
  älter als ``idle_seconds`` ist (Reaper-Helfer, periodisch aus Lifespan
  oder Tests aufgerufen).
* :meth:`subscribe_progress` ist ein Async-Generator über die
  :class:`backend.api.schemas.jobs.ServerEvent`-Objekte eines Jobs. Jeder
  Abonnent hat einen **eigenen** begrenzten Puffer und bekommt den
  bisherigen Verlauf nachgereicht — Wiederverbinden nimmt keinem anderen
  Abonnenten Events weg. Der Puffer wird in kurzen Abständen abgefragt;
  keine ``loop.call_soon_threadsafe``-Pfade, weil deren Loop-Capture in
  pytest-TestClient-Szenarien zu Lifecycle-Bugs führt.

Test-Hilfen: :func:`get_registry` liefert den Singleton, :func:`reset_registry` ist die
pytest-Fixture-Schraube.
"""

from __future__ import annotations

import asyncio
import logging
import os
import shutil
import threading
import time
import uuid
from collections import deque
from collections.abc import AsyncIterator, Callable
from concurrent.futures import Future, ThreadPoolExecutor
from concurrent.futures import wait as wait_for_futures
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from backend.api.budget import ResourceLimitError, ServerBusyError
from backend.api.schemas.errors import ProblemDetail
from backend.api.schemas.jobs import (
    CancelledEvent,
    DoneEvent,
    ErrorEvent,
    JobStatus,
    ProgressEvent,
    ServerEvent,
)
from backend.core import OperationCancelledError

logger = logging.getLogger(__name__)


_POOL_MAX_WORKERS = min(8, max(2, (os.cpu_count() or 2) - 1))
"""Worker-Anzahl: ``max(2, cpu_count - 1)``, Cap bei 8.

Konstante statt Config-Eintrag (Premature Configuration).
"""


MAX_ACTIVE_JOBS = 16
"""Obergrenze für wartende plus laufende Jobs. Darüber wird abgelehnt."""


_PROGRESS_BUFFER = 512
"""Obergrenze der gepufferten Events je Job und je Abonnent.

Bleibt ein Abonnent hängen, darf der Worker nicht unbegrenzt Speicher
füllen. Läuft der Puffer voll, fällt das älteste Event heraus —
Progress ist advisory. Das Final-Event kommt als letztes und geht deshalb
nie verloren."""


_POLL_INTERVAL_S = 0.1
"""Abfrage-Abstand in :meth:`subscribe_progress`.

Done- und Cancel-Events sind damit binnen 100 ms beim Client (Reserve für das
1-s-Cancel-Versprechen), ohne einen Thread zu blockieren."""


_SHUTDOWN_WAIT_S = 2.0
"""So lange wartet :meth:`JobRegistry.shutdown` auf abbrechende Worker."""


@dataclass
class JobRecord:
    """RAM-Zustand eines Jobs.

    Felder, die nach :meth:`submit` nicht mehr verändert werden
    (``job_id``, ``cancel_token``, ``created_at``, ``key``)
    bleiben stabil. ``status``, ``last_access``, ``final_event`` und
    ``paths`` werden vom Worker bzw. den Endpoints fortgeschrieben — der
    Zugriff erfolgt unter :attr:`JobRegistry._lock`, also bewusst ohne
    eigene Synchronisierung pro Feld.
    """

    job_id: str
    status: JobStatus
    cancel_token: threading.Event
    created_at: float
    last_access: float
    key: str | None = None
    """Kennung für Aufträge, die nur einmal gleichzeitig laufen dürfen."""

    history: deque[ServerEvent] = field(default_factory=lambda: deque(maxlen=_PROGRESS_BUFFER))
    """Bisherige Events; neue Abonnenten bekommen sie nachgereicht."""

    subscribers: list[deque[ServerEvent]] = field(default_factory=list)
    """Ein eigener Puffer je offenem Abonnement."""

    future: Future[Any] | None = None
    """``concurrent.futures.Future`` des Worker-Threads. ``None`` zwischen
    dem ``JobRecord``-Anlegen und dem ``executor.submit``-Aufruf — der
    Slot ist da, damit die Tests nach :meth:`submit` darauf zugreifen
    können, ohne race-anfaellig zu sein.
    """

    final_event: ServerEvent | None = None
    """Letztes Event (``DoneEvent``/``ErrorEvent``/``CancelledEvent``), persistiert für
    **Late-Subscribers** — Clients, die erst nach Job-Ende den WebSocket aufmachen. Progress-Events
    werden bewusst nicht repliziert.
    """

    paths: dict[str, Path] = field(default_factory=dict)
    """``{"result": ..., "preview": ...}`` — vom ``run_generate_job``-
    Worker via :meth:`JobRegistry.mark_paths` gefüllt. Wird in
    :meth:`cleanup_expired` zum Unlinken der Job-Dateien genutzt.
    """

    job_dir: Path | None = None
    """Per-Job-Verzeichnis im Arbeitsordner der Instanz. Gehört ab :meth:`JobRegistry.submit` zum
    Job: bei Fehler und Abbruch wird es sofort gelöscht, nach Erfolg vom Reaper."""

    active_readers: int = 0
    """Anzahl gerade laufender Datei-Streams (``/preview``/``/download``).

    Solange ``> 0`` überspringt :meth:`JobRegistry.cleanup_expired` den
    Job — sonst könnte der Reaper die Resultat-Datei **mitten im Stream**
    löschen (abgeschnittener Download). Die Image-Endpoints inkrementieren
    via :meth:`JobRegistry.acquire_artifact` vor dem Streamen und
    dekrementieren via :meth:`JobRegistry.release_artifact` nach
    Stream-Ende (auch bei Client-Disconnect). Zugriff unter
    :attr:`JobRegistry._lock`.
    """

    etag: str | None = None
    """SHA-256 über ``params_json + source_bytes``.

    Wird vom :func:`backend.api.routes.generate.run_generate_job`-Worker via
    :meth:`JobRegistry.set_etag` gesetzt, **bevor** Quilting startet — damit die Image-Endpoints in
    :mod:`backend.api.routes.images` einen deterministischen ETag haben, sobald der Job auf
    ``done`` umspringt. Gleicher Seed + gleiche Params + gleiche Quelle ergeben denselben ETag;
    ``/preview`` und ``/download`` teilen sich diesen Wert bewusst.
    """


class JobRegistry:
    """Singleton-Registry der laufenden und abgeschlossenen Jobs.

    Thread-Sicherheit: alle Mutationen am ``_records``-Dict gehen über
    :attr:`_lock` (``threading.Lock``). Worker-Threads, der FastAPI-
    Event-Loop und Reaper-Polls greifen alle hier rein — das Lock ist
    der einzige Sync-Punkt.
    """

    def __init__(self) -> None:
        self._records: dict[str, JobRecord] = {}
        self._lock = threading.Lock()
        self._executor = ThreadPoolExecutor(
            max_workers=_POOL_MAX_WORKERS,
            thread_name_prefix="job-worker",
        )

    # --- Lifecycle ----------------------------------------------------------

    def submit(
        self,
        fn: Callable[..., None],
        *args: Any,
        workdir: Path | None = None,
        key: str | None = None,
        **kwargs: Any,
    ) -> str:
        """Reicht ``fn`` an den Pool durch und gibt eine neue ``job_id`` zurück.

        Der Worker bekommt zusätzlich zu ``*args, **kwargs`` drei
        injizierte Keyword-Argumente:

        * ``job_id: str`` — UUID4-hex.
        * ``progress_cb: Callable[[ServerEvent], None]`` — sendet
          Events in die Queue. ``ProgressEvent`` ist der typische Fall;
          ``DoneEvent``/``ErrorEvent`` darf der Worker auch selbst
          schicken, normalerweise übernimmt das aber dieser Wrapper
          beim Worker-Ende.
        * ``cancel_token: threading.Event`` — Poll im Pipeline-Code.

        Eigene ``kwargs`` mit diesen Namen überschreiben die Injektion
        **nicht** — sie schlagen mit ``TypeError`` auf (doppeltes
        Keyword), und das ist auch richtig so: kein Caller darf den
        Worker-Vertrag überschreiben.

        Args:
            workdir: Verzeichnis mit den Eingabedateien des Jobs. Die Registry
                übernimmt das Aufräumen — auch wenn sie den Job ablehnt.
            key: Läuft bereits ein Job mit dieser Kennung, wird **dessen**
                ``job_id`` geliefert und nichts Neues gestartet.

        Raises:
            ServerBusyError: :data:`MAX_ACTIVE_JOBS` erreicht.
        """
        job_id = uuid.uuid4().hex
        cancel_token = threading.Event()
        now = time.monotonic()
        record = JobRecord(
            job_id=job_id,
            status=JobStatus.PENDING,
            cancel_token=cancel_token,
            created_at=now,
            last_access=now,
            key=key,
            job_dir=workdir,
        )
        with self._lock:
            active = [
                r
                for r in self._records.values()
                if r.status in (JobStatus.PENDING, JobStatus.RUNNING)
            ]
            running = next((r for r in active if key is not None and r.key == key), None)
            if running is None and len(active) < MAX_ACTIVE_JOBS:
                self._records[job_id] = record
        if running is not None or len(active) >= MAX_ACTIVE_JOBS:
            if workdir is not None:
                shutil.rmtree(workdir, ignore_errors=True)
            if running is not None:
                return running.job_id
            raise ServerBusyError(
                f"Es laufen oder warten bereits {len(active)} Aufträge. "
                "Bitte warten, bis einer fertig ist."
            )

        def _progress_cb(event: ServerEvent) -> None:
            self._publish(record, event)

        def _worker() -> None:
            self._set_status(job_id, JobStatus.RUNNING)
            try:
                fn(
                    *args,
                    job_id=job_id,
                    progress_cb=_progress_cb,
                    cancel_token=cancel_token,
                    **kwargs,
                )
            except OperationCancelledError as exc:
                logger.info("job %s cancelled: %s", job_id, exc)
                self._discard_files(record)
                self._finalize(job_id, JobStatus.CANCELLED, CancelledEvent())
            except ResourceLimitError as exc:
                self._discard_files(record)
                problem = ProblemDetail(
                    type="/errors/too-large",
                    title="Zu groß für diesen Rechner",
                    status=413,
                    detail=str(exc),
                    instance=f"/api/v1/jobs/{job_id}",
                )
                self._finalize(job_id, JobStatus.ERROR, ErrorEvent(problem=problem))
            except Exception as exc:  # noqa: BLE001 — Worker-Last-Resort
                logger.exception("job %s failed", job_id)
                self._discard_files(record)
                problem = ProblemDetail(
                    type="/errors/job-failed",
                    title="Job mit Fehler beendet",
                    status=500,
                    detail=f"{type(exc).__name__}: {exc}",
                    instance=f"/api/v1/jobs/{job_id}",
                )
                self._finalize(job_id, JobStatus.ERROR, ErrorEvent(problem=problem))
            else:
                # Done-Event muss der Worker selbst geliefert haben (Paths sind nur ihm bekannt —
                # der Pool-Wrapper kennt sie nicht).
                with self._lock:
                    record_now = self._records.get(job_id)
                if record_now is not None and record_now.final_event is None:
                    logger.warning(
                        "job %s finished without emitting a final event; "
                        "the worker should call progress_cb(DoneEvent(...))",
                        job_id,
                    )
                    fallback = DoneEvent(preview_url="", result_url="")
                    self._finalize(job_id, JobStatus.DONE, fallback)
                # else: _finalize wurde via emit_done(...) bereits
                # ausgeführt — Status und Final-Event sind gesetzt.

        future = self._executor.submit(_worker)
        with self._lock:
            self._records[job_id].future = future
        return job_id

    def cancel(self, job_id: str) -> bool:
        """Setzt das Cancel-Token des Jobs. Liefert ``False``, wenn unbekannt.

        Hat keinen Effekt auf bereits abgeschlossene Jobs — das
        ``threading.Event`` wird zwar gesetzt, aber der Worker läuft
        nicht mehr.
        """
        with self._lock:
            record = self._records.get(job_id)
        if record is None:
            return False
        record.cancel_token.set()
        return True

    def acquire_artifact(self, job_id: str) -> bool:
        """Markiert einen aktiven Datei-Stream (Reaper-Schutz).

        Inkrementiert :attr:`JobRecord.active_readers`. Solange ``> 0``,
        räumt :meth:`cleanup_expired` den Job nicht — die Resultat-Datei
        bleibt während ``/preview``/``/download`` erhalten. Liefert
        ``False`` (und zählt nicht), wenn der Job unbekannt ist; der
        Endpoint hat die Existenz ohnehin schon geprüft, aber der Guard
        deckt das Reaper-Race zwischen Prüfung und Acquire ab.
        """
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return False
            record.active_readers += 1
            return True

    def release_artifact(self, job_id: str) -> None:
        """Gegenstück zu :meth:`acquire_artifact` (nach Stream-Ende).

        Idempotent gegen unbekannte Jobs und gegen Unter-Null (defensiv,
        falls ein Disconnect-Pfad doppelt freigibt).
        """
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return
            if record.active_readers > 0:
                record.active_readers -= 1

    def touch(self, job_id: str) -> bool:
        """Aktualisiert ``last_access``. Liefert ``False``, wenn unbekannt."""
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return False
            record.last_access = time.monotonic()
            return True

    def cleanup_expired(self, idle_seconds: float = 3600.0) -> list[str]:
        """Entfernt Jobs, deren ``last_access`` älter als ``idle_seconds`` ist.

        Liefert die Liste der entfernten ``job_id``s — für Tests und Logging. Pro entferntem Job
        werden alle Dateien in :attr:`JobRecord.paths` unlinkt und das Per-Job-Verzeichnis
        :attr:`JobRecord.job_dir` per ``shutil.rmtree`` mit-geraeumt.
        """
        now = time.monotonic()
        removed: list[str] = []
        with self._lock:
            for job_id, record in list(self._records.items()):
                if now - record.last_access < idle_seconds:
                    continue
                if record.status in (JobStatus.PENDING, JobStatus.RUNNING):
                    # Aktive Jobs nicht killen, auch wenn ihr ``last_access`` alt ist (kein
                    # Endpoint hat sie angefasst).
                    continue
                if record.active_readers > 0:
                    # Ein ``/preview``/``/download``-Stream liest gerade die
                    # Resultat-Datei. Nicht löschen, sonst bricht der Stream
                    # ab (abgeschnittener Download). Der nächste Reaper-Lauf
                    # räumt den Job, sobald der Stream fertig ist.
                    continue
                for path in record.paths.values():
                    try:
                        if path.is_file():
                            path.unlink()
                    except OSError:
                        logger.warning("cleanup: konnte %s nicht löschen", path)
                if record.job_dir is not None:
                    shutil.rmtree(record.job_dir, ignore_errors=True)
                del self._records[job_id]
                removed.append(job_id)
        if removed:
            logger.info("reaper räumte %d Jobs: %s", len(removed), removed)
        return removed

    def set_etag(self, job_id: str, etag: str) -> None:
        """Setzt den ETag eines Jobs.

        Wird vom :func:`backend.api.routes.generate.run_generate_job`-
        Worker frühzeitig (nach Source-Load, vor Quilting) gerufen.
        Unbekannte ``job_id`` → silent no-op, analog :meth:`mark_paths`.
        """
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return
            record.etag = etag

    def mark_paths(
        self,
        job_id: str,
        *,
        job_dir: Path,
        paths: dict[str, Path],
    ) -> None:
        """Setzt Output-Pfade nach Worker-Fertigstellung.

        Wird vom :func:`backend.api.routes.generate.run_generate_job`-
        Worker gerufen, bevor er :func:`emit_done` aufruft. ``job_dir``
        ist das per-Job-Verzeichnis, das beim Cleanup geräumt wird;
        ``paths`` enthält typischerweise ``{"result": ...,
        "preview": ...}``. Unbekannte ``job_id`` → silent no-op (kann
        beim Race zwischen Worker-Ende und Reaper auftreten).
        """
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return
            record.job_dir = job_dir
            record.paths = dict(paths)

    def shutdown(self) -> None:
        """Pool-Shutdown für Lifespan-Exit (``main.py``).

        Cancel-Futures ist ``True``: noch nicht gestartete Tasks werden
        verworfen. Laufende Tasks bekommen das Cancel-Signal **nicht**
        via Future.cancel (geht auf laufende Threads nicht); für
        deterministischen Shutdown setzen wir vorher alle Cancel-Token.
        """
        with self._lock:
            futures = [r.future for r in self._records.values() if r.future is not None]
            for record in self._records.values():
                record.cancel_token.set()
        self._executor.shutdown(wait=False, cancel_futures=True)
        # Kurz auf die Worker warten, damit sie ihre Dateien schließen, bevor
        # der Arbeitsordner gelöscht wird.
        wait_for_futures([f for f in futures if not f.cancelled()], timeout=_SHUTDOWN_WAIT_S)

    # --- Read-only ----------------------------------------------------------

    def get(self, job_id: str) -> JobRecord | None:
        """Lookup. ``None`` bei unbekanntem Job."""
        with self._lock:
            return self._records.get(job_id)

    def __len__(self) -> int:
        with self._lock:
            return len(self._records)

    # --- Subscribe ----------------------------------------------------------

    async def subscribe_progress(
        self,
        job_id: str,
    ) -> AsyncIterator[ServerEvent]:
        """Async-Generator über alle Events eines Jobs.

        Verhalten:

        * Unbekannter Job → kein Event, sofort fertig. Der WebSocket-
          Handler emittiert in dem Fall ein eigenes 404-aehnliches
          ``ErrorEvent`` (siehe :mod:`backend.api.websocket`).
        * Bereits abgeschlossener Job (``status`` in ``done``,
          ``error``, ``cancelled``) → liefert genau das gespeicherte
          ``final_event`` und schließt. Late-Subscriber-Pfad.
        * Laufender Job → liefert den bisherigen Verlauf, dann jedes neue
          Event und endet nach dem Final-Event. Beliebig viele Abonnenten
          gleichzeitig; jeder sieht alle Events.
        """
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return
            final = record.final_event
            pending: deque[ServerEvent] = deque(record.history, maxlen=_PROGRESS_BUFFER)
            if final is None:
                record.subscribers.append(pending)
        if final is not None:
            yield final
            return

        try:
            while True:
                while pending:
                    event = pending.popleft()
                    yield event
                    if not isinstance(event, ProgressEvent):
                        return
                await asyncio.sleep(_POLL_INTERVAL_S)
        finally:
            with self._lock:
                # Identitäts-Vergleich: zwei leere Puffer sind ``==``.
                record.subscribers = [s for s in record.subscribers if s is not pending]

    # --- Privat -------------------------------------------------------------

    def _publish(self, record: JobRecord, event: ServerEvent) -> None:
        with self._lock:
            record.history.append(event)
            for subscriber in record.subscribers:
                subscriber.append(event)

    @staticmethod
    def _discard_files(record: JobRecord) -> None:
        """Löscht Eingaben und Teilergebnisse eines gescheiterten Jobs."""
        if record.job_dir is not None:
            shutil.rmtree(record.job_dir, ignore_errors=True)

    def _set_status(self, job_id: str, status: JobStatus) -> None:
        with self._lock:
            record = self._records.get(job_id)
            if record is not None:
                record.status = status

    def _finalize(
        self,
        job_id: str,
        status: JobStatus,
        event: ServerEvent,
    ) -> None:
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                return
            record.status = status
            record.final_event = event
        self._publish(record, event)


# --- Modul-Singleton --------------------------------------------------------

_registry: JobRegistry | None = None
_singleton_lock = threading.Lock()


def get_registry() -> JobRegistry:
    """Liefert den Singleton; legt ihn beim ersten Aufruf an."""
    global _registry
    if _registry is None:
        with _singleton_lock:
            if _registry is None:
                _registry = JobRegistry()
    return _registry


def reset_registry() -> None:
    """**Nur für Tests.** Schliesst den aktuellen Singleton und legt frisch an.

    ``pytest``-Fixture-Vorlage. Ruft ``shutdown()`` auf den Pool und ersetzt den Singleton — das
    vermeidet leaky State zwischen Test-Modulen.
    """
    global _registry
    with _singleton_lock:
        if _registry is not None:
            _registry.shutdown()
        _registry = JobRegistry()


def emit_progress(
    progress_cb: Callable[[ServerEvent], None],
    current: int,
    total: int,
    phase: str,
) -> None:
    """Convenience-Wrapper für Worker, um einen ``ProgressEvent`` zu senden.

    Der Worker könnte den Callback auch direkt mit einem
    ``ProgressEvent(...)`` rufen — diese Funktion ist nur Lesbarkeits-
    Glättung an Aufruf-Stellen, an denen ``progress_cb(ProgressEvent(
    current=..., total=..., phase=...))`` zu lang wird.
    """
    progress_cb(ProgressEvent(current=current, total=total, phase=phase))


def emit_done(
    progress_cb: Callable[[ServerEvent], None],
    registry: JobRegistry,
    job_id: str,
    *,
    preview_url: str,
    result_url: str,
) -> None:
    """Helper für Worker, um ``DoneEvent`` als Final-Event zu setzen.

    Der Worker ist die einzige Quelle der ``preview_url``/``result_url``
    (kennt die Pfade), deshalb lässt sich das nicht im Pool-Wrapper
    erledigen. Diese Helper setzt ``record.final_event`` über die
    Registry-API und schließt den Stream — der Pool-Wrapper sieht
    danach den bereits gesetzten ``final_event`` und fasst nichts mehr
    an.
    """
    event = DoneEvent(preview_url=preview_url, result_url=result_url)
    registry._finalize(job_id, JobStatus.DONE, event)  # noqa: SLF001 — Worker-Helper
