"""Job-Status-Enum + WebSocket-Event-Schemas.

Die ``Job*Event``-Modelle bilden den **Server → Client**-Pfad der WebSocket-Brücke
``/api/v1/progress/{job_id}`` ab. ``CancelMessage`` ist das einzige **Client →
Server**-Message-Format.

Alle Modelle nutzen ``type`` als Discriminator-Feld (Literal-String). Pydantic 2 erlaubt das
problemlos — der Name verschattet das Builtin ``type`` nur in der Klassendefinition, nicht global.
FastAPI emittiert die Felder als JSON-Property ``"type"``, was der WebSocket-Vertrag verlangt.
"""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated, Literal

from pydantic import BaseModel, Field

from backend.api.schemas.errors import ProblemDetail


class JobStatus(StrEnum):
    """Zustandsdiagramm eines Jobs.

    Übergänge: ``pending`` → ``running`` → (``done`` | ``error`` |
    ``cancelled``). Kein Zurück. :class:`enum.StrEnum` (Python 3.11+),
    damit Pydantic den Wert direkt als JSON-String serialisiert.
    """

    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    ERROR = "error"
    CANCELLED = "cancelled"


# --- Server → Client (WebSocket-Push) ----------------------------------------


class ProgressEvent(BaseModel):
    """Fortschritts-Tick.

    Format: ``{"type": "progress", "current": 42, "total": 200, "phase": "quilting"}``.

    * ``current``/``total`` — diskrete Schritte (z. B. Patch-Reihen).
      Die Wahl, **nicht** Prozent zu senden, ist bewusst: das Frontend
      kann selbst entscheiden, ob es ``current/total*100`` oder
      ``"42 / 200"`` anzeigt.
    * ``phase`` — Klartext-Tag der aktuellen Pipeline-Stufe
      (``"quilting"``, ``"lama_master"``, ``"upscale"``, ...). UI nutzt
      ihn nur für den Text-Label; kein State-Machine-Diskriminator.
    """

    type: Literal["progress"] = "progress"
    current: int = Field(..., ge=0)
    total: int = Field(..., ge=1)
    phase: str = Field(..., min_length=1)


class DoneEvent(BaseModel):
    """Job sauber durchgelaufen.

    ``preview_url``/``result_url`` sind **absolute Pfade** relativ zum
    Backend-Origin (z. B. ``/api/v1/preview/<job_id>``). Das Frontend
    hängt den Base-URL aus ``get_backend_port`` davor. Keine
    ``http(s)://``-Praefixe — der Server kennt seinen externen Origin
    nicht zwingend (Tauri-Wrapper).
    """

    type: Literal["done"] = "done"
    preview_url: str = Field(..., min_length=1)
    result_url: str = Field(..., min_length=1)


class ErrorEvent(BaseModel):
    """Job mit Fehler abgebrochen.

    Der ``problem``-Body folgt RFC 7807 — sieht aus wie das, was ein
    Synchron-Endpoint im Fehlerfall im HTTP-Body schickt. So muss das
    Frontend nur **ein** Error-Format kennen, egal ob ein Fehler im
    HTTP-Roundtrip oder im WebSocket-Stream auftritt.
    """

    type: Literal["error"] = "error"
    problem: ProblemDetail


class CancelledEvent(BaseModel):
    """Job wurde per ``CancelMessage`` abgebrochen.

    Bewusst leer (kein ``detail``-Feld) — die Tatsache "wurde abgebrochen" ist der gesamte
    Nachrichten-Inhalt. Falls später doch ein Grund mitkommen soll (z. B. App-Shutdown vs.
    """

    type: Literal["cancelled"] = "cancelled"


ServerEvent = Annotated[
    ProgressEvent | DoneEvent | ErrorEvent | CancelledEvent,
    Field(discriminator="type"),
]
"""Discriminated Union über alle Server-WebSocket-Events.

Wird vom WebSocket-Handler benutzt, um eingehende ``ServerEvent``-Objekte
aus dem ``asyncio.Queue`` (gefüllt vom Worker-Thread) ohne weitere
Fallunterscheidung mit ``model_dump()`` zu serialisieren.
"""


# --- Client → Server (WebSocket-Receive) -------------------------------------


class CancelMessage(BaseModel):
    """Cancel-Aufforderung vom Client.

    Format: ``{"type": "cancel"}``. Aktuell die einzige Client → Server-Nachricht im Vertrag.
    """

    type: Literal["cancel"] = "cancel"
