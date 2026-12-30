"""Aktiviert die vertraglich angelegten Stubs in :mod:`backend.api.routes.stubs` — die beiden Routen
wandern hier her und werden produktiv. Drei Eigenheiten:

* **Kein ``folder``-Feld in den Requests.** Beide Endpoints lesen die aktive Library-Wurzel über
  :func:`backend.api.routes.library.get_active_library_root`. Ohne aktive Library → ``400`` mit
  Klartext „Erst /library/open rufen".
* **``/index`` ist asynchron, ``/search`` ist synchron.** Indexierung läuft potentiell mehrere
  Minuten und nutzt den Job-Pool aus :mod:`backend.api.jobs` (WebSocket-Progress, Cancel). Suche
  ist eine einmalige Index-Iteration und antwortet ``200`` in einem Roundtrip — Job-Overhead wäre
  größer als die Berechnung selbst.
* **Index-Pfad ist die Library-Wurzel direkt**.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api.routes` und darf :mod:`backend.core` und
:mod:`backend.utils` importieren.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable
from pathlib import Path

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.api.budget import SOURCE_BYTES_PER_PX, SYNC_WAIT_S, get_budget
from backend.api.jobs import emit_done, emit_progress, get_registry
from backend.api.routes.library import get_active_library_root
from backend.api.schemas.errors import problem_response
from backend.api.schemas.jobs import ServerEvent
from backend.api.schemas.search import (
    IndexRequest,
    IndexResponse,
    SearchHitSchema,
    SearchRequest,
    SearchResponse,
)
from backend.core import OperationCancelledError
from backend.core.fingerprints import FingerprintError, compute_fingerprint
from backend.core.index_store import (
    build_or_update_index,
    read_index,
    write_index,
)
from backend.core.similarity import top_n
from backend.utils.image_io import InvalidImageError, load_image, read_image_size

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library-index"])

_INDEX_DONE_URL = "/api/v1/index"
"""Placeholder für ``DoneEvent.preview_url`` / ``result_url`` beim Index-Job.

:class:`backend.api.schemas.jobs.DoneEvent` verlangt nicht-leere Strings
(``min_length=1``). Indexierung produziert keine fetch-baren Artefakte —
der Frontend-Pfad schaut nur auf das ``done``-Event und ruft danach
``/search`` bzw. ``/duplicates``, dereferenziert die URLs nicht. Mit dem
Endpoint-Pfad als Wert bleibt die Botschaft für einen Log-Reader
zumindest lesbar.
"""


def _no_active_library(instance: str) -> JSONResponse:
    """``400`` mit Klartext-Hinweis auf ``/library/open``."""
    return problem_response(
        status=400,
        type_="/errors/no-active-library",
        title="Keine aktive Library",
        detail="Es ist keine Library aktiv. Bitte erst /api/v1/library/open rufen.",
        instance=instance,
    )


def _index_missing(instance: str) -> JSONResponse:
    """``409`` für fehlenden ``_textureindex.json``."""
    return problem_response(
        status=409,
        type_="/errors/index-missing",
        title="Index fehlt",
        detail=(
            "Im aktiven Library-Ordner liegt kein _textureindex.json. "
            "Bitte erst /api/v1/index rufen."
        ),
        instance=instance,
    )


# --- POST /index ------------------------------------------------------------


def run_index_job(
    library_root: Path,
    rebuild: bool,
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Pool-Worker für ``POST /api/v1/index``.

    Ruft :func:`backend.core.index_store.build_or_update_index` mit einem
    :func:`backend.api.jobs.emit_progress`-Adapter und schreibt das Resultat atomar über
    :func:`backend.core.index_store.write_index`. Der Cancel-Token wird zwischen den Phasen
    geprüft — ``build_or_update_index`` selbst pollt aktuell **nicht**; ein Mittel-Lauf-Cancel
    bricht erst nach der nächsten Datei.
    """

    def _adapter(done: int, total: int) -> None:
        # ``total`` ist `len(files)` vom Pre-Walk — also >= 1, sobald überhaupt ein Bild gefunden
        # wird (ProgressEvent.total verlangt ge=1).
        if total < 1:
            return
        emit_progress(progress_cb, current=done, total=total, phase="indexing")
        # ``OperationCancelledError`` wird im Pool-Wrapper als ``CancelledEvent`` finalisiert
        # (siehe JobRegistry._worker).
        if cancel_token.is_set():
            raise OperationCancelledError("Indexierung abgebrochen")

    result = build_or_update_index(
        library_root,
        rebuild=rebuild,
        on_progress=_adapter,
    )

    if cancel_token.is_set():
        raise OperationCancelledError("Indexierung abgebrochen (vor Persist)")

    write_index(library_root, result.index)

    logger.info(
        "index job %s done: new=%d reused=%d skipped=%d removed=%d (errors=%d)",
        job_id,
        result.new_count,
        result.reused_count,
        result.skipped_count,
        result.removed_count,
        len(result.errors),
    )

    emit_done(
        progress_cb,
        get_registry(),
        job_id,
        preview_url=_INDEX_DONE_URL,
        result_url=_INDEX_DONE_URL,
    )


