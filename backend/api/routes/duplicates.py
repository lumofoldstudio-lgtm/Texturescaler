"""``POST /api/v1/duplicates`` — synchrone Duplikat-Cluster-Suche.

Liest den persistierten ``_textureindex.json`` aus dem aktiven Library-Ordner und ruft
:func:`backend.core.duplicates.find_duplicate_clusters`. Synchron in einem HTTP-Roundtrip — bei
1000 Einträgen unter 3 s auf Referenz-Hardware.

Fehlerbilder:

* Keine aktive Library → ``400``.
* Kein Index im aktiven Ordner → ``409``; Frontend triggert dann erst ``/index``, dann nochmal
  ``/duplicates``.
* Index korrupt (Schema-Drift) → ``409`` mit Klartext-Hinweis auf
  ``rebuild=true``.

Bewusst kein ``folder``-Argument im Request (Spiegel zu ``/index`` und
``/search``); die kanonisierte Library-Wurzel kommt aus
:func:`backend.api.routes.library.get_active_library_root`.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api.routes` und darf
:mod:`backend.core` importieren. Es nutzt
:func:`backend.core.duplicates.find_duplicate_clusters` 1:1 — keine
zusätzliche Compute-Logik in der API-Schicht.
"""

from __future__ import annotations

import logging

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from backend.api.routes.library import get_active_library_root
from backend.api.schemas.duplicates import (
    ClusterMemberSchema,
    ClusterSchema,
    DuplicatesRequest,
    DuplicatesResponse,
)
from backend.api.schemas.errors import problem_response
from backend.core.duplicates import DuplicatesError, find_duplicate_clusters
from backend.core.index_store import read_index

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library-index"])

_INSTANCE = "/api/v1/duplicates"


@router.post("/duplicates", status_code=200)
def post_duplicates(body: DuplicatesRequest) -> JSONResponse:
    """Liefert Multi-Member-Cluster + Singletons aus dem aktiven Index."""
    library_root = get_active_library_root()
    if library_root is None:
        return problem_response(
            instance=_INSTANCE,
            status=400,
            type_="/errors/no-active-library",
            title="Keine aktive Library",
            detail="Es ist keine Library aktiv. Bitte erst /api/v1/library/open rufen.",
        )

    try:
        index = read_index(library_root)
    except Exception as exc:  # noqa: BLE001 — IndexStoreError + alles drüber
        logger.warning("read_index in /duplicates fehlgeschlagen: %s", exc)
        return problem_response(
            instance=_INSTANCE,
            status=409,
            type_="/errors/index-corrupt",
            title="Index ungültig",
            detail=(
                f"_textureindex.json konnte nicht gelesen werden ({exc}). "
                "Bitte /api/v1/index mit rebuild=true rufen."
            ),
        )
    if index is None:
        return problem_response(
            instance=_INSTANCE,
            status=409,
            type_="/errors/index-missing",
            title="Index fehlt",
            detail=(
                "Im aktiven Library-Ordner liegt kein _textureindex.json. "
                "Bitte erst /api/v1/index rufen."
            ),
        )

    try:
        result = find_duplicate_clusters(
            index,
            hamming_threshold=body.hamming_threshold,
        )
    except DuplicatesError as exc:
        # Range-Verstoss bei ``hamming_threshold`` — Pydantic fängt
        # ``[0, 64]`` schon, aber die Core-Validierung bleibt der
        # autoritative Wert (siehe HAMMING_MIN/HAMMING_MAX im Core).
        return problem_response(
            instance=_INSTANCE,
            status=400,
            type_="/errors/invalid-request",
            title="Anfrage ungültig",
            detail=str(exc),
        )

    response = DuplicatesResponse(
        clusters=[
            ClusterSchema(
                cluster_id=cluster.cluster_id,
                members=[
                    ClusterMemberSchema(
                        relative_path=member.relative_path,
                        hamming_to_centroid=member.hamming_to_centroid,
                    )
                    for member in cluster.members
                ],
            )
            for cluster in result.clusters
        ],
        singletons=list(result.singletons),
        hamming_threshold=result.hamming_threshold,
        total_compared=result.total_compared,
    )
    return JSONResponse(status_code=200, content=response.model_dump())
