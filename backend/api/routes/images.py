"""Image-Endpoints.

Zwei GET-Endpoints unter ``/api/v1``:

* ``GET /preview/{job_id}`` — JPEG-Preview (Längsseite <= 2048 px). Antwort als
  :class:`fastapi.responses.FileResponse`. ``Cache-Control: private, max-age=3600``, ``ETag``
  gesetzt; ``If-None-Match: <ETag>`` → ``304 Not Modified`` mit leerem Body.
* ``GET /download/{job_id}`` — Original-Format. Antwort als
  :class:`fastapi.responses.FileResponse`; Starlette setzt ``Content-Disposition: attachment;
  filename="..."``, sendet ``Transfer-Encoding`` korrekt und beantwortet ``Range``-Requests
  automatisch mit ``206`` + Teilbytes.

Der früher hier angesiedelte ``/thumbnail/{path_hash}``-Stub (Vorbereitung für den Index-Browser)
ist entfallen — die Library nutzt eine Query-Parameter-Variante (``/thumbnail?path=...&size=...``)
statt Hash-Routing. Der Endpoint lebt in :mod:`backend.api.routes.thumbnails`.

ETag-Quelle: der Worker in :func:`backend.api.routes.generate.run_generate_job`
schreibt einen SHA-256 von ``params_json + source_bytes`` über
:meth:`JobRegistry.set_etag` in den :class:`JobRecord`. Die beiden
Job-Endpoints (``/preview``, ``/download``) liefern denselben ETag;
das ist OK, weil Browser-Caches per URL keyen und die URLs
unterschiedlich sind.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api` und darf :mod:`backend.core` und
:mod:`backend.utils` importieren. Kein Image-Decoding hier — die Dateien wurden vom Worker bereits
in das Per-Job-Verzeichnis geschrieben.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter, Header, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.background import BackgroundTask

from backend.api.jobs import JobRecord, get_registry
from backend.api.schemas.errors import problem_response
from backend.api.schemas.jobs import JobStatus

logger = logging.getLogger(__name__)

router = APIRouter(tags=["images"])

PREVIEW_CACHE_CONTROL = "private, max-age=3600"
"""``Cache-Control: private, max-age=3600`` für ``/preview``."""

PREVIEW_MEDIA_TYPE = "image/jpeg"
DOWNLOAD_MEDIA_TYPE = "image/png"


# --- Helpers ----------------------------------------------------------------


def _job_not_found(job_id: str, instance: str) -> JSONResponse:
    return problem_response(
        status=404,
        type_="/errors/job-not-found",
        title="Job nicht gefunden",
        detail=f"Job-ID ``{job_id}`` ist der Registry nicht bekannt.",
        instance=instance,
    )


def _job_not_ready(job_id: str, status: JobStatus, instance: str) -> JSONResponse:
    """Job existiert, aber das Resultat ist noch nicht abrufbar.

    Statuscode ``409 Conflict`` — der Job ist in einem Zustand, der die
    Antwort blockiert. Frontend-Clients können weiterhin per
    WebSocket-Progress den Wechsel auf ``done`` abwarten und erneut
    fragen.
    """
    return problem_response(
        status=409,
        type_="/errors/job-not-ready",
        title="Job noch nicht abgeschlossen",
        detail=(
            f"Job ``{job_id}`` hat Status ``{status.value}``; Resultat erst nach ``done`` abrufbar."
        ),
        instance=instance,
    )


def _missing_artifact(job_id: str, kind: str, instance: str) -> JSONResponse:
    """Der Job ist ``done``, aber die erwartete Datei fehlt.

    Tritt nur in Edge-Cases auf (Reaper-Race, manueller Eingriff im
    Temp-Dir). Statuscode ``410 Gone`` — die Ressource war einmal da,
    ist es jetzt aber nicht mehr.
    """
    return problem_response(
        status=410,
        type_="/errors/artifact-missing",
        title=f"{kind.capitalize()}-Datei nicht mehr vorhanden",
        detail=f"Job ``{job_id}`` hat keinen ``{kind}``-Pfad mehr im Registry-Eintrag.",
        instance=instance,
    )


def _resolve_artifact(
    job_id: str,
    kind: str,
    instance: str,
) -> tuple[JobRecord, Path] | JSONResponse:
    """Standard-Vorprüfung für ``/preview`` und ``/download``.

    Liefert das ``(record, path)``-Paar bei Erfolg oder eine fertige Fehler-Response (404/409/410).
    Setzt :meth:`JobRegistry.touch`, damit der Reaper-Idle-Timer korrekt zählt.
    """
    registry = get_registry()
    record = registry.get(job_id)
    if record is None:
        return _job_not_found(job_id, instance)
    if record.status is not JobStatus.DONE:
        return _job_not_ready(job_id, record.status, instance)
    path = record.paths.get(kind)
    if path is None or not path.is_file():
        return _missing_artifact(job_id, kind, instance)
    registry.touch(job_id)
    return record, path


def _etag_matches(request_header: str | None, etag: str) -> bool:
    """``If-None-Match``-Vergleich.

    Browser-Header-Wert kann sein:

    * ``"<etag>"`` — exakter Vergleich.
    * ``W/"<etag>"`` — weak ETag; wir vergleichen nur den Quote-Inhalt.
    * ``*`` — Wildcard; matcht alles, sofern eine Ressource existiert. Wir akzeptieren das.
    * Mehrere Werte, komma-separiert.

    Wir kanonisieren beide Seiten auf den Hex-Inhalt ohne Anführungs-
    zeichen oder ``W/``-Praefix.
    """
    if request_header is None:
        return False
    for raw in request_header.split(","):
        token = raw.strip()
        if token == "*":
            return True
        if token.startswith("W/"):
            token = token[2:]
        token = token.strip('"')
        if token == etag:
            return True
    return False


def _format_etag(etag: str) -> str:
    """Liefert den Header-Wert."""
    return f'"{etag}"'


# --- Endpoints --------------------------------------------------------------


@router.get("/preview/{job_id}", response_class=FileResponse)
async def get_preview(
    job_id: str,
    request: Request,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
) -> Response:
    """Liefert die JPEG-Preview eines abgeschlossenen Jobs."""
    del request  # FastAPI braucht den Parameter im Type-Slot, wir nicht.
    instance = f"/api/v1/preview/{job_id}"
    registry = get_registry()
    resolved = _resolve_artifact(job_id, "preview", instance)
    if isinstance(resolved, JSONResponse):
        return resolved
    record, preview_path = resolved

    headers = {"Cache-Control": PREVIEW_CACHE_CONTROL}
    if record.etag is not None:
        headers["ETag"] = _format_etag(record.etag)
        if _etag_matches(if_none_match, record.etag):
            # RFC 7232: 304-Body MUSS leer sein, ETag/Cache-Control gehören wieder mit rein
            # (Repräsentations-Header). Kein Stream -> kein ``acquire_artifact``.
            return Response(status_code=304, headers=headers)

    # Reaper-Schutz: Job als „wird gerade gestreamt" markieren, bevor der
    # Stream startet. Schlägt fehl, wenn der Job im Race-Fenster verschwand.
    if not registry.acquire_artifact(job_id):
        return _missing_artifact(job_id, "preview", instance)
    return FileResponse(
        preview_path,
        media_type=PREVIEW_MEDIA_TYPE,
        headers=headers,
        background=BackgroundTask(registry.release_artifact, job_id),
    )


@router.get("/download/{job_id}", response_class=FileResponse)
async def get_download(
    job_id: str,
    if_none_match: str | None = Header(default=None, alias="If-None-Match"),
) -> Response:
    """Liefert das Original-Format-Resultat als Datei-Download.

    Starlette's :class:`FileResponse` setzt ``Content-Length`` aus
    ``stat()`` und beantwortet ``Range``-Requests automatisch mit
    ``206`` + Teilbytes (siehe :class:`starlette.responses.FileResponse`).
    """
    instance = f"/api/v1/download/{job_id}"
    registry = get_registry()
    resolved = _resolve_artifact(job_id, "result", instance)
    if isinstance(resolved, JSONResponse):
        return resolved
    record, result_path = resolved

    headers: dict[str, str] = {}
    if record.etag is not None:
        headers["ETag"] = _format_etag(record.etag)
        if _etag_matches(if_none_match, record.etag):
            return Response(status_code=304, headers=headers)

    # Kurze Job-ID im Dateinamen, damit der Download im Browser nicht
    # generisch "result.png" heißt, falls der User mehrere Jobs
    # parallel speichert. 8 Zeichen reichen für Eindeutigkeit im
    # User-Download-Ordner; Kollisionen sind hier kosmetisch, nicht
    # sicherheitsrelevant.
    filename = f"texturescaler-{job_id[:8]}.png"
    # Reaper-Schutz wie bei ``/preview``: Starlette liest die Datei
    # während der Response — der Reaper darf sie nicht darunter weglöschen.
    # ``FileResponse`` hält den fd selbst, daher Release über einen
    # ``BackgroundTask`` nach Response-Ende.
    if not registry.acquire_artifact(job_id):
        return _missing_artifact(job_id, "result", instance)
    return FileResponse(
        path=result_path,
        media_type=DOWNLOAD_MEDIA_TYPE,
        filename=filename,
        headers=headers,
        background=BackgroundTask(registry.release_artifact, job_id),
    )
