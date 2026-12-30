"""Zugriffsschutz der lokalen API.

Die Bindung an ``127.0.0.1`` hält das Netzwerk fern, nicht aber andere
Programme oder Webseiten auf demselben Rechner. :class:`AccessGuard` prüft
deshalb jede HTTP-Anfrage und jeden WebSocket, **bevor** eine Route läuft:

1. **Host** — nur Loopback-Namen. Verhindert DNS-Rebinding.
2. **Origin** — wenn vorhanden, muss er zur App gehören.
3. **Sitzung** (verwalteter Betrieb) — ``Authorization: Bearer <Schlüssel>``
   oder, für ``<img>``, Downloads und WebSockets, eine signierte URL. Die
   Signatur ist ein HMAC über Methode, Pfad und Query; sie gilt nur für
   genau diese eine lesende Adresse und verrät den Schlüssel nicht.
4. **Größe** — der Body wird begrenzt, bevor ihn ein Parser sieht.

Der Schlüssel entsteht pro Start neu und geht ausschließlich über die
Standardausgabe an den Elternprozess.
"""

from __future__ import annotations

import hashlib
import hmac
from collections.abc import Iterable
from urllib.parse import urlsplit

from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.api.schemas.errors import problem_response

ALLOWED_HOSTS: set[str] = {"127.0.0.1", "localhost"}
"""Erlaubte Hostnamen (ohne Port)."""

MAX_UPLOAD_BYTES = 512 * 1024**2
"""Grenze für Multipart-Bodies (Bild plus Parameter)."""

MAX_JSON_BYTES = 1024**2
"""Grenze für alle anderen Bodies."""

_SIGNATURE_PARAM = b"sig="


def sign_target(token: str, method: str, target: str) -> str:
    """Signatur für ``target`` (Pfad samt Query, wie auf der Leitung).

    ``method`` ist ``"GET"`` (auch für ``HEAD``) oder ``"WS"``. Gegenstück im
    Frontend: ``signTarget`` in ``src/api/client.ts``.
    """
    message = f"{method}\n{target}".encode()
    return hmac.new(token.encode(), message, hashlib.sha256).hexdigest()


def _split_signature(query: bytes) -> tuple[bytes, str | None]:
    """Trennt ``sig`` ab. Es muss der letzte Query-Parameter sein."""
    head, separator, last = query.rpartition(b"&")
    if not last.startswith(_SIGNATURE_PARAM):
        return query, None
    signature = last[len(_SIGNATURE_PARAM) :].decode("latin-1")
    return (head if separator else b""), signature


class AccessGuard:
    """Reine ASGI-Middleware, damit HTTP und WebSocket denselben Weg gehen."""

    def __init__(
        self,
        app: ASGIApp,
        *,
        session_token: str | None,
        allowed_origins: Iterable[str],
    ) -> None:
        self._app = app
        self._token = session_token
        self._origins = frozenset(allowed_origins)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] not in ("http", "websocket"):
            await self._app(scope, receive, send)
            return

        headers = Headers(scope=scope)
        denied = self._deny_reason(scope, headers)
        if denied is not None:
            status, title, detail = denied
            if scope["type"] == "websocket":
                # Vor ``accept`` geschlossen — der Client sieht HTTP 403.
                await send({"type": "websocket.close", "code": 1008, "reason": title})
                return
            response = problem_response(status, "/errors/access-denied", title, detail)
            await response(scope, receive, send)
            return

        if scope["type"] == "websocket":
            await self._app(scope, receive, send)
            return
        await self._limited(scope, receive, send, headers)

    # --- Prüfungen ----------------------------------------------------------

    def _deny_reason(self, scope: Scope, headers: Headers) -> tuple[int, str, str] | None:
        host = urlsplit(f"//{headers.get('host', '')}").hostname
        if host not in ALLOWED_HOSTS:
            return 403, "Host nicht erlaubt", "Die API ist nur lokal erreichbar."
        origin = headers.get("origin")
        if origin is not None and origin not in self._origins:
            return 403, "Herkunft nicht erlaubt", "Diese Seite darf die API nicht benutzen."
        if self._token is not None and not self._has_session(scope, headers):
            return 401, "Sitzung fehlt", "Die Anfrage gehört zu keiner gültigen Sitzung."
        return None

    def _has_session(self, scope: Scope, headers: Headers) -> bool:
        assert self._token is not None
        scheme, _, credential = headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer":
            return hmac.compare_digest(credential.encode(), self._token.encode())

        if scope["type"] == "websocket":
            method = "WS"
        elif scope["method"] in ("GET", "HEAD"):
            method = "GET"
        else:
            return False
        query, signature = _split_signature(scope.get("query_string", b""))
        if signature is None:
            return False
        raw_path = scope.get("raw_path") or scope["path"].encode()
        target = raw_path.decode("latin-1") + (f"?{query.decode('latin-1')}" if query else "")
        expected = sign_target(self._token, method, target)
        return hmac.compare_digest(signature.encode("latin-1"), expected.encode())

    # --- Größenlimit --------------------------------------------------------

    async def _limited(self, scope: Scope, receive: Receive, send: Send, headers: Headers) -> None:
        is_multipart = headers.get("content-type", "").startswith("multipart/form-data")
        limit = MAX_UPLOAD_BYTES if is_multipart else MAX_JSON_BYTES
        too_large = problem_response(
            413,
            "/errors/body-too-large",
            "Anfrage zu groß",
            f"Erlaubt sind höchstens {limit // 1024**2} MiB pro Anfrage.",
        )

        declared = headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit:
            await too_large(scope, receive, send)
            return

        received = 0
        exceeded = False
        started = False

        async def counted_receive() -> Message:
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    # Der Parser bekommt nichts mehr; seine Fehlerantwort
                    # ersetzt ``guarded_send`` durch die 413.
                    return {"type": "http.disconnect"}
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal started
            if exceeded and not started:
                return
            started = True
            await send(message)

        try:
            await self._app(scope, counted_receive, guarded_send)
        except Exception:
            if not exceeded or started:
                raise
        if exceeded and not started:
            await too_large(scope, receive, send)
