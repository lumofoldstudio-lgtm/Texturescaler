"""RFC 7807 ``Problem Details``-Schema für einheitliche Error-Responses.

Wird vom zentralen ``ProblemDetailException``-Handler in
:mod:`backend.main` benutzt, der :class:`backend.core.OperationCancelledError`,
:class:`backend.core.lama_filler.LamaFillerError`,
:class:`backend.core.fingerprints.FingerprintError`, ``ValueError`` und
``FileNotFoundError` auf einen einheitlichen JSON-Body mit
``Content-Type: application/problem+json`` abbildet.

UI-Texte (``title``, ``detail``) sind deutsch; ``type``-URIs bleiben englisch für die Stabilität
der Vertrags-IDs.
"""

from __future__ import annotations

from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field


class ProblemDetail(BaseModel):
    """RFC 7807-Body für Error-Responses.

    Felder folgen dem RFC exakt:

    * ``type`` — URI-Referenz, identifiziert den Problem-Typ stabil. Wir
      nutzen relative URIs unter ``/errors/...``, z. B.
      ``/errors/operation-cancelled``. Das ist RFC-konform und vermeidet
      die Frage, was der "richtige" Host-Präfix in einer Sidecar-App
      wäre.
    * ``title`` — Kurzfassung, **deutsch**, mensch-lesbar.
    * ``status`` — der HTTP-Status, dupliziert im Body (das ist die
      RFC-7807-Konvention; Clients ohne Header-Zugriff können ihn so
      noch sehen).
    * ``detail`` — Klartext-Beschreibung, **deutsch**, mit konkreten
      Werten (Pfad, Job-ID etc.). Bewusst frei formuliert, kein
      template-Zwang.
    * ``instance`` — optional, URI-Referenz auf das konkrete Vorkommnis
      (z. B. ``/api/v1/jobs/<job_id>``). Wenn der Endpoint kein
      Job-Konzept hat, bleibt das Feld ``None`` — Pydantic emittiert es
      dann nicht.
    """

    type: str = Field(..., description="Stabile URI-ID des Problem-Typs.")
    title: str = Field(..., description="Kurzfassung, deutsch.")
    status: int = Field(..., ge=100, lt=600, description="HTTP-Status, dupliziert im Body.")
    detail: str = Field(..., description="Klartext mit konkreten Werten, deutsch.")
    instance: str | None = Field(default=None, description="URI des Vorkommnisses, optional.")


PROBLEM_DETAIL_MEDIA_TYPE = "application/problem+json"
"""RFC 7807-konformer Content-Type für ``ProblemDetail``-Responses."""


def problem_response(
    status: int, type_: str, title: str, detail: str, instance: str | None = None
) -> JSONResponse:
    """Verpackt einen Fehler als RFC-7807-Response. Einzige Stelle dafür."""
    problem = ProblemDetail(
        type=type_, title=title, status=status, detail=detail, instance=instance
    )
    return JSONResponse(
        status_code=status,
        content=problem.model_dump(exclude_none=True),
        media_type=PROBLEM_DETAIL_MEDIA_TYPE,
    )
