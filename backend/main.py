"""TextureScaler-Backend — FastAPI-Entrypoint für Dev-Shell und Sidecar.

Startet uvicorn auf ``127.0.0.1:<port>`` (Port ist ein **Pflicht**-Argument, damit Aufrufer
explizit picken). Sobald der Server **gebunden** ist, geht die Zeile ``BACKEND_READY port=<port>``
auf stdout.

Verwalteter Betrieb (``--managed``, so startet die Tauri-App ihr Backend):

* ``--port 0`` — das Betriebssystem vergibt den Port, das Backend meldet ihn.
  So kann kein anderes Programm den Port dazwischen belegen.
* Pro Start entsteht ein Sitzungsschlüssel, der **nur** in der READY-Zeile
  steht (``session=<schlüssel>``). Ohne ihn lehnt die API alles ab, siehe
  :mod:`backend.api.security`.
* Über stdin meldet die App Freigaben aus den nativen Dialogen
  (:mod:`backend.api.grants`) und das Beenden. Endet stdin, ist die App weg
  und das Backend fährt herunter.

Das fertig gebaute Programm startet nur verwaltet. Ohne ``--managed`` gibt es
keinen Schlüssel; das ist der Entwicklungsmodus.

Erweiterung des Lifespans:

* :class:`backend.api.jobs.JobRegistry` wird über :func:`get_registry`
  frühzeitig angelegt — sonst entsteht der Singleton beim ersten
  Endpoint-Aufruf, was den Reaper-Task-Start verzögert.
* Die Instanz bekommt einen eigenen Arbeitsordner; Reste beendeter Instanzen
  werden geräumt (:mod:`backend.api.workspace`).
* Ein Hintergrund-``asyncio.Task`` ruft :func:`backend.api.reaper.reaper_loop`
  auf — periodischer Idle-Cleanup.
* Beim Lifespan-Exit wird der Reaper gecancelt, der Thread-Pool
  geschlossen und der eigene Arbeitsordner gelöscht.

Beispiel-Aufruf (Dev-Mode):

    python -m backend.main --port 8000
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import secrets
import signal
import socket
import sys
import threading
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from importlib.metadata import PackageNotFoundError, version
from typing import IO, Any

import uvicorn
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from backend.api import health, workspace
from backend.api.budget import ResourceLimitError, ServerBusyError
from backend.api.grants import PathNotGrantedError, grants
from backend.api.jobs import get_registry, reset_registry
from backend.api.lama import LamaUnavailableError, release_idle_lama
from backend.api.reaper import reaper_loop
from backend.api.routes import compose as compose_route
from backend.api.routes import duplicates as duplicates_route
from backend.api.routes import generate as generate_route
from backend.api.routes import images as images_route
from backend.api.routes import index_search as index_search_route
from backend.api.routes import library as library_route
from backend.api.routes import prep as prep_route
from backend.api.routes import stubs as stubs_route
from backend.api.routes import thumbnails as thumbnails_route
from backend.api.routes import tiles as tiles_route
from backend.api.routes import tiles_q as tiles_q_route
from backend.api.schemas.errors import PROBLEM_DETAIL_MEDIA_TYPE, problem_response
from backend.api.security import AccessGuard
from backend.api.websocket import router as websocket_router
from backend.core import OperationCancelledError

logger = logging.getLogger(__name__)

# CORS-Allowlist. Explizite Origins statt ``"*"`` — selbst lokal ist Wildcard ein unnötiges Risiko,
# falls parallel ein Browser auf den Backend-Port spricht.
#
# - ``tauri://localhost`` — Tauri-Prod auf Linux/macOS.
# - ``http://tauri.localhost`` — Tauri 2.x Production auf Windows (Default des
#   Custom-Protocol-Schemas; in WebView2 sichtbar als Origin). Per Default
#   ``app.windows[].useHttpsScheme = false`` -- DevTools-Bestätigung, Folgefix.
# - ``https://tauri.localhost`` — gleicher Windows-Pfad, wenn ``useHttpsScheme = true`` aktiviert
#   wird. Defensiv mit drin, damit ein Schema-Umschwung nicht stillschweigend kaputt geht.
APP_ORIGINS = [
    "tauri://localhost",
    "http://tauri.localhost",
    "https://tauri.localhost",
]
"""Herkunft der ausgelieferten App."""

DEV_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173"]
"""Vite-Dev-Server. Nur im Entwicklungsmodus erlaubt."""

__all__ = ["PROBLEM_DETAIL_MEDIA_TYPE", "create_app", "main"]

_REAPER_INTERVAL_S = 300
"""Reaper-Poll-Frequenz (5 Minuten)."""

_REAPER_IDLE_S = 3600
"""Idle-Schwelle, ab der ein Job vom Reaper geräumt wird (1 h)."""


def _read_version() -> str:
    try:
        return version("texturescaler")
    except PackageNotFoundError:
        return "0.0.0+unknown"


def _housekeeping() -> None:
    """Begrenzt Zwischenspeicher und gibt das ungenutzte KI-Modell frei."""
    workspace.prune_pool(workspace.masters_dir())
    workspace.prune_pool(workspace.cells_dir(), pattern="*.png")
    thumbnails_route.prune_cache()
    release_idle_lama()


def _build_lifespan():
    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        # Eigenen Arbeitsordner anlegen. Reste beendeter Instanzen räumt ein Thread, damit große
        # Altlasten den Start nicht bremsen.
        workspace.get_workspace()
        cleanup_task = asyncio.create_task(asyncio.to_thread(workspace.clean_abandoned))

        # Registry-Singleton zurücksetzen, damit jeder uvicorn-Lauf mit frischem Pool startet
        # (auch bei ``--reload``-Restarts).
        reset_registry()
        registry = get_registry()

        # Reaper-Task. ``asyncio.create_task`` ist absichtlich **nach** ``reset_registry()`` — der
        # Task darf nicht gegen einen abgeschalteten Pool laufen.
        reaper_task = asyncio.create_task(
            reaper_loop(
                registry,
                interval_s=_REAPER_INTERVAL_S,
                idle_s=_REAPER_IDLE_S,
                housekeeping=_housekeeping,
            )
        )

        try:
            yield
        finally:
            reaper_task.cancel()
            await asyncio.gather(reaper_task, cleanup_task, return_exceptions=True)
            registry.shutdown()
            workspace.close_workspace()

    return lifespan


def _register_exception_handlers(app: FastAPI) -> None:
    """Globale Exception-Handler für den RFC-7807-Vertrag."""

    def register(
        exc_type: type[Exception], status: int, type_uri: str, title: str, fallback: str = ""
    ) -> None:
        async def handler(_request: Request, exc: Exception) -> JSONResponse:
            return problem_response(status, type_uri, title, str(exc) or fallback)

        app.add_exception_handler(exc_type, handler)

    register(ValueError, 400, "/errors/invalid-request", "Anfrage ungültig")
    register(FileNotFoundError, 404, "/errors/source-not-found", "Datei nicht gefunden")
    register(PathNotGrantedError, 403, "/errors/path-not-granted", "Pfad nicht freigegeben")
    register(ResourceLimitError, 413, "/errors/too-large", "Zu groß für diesen Rechner")
    register(ServerBusyError, 429, "/errors/busy", "Backend ausgelastet")
    register(LamaUnavailableError, 503, "/errors/model-unavailable", "KI-Modell fehlt")
    # 499 ist der inoffizielle nginx-Code "Client Closed Request" und passt zu
    # kooperativem Cancel besser als 500.
    register(
        OperationCancelledError,
        499,
        "/errors/operation-cancelled",
        "Operation abgebrochen",
        "Operation wurde per Cancel-Token abgebrochen.",
    )


def create_app(port: int, *, session_token: str | None = None) -> FastAPI:
    """Baut die App. Mit ``session_token`` im verwalteten, geschützten Betrieb."""
    del port  # Teil des Aufruf-Vertrags; der Port wird beim Binden gemeldet.
    managed = session_token is not None
    grants.reset(enforced=managed)
    origins = APP_ORIGINS if managed else APP_ORIGINS + DEV_ORIGINS
    app = FastAPI(
        title="TextureScaler Backend",
        version=_read_version(),
        lifespan=_build_lifespan(),
        # Die interaktive Doku braucht nur die Entwicklung (``gen:types``).
        openapi_url=None if managed else "/openapi.json",
    )
    # Zuletzt hinzugefügt = außen: CORS beantwortet Preflights, die keine
    # Sitzung mitschicken können, und versieht auch Ablehnungen mit Headern.
    app.add_middleware(AccessGuard, session_token=session_token, allowed_origins=origins)
    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=False,
        allow_methods=["GET", "POST", "OPTIONS"],
        allow_headers=["Content-Type", "Authorization"],
        # Chromium/WebView2 blockt fetch-Aufrufe von Tauris ``https://tauri.localhost`` (public
        # origin) auf ``127.0.0.1`` (private network), wenn der Server nicht im Preflight
        # ``Access-Control-Allow-Private-Network: true`` antwortet. Ohne Opt-in lehnt Starlettes
        # ``CORSMiddleware`` den Preflight aktiv mit 400 ab (Body ``Disallowed CORS
        # private-network``), die eigentliche GET-Anfrage landet im Frontend als „Failed to fetch".
        # Mit Opt-in passt sie das Preflight-Response-Set entsprechend an.
        allow_private_network=True,
    )
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(generate_route.router, prefix="/api/v1")
    app.include_router(compose_route.router, prefix="/api/v1")
    app.include_router(tiles_route.router, prefix="/api/v1")
    app.include_router(tiles_q_route.router, prefix="/api/v1")
    app.include_router(library_route.router, prefix="/api/v1")
    app.include_router(thumbnails_route.router, prefix="/api/v1")
    app.include_router(prep_route.router, prefix="/api/v1")
    app.include_router(images_route.router, prefix="/api/v1")
    app.include_router(index_search_route.router, prefix="/api/v1")
    app.include_router(duplicates_route.router, prefix="/api/v1")
    app.include_router(stubs_route.router, prefix="/api/v1")
    app.include_router(websocket_router, prefix="/api/v1")
    _register_exception_handlers(app)
    return app


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        prog="backend.main",
        description="TextureScaler-Backend (FastAPI auf 127.0.0.1:<port>).",
    )
    parser.add_argument(
        "--port",
        type=int,
        required=True,
        help="TCP-Port; 0 lässt das Betriebssystem wählen.",
    )
    parser.add_argument(
        "--managed",
        action="store_true",
        help="Verwalteter Betrieb durch die Desktop-App (Sitzungsschlüssel, stdin-Kanal).",
    )
    return parser.parse_args(argv)


# --- Graceful Shutdown --------------------------------------------------------
#
# Beim parallelen Entwickeln blieben Backend-Prozesse hängen, wenn das
# Terminal-Fenster einfach geschlossen wurde — der Port 8000 war dann beim
# nächsten Start noch belegt ("WinError 10048"). Hier registrieren wir
# defensive Handler für alle Fälle, die der Host noch melden _kann_:
#
# * SIGINT (Ctrl+C) — alle Plattformen
# * SIGTERM (``docker stop``, ``kill``) — Posix; auf Windows existiert die
#   Konstante, das OS stellt das Signal aber nicht zu (Registrierung
#   schadet nicht).
# * SIGHUP (Terminal weg) — Posix. Auf Windows wandert "Fenster zu" auf
#   den Win32-Pfad ``CTRL_CLOSE_EVENT``; siehe unten.
# * SIGBREAK (Ctrl+Break) — Windows.
# * Win32-Console-Control-Handler — für ``CTRL_CLOSE_EVENT`` /
#   ``CTRL_LOGOFF_EVENT`` / ``CTRL_SHUTDOWN_EVENT``. Windows gibt uns
#   ~5 s, bis es den Prozess hart killt — deshalb der 4-s-Watchdog.
#
# **Nicht abfangbar:** ``SIGKILL`` (Posix), ``taskkill /F`` (Windows),
# Task-Manager → "Task beenden", Strom weg. Für diese Fälle bleibt
# ``scripts/dev_cleanup.ps1`` (``npm run cleanup``) als Notnagel — er
# killt den Port-Listener samt Sub-Tree.

_SHUTDOWN_FORCE_TIMEOUT_S = 4.0
"""Force-Exit-Timeout. Bewusst knapp unter dem Windows-Hart-Kill-Limit
von ~5 s für ``CTRL_CLOSE_EVENT``."""

_shutdown_lock = threading.Lock()
_shutdown_started = False
_shutdown_complete = threading.Event()
_server_ref: uvicorn.Server | None = None
# Hard-Reference auf den Win32-Callback. Wird er garbage-collected,
# crasht Windows beim nächsten Console-Event mit Access-Violation.
_win_handler_ref: Any = None


def _request_shutdown(source: str) -> None:
    """Idempotenter Shutdown-Trigger.

    Erstaufruf: Loggen, ``server.should_exit = True`` (uvicorn pollt das
    in seiner Server-Schleife und fährt den Lifespan-Teardown), 4-s-
    Watchdog scharfschalten. Zweitaufruf: harter ``os._exit(1)``, damit
    man bei hängendem Cleanup nicht "ewig" warten muss.
    """
    global _shutdown_started
    with _shutdown_lock:
        if _shutdown_started:
            logger.warning(
                "Zweites Shutdown-Signal (%s) während laufendem Cleanup — harter Exit.",
                source,
            )
            os._exit(1)
        _shutdown_started = True

    logger.info("Graceful Shutdown gestartet (Signal: %s).", source)
    watchdog = threading.Timer(_SHUTDOWN_FORCE_TIMEOUT_S, _force_exit)
    watchdog.daemon = True
    watchdog.start()

    server = _server_ref
    if server is not None:
        # Einfache Bool-Zuweisung; das GIL macht das atomar, deshalb
        # kein ``loop.call_soon_threadsafe`` nötig. uvicorn pollt das
        # Flag in der Server-Schleife und startet den Lifespan-Teardown
        # (siehe ``_build_lifespan`` → ``finally``: Reaper-Cancel,
        # JobRegistry-Shutdown, Arbeitsordner).
        server.should_exit = True


def _force_exit() -> None:
    logger.error(
        "Shutdown-Timeout %.1f s überschritten — harter Exit.",
        _SHUTDOWN_FORCE_TIMEOUT_S,
    )
    os._exit(1)


def _on_signal(signum: int, _frame: Any) -> None:
    try:
        name = signal.Signals(signum).name
    except ValueError:
        name = f"signal {signum}"
    _request_shutdown(name)


def _install_shutdown_handlers(server: uvicorn.Server) -> None:
    """Registriert die Shutdown-Pfade. Vor ``server.serve()`` aufrufen."""
    global _server_ref
    _server_ref = server

    for sig_name in ("SIGINT", "SIGTERM", "SIGHUP", "SIGBREAK"):
        sig = getattr(signal, sig_name, None)
        if sig is None:
            continue
        try:
            signal.signal(sig, _on_signal)
        except (OSError, ValueError):
            # SIGHUP-Registrierung wirft auf Windows ValueError; einzelne
            # Signale lehnt das OS evtl. mit OSError ab. Ignorieren — die
            # übrigen Pfade reichen.
            continue

    if sys.platform == "win32":
        _install_win_console_handler()


def _install_win_console_handler() -> None:
    """Win32-Console-Handler für Terminal-Close-Events.

    ``CTRL_CLOSE_EVENT`` (Fenster X), ``CTRL_LOGOFF_EVENT`` (Logout) und
    ``CTRL_SHUTDOWN_EVENT`` (System-Shutdown) werden auf Windows **nicht**
    als Python-Signal zugestellt (nur ``CTRL_C_EVENT`` → SIGINT und
    ``CTRL_BREAK_EVENT`` → SIGBREAK). Wir greifen sie über
    ``kernel32.SetConsoleCtrlHandler`` ab. Der Handler-Thread blockt, bis
    der Hauptpfad fertig ist oder der 4-s-Watchdog feuert — sonst würde
    Windows den Prozess sofort nach Return killen.
    """
    import ctypes
    from ctypes import wintypes

    global _win_handler_ref

    # Win32-Console-Control-Event-IDs (vgl. ``wincon.h``).
    ctrl_close_event = 2
    ctrl_logoff_event = 5
    ctrl_shutdown_event = 6

    name_map = {
        ctrl_close_event: "CTRL_CLOSE_EVENT",
        ctrl_logoff_event: "CTRL_LOGOFF_EVENT",
        ctrl_shutdown_event: "CTRL_SHUTDOWN_EVENT",
    }

    handler_routine = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.DWORD)

    def _handler(ctrl_type: int) -> int:
        if ctrl_type in name_map:
            _request_shutdown(name_map[ctrl_type])
            # Win32-Thread hier blockieren, damit Windows uns nicht sofort
            # killt. Eine halbe Sekunde Puffer unter dem Watchdog lassen,
            # damit der Watchdog im Notfall noch ``os._exit(1)`` macht.
            _shutdown_complete.wait(timeout=_SHUTDOWN_FORCE_TIMEOUT_S - 0.5)
            return 1  # TRUE — Event behandelt
        return 0  # FALSE — Default-Handler darf übernehmen (CTRL_C/BREAK)

    _win_handler_ref = handler_routine(_handler)
    if not ctypes.windll.kernel32.SetConsoleCtrlHandler(_win_handler_ref, True):
        # Nicht fatal: ohne Handler degradiert nur das Fenster-Close-
        # Szenario auf "Prozess wird hart beendet, Port hängt evtl.".
        logger.warning("SetConsoleCtrlHandler-Registrierung fehlgeschlagen.")


class _GracefulServer(uvicorn.Server):
    """uvicorn-Server mit deaktivierter Default-Signal-Registrierung.

    uvicorns ``install_signal_handlers`` setzt SIGINT/SIGTERM auf eigene
    Callbacks und würde unsere damit überschreiben. Wir übernehmen
    den Pfad komplett (siehe ``_install_shutdown_handlers``), damit
    Logging, Idempotenz, Watchdog und Win32-Console-Handler aus einer
    Hand kommen.
    """

    def __init__(self, config: uvicorn.Config, on_ready: Callable[[], None]) -> None:
        super().__init__(config)
        self._on_ready = on_ready

    def install_signal_handlers(self) -> None:
        return None

    async def startup(self, sockets: list[socket.socket] | None = None) -> None:
        await super().startup(sockets=sockets)
        # Erst hier lauscht der Server wirklich. Bei einem Fehlstart bleibt
        # ``started`` ``False`` und die Bereitschaft wird nie gemeldet.
        if self.started:
            self._on_ready()


# --- Verwalteter Betrieb ------------------------------------------------------


def _bind(port: int) -> socket.socket:
    """Bindet ``127.0.0.1:port`` exklusiv (``port=0``: freier Port)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    if sys.platform == "win32":
        # Ohne das könnte ein anderes Programm denselben Port mitbenutzen.
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
    else:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    try:
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        raise
    return sock


