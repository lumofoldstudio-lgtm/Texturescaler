"""Vertraglich vollständig (Routen + ProblemDetail-Body) — funktional unimplementiert.

``POST /duplicates`` ist eine Neuanlage in :mod:`backend.api.routes.duplicates`.

Der Endpoint nimmt ``Any`` entgegen und wirft sofort die 501-Response. Das vermeidet, dass eine
Halb-API-Definition später unflexible Vertrags-Spuren hinterlässt.
"""

from __future__ import annotations

from typing import Annotated, Any

from fastapi import APIRouter, Body
from fastapi.responses import JSONResponse

from backend.api.schemas.errors import ProblemDetail

router = APIRouter(tags=["stubs"])

PROBLEM_DETAIL_MEDIA_TYPE = "application/problem+json"


def _not_implemented(path: str, detail: str) -> JSONResponse:
    """Baut eine 501-RFC-7807-Antwort."""
    problem = ProblemDetail(
        type="/errors/not-implemented",
        title="Endpoint noch nicht freigegeben",
        status=501,
        detail=detail,
        instance=path,
    )
    return JSONResponse(
        status_code=501,
        content=problem.model_dump(exclude_none=True),
        media_type=PROBLEM_DETAIL_MEDIA_TYPE,
    )


@router.post("/upscale", status_code=501, response_class=JSONResponse)
async def post_upscale(_body: Annotated[Any, Body()] = None) -> JSONResponse:
    return _not_implemented(
        "/api/v1/upscale",
        "Upscale-Workflow ist in dieser Version noch nicht verfügbar.",
    )


@router.post("/batch", status_code=501, response_class=JSONResponse)
async def post_batch(_body: Annotated[Any, Body()] = None) -> JSONResponse:
    """Stub-Endpoint für den Batch-Lauf."""
    return _not_implemented(
        "/api/v1/batch",
        "Batch-Lauf ist in dieser Version noch nicht verfügbar.",
    )