@router.post("/index", status_code=202)
async def post_index(body: IndexRequest) -> JSONResponse:
    """Startet einen Index-Job auf der aktiven Library-Wurzel.

    Antwort ``202`` mit :class:`IndexResponse` (``job_id`` +
    ``total_entries``); Fortschritt + Cancel laufen über
    ``/api/v1/progress/{job_id}``. Bei fehlender aktiver Library → ``400``.
    """
    library_root = get_active_library_root()
    if library_root is None:
        return _no_active_library(instance="/api/v1/index")

    # Pro Wurzel läuft höchstens ein Index-Auftrag; ein zweiter Aufruf
    # hängt sich an den laufenden. Ein Neuaufbau ist ein eigener Auftrag —
    # er würde sonst stillschweigend zum Teil-Lauf.
    job_id = get_registry().submit(
        run_index_job,
        library_root,
        body.rebuild,
        key=f"index:{library_root}:{body.rebuild}",
    )

    # ``-1`` ist die vereinbarte Kennung für „noch unbekannt": Gezählt wird
    # im Worker, der den Ordner ohnehin durchläuft; die Anzahl kommt mit dem
    # ersten ``ProgressEvent``.
    response = IndexResponse(job_id=job_id, total_entries=-1)
    return JSONResponse(status_code=202, content=response.model_dump())


# --- POST /search -----------------------------------------------------------


@router.post("/search", status_code=200)
def post_search(body: SearchRequest) -> JSONResponse:
    """Synchroner ``top_n``-Lauf auf dem persistierten Index.

    Fehlerbilder:

    * Keine aktive Library → ``400``.
    * Kein ``_textureindex.json`` im Library-Ordner → ``409``.
    * ``query_relative_path`` zeigt auf nicht-existente Datei → ``404``.
    * Datei lässt sich nicht als Bild dekodieren → ``415``.

    Erfolg: ``200`` mit :class:`SearchResponse`.
    """
    library_root = get_active_library_root()
    if library_root is None:
        return _no_active_library(instance="/api/v1/search")

    try:
        index = read_index(library_root)
    except Exception as exc:  # noqa: BLE001 — IndexStoreError + alles drüber
        logger.warning("read_index in /search fehlgeschlagen: %s", exc)
        return problem_response(
            status=409,
            type_="/errors/index-corrupt",
            title="Index ungültig",
            detail=(
                f"_textureindex.json konnte nicht gelesen werden ({exc}). "
                "Bitte /api/v1/index mit rebuild=true rufen."
            ),
            instance="/api/v1/search",
        )
    if index is None:
        return _index_missing(instance="/api/v1/search")

    candidate = (library_root / body.query_relative_path).resolve()
    try:
        candidate.relative_to(library_root)
    except ValueError:
        return problem_response(
            status=400,
            type_="/errors/path-escape",
            title="Pfad außerhalb der Library",
            detail=(
                f"query_relative_path zeigt aus der aktiven Library heraus: "
                f"{body.query_relative_path!r}"
            ),
            instance="/api/v1/search",
        )

    if not candidate.is_file():
        return problem_response(
            status=404,
            type_="/errors/source-not-found",
            title="Query-Datei nicht gefunden",
            detail=(f"Im aktiven Library-Ordner gibt es keine Datei {body.query_relative_path!r}."),
            instance="/api/v1/search",
        )

    try:
        width, height = read_image_size(candidate)
        need = width * height * SOURCE_BYTES_PER_PX
        with get_budget().reserve(need, "Die Suche", timeout_s=SYNC_WAIT_S):
            image = load_image(candidate)
    except InvalidImageError as exc:
        return problem_response(
            status=415,
            type_="/errors/invalid-image",
            title="Query-Bild ungültig",
            detail=f"Query-Datei kann nicht als Bild dekodiert werden: {exc}",
            instance="/api/v1/search",
        )

    try:
        query_fp = compute_fingerprint(image)
    except FingerprintError as exc:
        return problem_response(
            status=415,
            type_="/errors/fingerprint-failed",
            title="Fingerprint-Berechnung gescheitert",
            detail=f"Fingerprint konnte für Query-Bild nicht berechnet werden: {exc}",
            instance="/api/v1/search",
        )

    hits = top_n(query_fp, index, body.top_n)
    response = SearchResponse(
        hits=[
            SearchHitSchema(
                relative_path=hit.relative_path,
                score=hit.score,
                distance=hit.distance,
            )
            for hit in hits
        ],
        query_relative_path=body.query_relative_path,
    )
    return JSONResponse(status_code=200, content=response.model_dump())
