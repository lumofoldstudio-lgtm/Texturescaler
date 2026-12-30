"""WebSocket-Bridge ``/api/v1/progress/{job_id}``.

Zwei nebenläufige asyncio-Tasks pro Verbindung:

* **push_events** — abonniert :meth:`JobRegistry.subscribe_progress` und
  pusht jedes Event als JSON-Text an den Client.
* **listen_cancel** — wartet auf eingehende Text-Frames; bei einer
  ``{"type": "cancel"}``-Nachricht setzt es das Cancel-Token des Jobs
  über :meth:`JobRegistry.cancel`.

Lifecycle:

* ``await ws.accept()`` zuerst — sonst kann der Server keine Frames
  senden.
* Unbekannter ``job_id`` → :class:`ErrorEvent` mit
  :class:`ProblemDetail` (Type ``/errors/job-not-found``, Status 404),
  dann ``close()``.
* ``push_events`` beendet sich nach dem Final-Event (Done/Error/
  Cancelled), ``listen_cancel`` bei Client-Disconnect. Sobald **einer** der
  beiden Tasks fertig ist, wird der andere beendet und der Socket
  geschlossen. Der Job selbst läuft bei einem Disconnect weiter — der
  Client darf sich neu verbinden.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging

from fastapi import APIRouter, WebSocket
from starlette.websockets import WebSocketDisconnect

from backend.api.jobs import get_registry
from backend.api.schemas.errors import ProblemDetail
from backend.api.schemas.jobs import CancelMessage, ErrorEvent

logger = logging.getLogger(__name__)

router = APIRouter(tags=["websocket"])


@router.websocket("/progress/{job_id}")
async def progress_ws(ws: WebSocket, job_id: str) -> None:
    """WebSocket-Endpoint für Job-Progress + Cancel-Message."""
    await ws.accept()

    registry = get_registry()
    if registry.get(job_id) is None:
        not_found = ErrorEvent(
            problem=ProblemDetail(
                type="/errors/job-not-found",
                title="Job nicht gefunden",
                status=404,
                detail=f"Job-ID ``{job_id}`` ist der Registry nicht bekannt.",
                instance=f"/api/v1/progress/{job_id}",
            )
        )
        try:
            await ws.send_json(not_found.model_dump())
        except WebSocketDisconnect:
            return
        await ws.close()
        return

    async def push_events() -> None:
        async for event in registry.subscribe_progress(job_id):
            try:
                await ws.send_json(event.model_dump())
            except WebSocketDisconnect:
                return

    async def listen_cancel() -> None:
        while True:
            try:
                raw = await ws.receive_text()
            except WebSocketDisconnect:
                return
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError:
                logger.warning("WS %s: unparsbare Nachricht ignoriert", job_id)
                continue
            try:
                msg = CancelMessage.model_validate(payload)
            except ValueError:
                logger.warning("WS %s: unbekanntes Nachrichten-Format", job_id)
                continue
            if msg.type == "cancel":
                registry.cancel(job_id)
                # Kein early return: laufender Pipeline-Code stoppt am
                # nächsten Poll-Punkt und das Final-Event kommt dann
                # über ``push_events``.

    tasks = [asyncio.create_task(push_events()), asyncio.create_task(listen_cancel())]
    try:
        await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for task in tasks:
            task.cancel()
        for result in await asyncio.gather(*tasks, return_exceptions=True):
            if isinstance(result, Exception):
                logger.warning("WS %s: Verbindung mit Fehler beendet: %s", job_id, result)
        # ws ist eventuell bereits geschlossen (Client-Disconnect).
        with contextlib.suppress(RuntimeError):
            await ws.close()
