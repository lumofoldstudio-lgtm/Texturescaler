"""Pydantic-Modelle der API-Schicht.

Sammelpunkt für alle Request-/Response-/WebSocket-Schemata. Endpoints
und Tests importieren bevorzugt direkt aus den Submodulen
(``backend.api.schemas.errors``, ``backend.api.schemas.jobs``); die
Re-Exports hier sind nur für kurze ``from backend.api.schemas import
ProblemDetail``-Importe an Aufruf-Stellen gedacht, an denen die
Modul-Trennung keinen Mehrwert hat (z. B. main.py-Exception-Handler-
Registrierung).
"""

from backend.api.schemas.errors import ProblemDetail
from backend.api.schemas.generate import GenerateRequest, GenerateResponse
from backend.api.schemas.jobs import (
    CancelledEvent,
    CancelMessage,
    DoneEvent,
    ErrorEvent,
    JobStatus,
    ProgressEvent,
    ServerEvent,
)

__all__ = [
    "CancelMessage",
    "CancelledEvent",
    "DoneEvent",
    "ErrorEvent",
    "GenerateRequest",
    "GenerateResponse",
    "JobStatus",
    "ProblemDetail",
    "ProgressEvent",
    "ServerEvent",
]