def _handle_parent_message(line: bytes) -> bool:
    """Verarbeitet eine JSON-Zeile der App. ``False`` heißt: beenden."""
    try:
        message = json.loads(line)
        if message.get("shutdown") is True:
            return False
        kind, path = message["grant"], message["path"]
        if kind == "write":
            grants.allow_write(path)
        elif kind == "root":
            grants.allow_root(path)
        else:
            raise ValueError("unbekannte Freigabe")
    except (ValueError, KeyError, TypeError, AttributeError, OSError):
        # Inhalt nicht loggen — er kann private Pfade enthalten.
        logger.warning("Unverständliche Nachricht im Prozesskanal ignoriert.")
    return True


def _watch_parent(stream: IO[bytes]) -> None:
    """Liest den Prozesskanal, bis die App ``shutdown`` schickt oder weg ist."""
    for line in stream:
        if line.strip() and not _handle_parent_message(line):
            break
    _request_shutdown("App beendet")


def main(argv: list[str] | None = None) -> int:
    args = _parse_args(argv)
    # Root-Logger für ``backend.*`` aktivieren — uvicorn konfiguriert nur seine eigenen Logger
    # (``uvicorn``, ``uvicorn.error``, ``uvicorn.access``), unser ``logger =
    # logging.getLogger(__name__)`` ohne Handler bliebe sonst stumm.
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    if getattr(sys, "frozen", False) and not args.managed:
        logger.error("Dieses Programm wird von der TextureScaler-App gestartet.")
        return 2
    session_token = secrets.token_urlsafe(32) if args.managed else None
    if session_token is None:
        logger.warning(
            "Entwicklungsmodus ohne Sitzungsschlüssel: andere Programme auf "
            "diesem Rechner können die API benutzen."
        )

    try:
        sock = _bind(args.port)
    except OSError as exc:
        logger.error("Port %d ist nicht verfügbar: %s", args.port, exc)
        return 1
    port = sock.getsockname()[1]

    def _announce() -> None:
        # ``flush=True`` ist Pflicht, sonst puffert Python die Zeile und die
        # App wartet bis zum Timeout.
        suffix = f" session={session_token}" if session_token else ""
        print(f"BACKEND_READY port={port}{suffix}", flush=True)

    app = create_app(port, session_token=session_token)
    # host=127.0.0.1: bewusst keine Netzwerk-Exponierung. Signierte URLs
    # gehören nicht ins Log — im verwalteten Betrieb kein Zugriffs-Log.
    config = uvicorn.Config(
        app, host="127.0.0.1", port=port, log_level="info", access_log=session_token is None
    )
    server = _GracefulServer(config, _announce)
    _install_shutdown_handlers(server)
    try:
        if session_token is not None:
            threading.Thread(
                target=_watch_parent, args=(sys.stdin.buffer,), name="parent", daemon=True
            ).start()
        asyncio.run(server.serve(sockets=[sock]))
    finally:
        # Win32-Console-Handler entblocken, falls er noch wartet.
        _shutdown_complete.set()
        logger.info("Backend beendet.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
