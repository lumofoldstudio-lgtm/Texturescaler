"""Freigaben aus den nativen Datei-Dialogen.

Das Webview darf Pfade nennen, aber nicht selbst freigeben. Im verwalteten
Betrieb (:mod:`backend.main` mit ``--managed``) meldet die Tauri-Schale jeden
Pfad, den der Nutzer im nativen Dialog bestätigt hat, über den privaten
Prozesskanal an:

* **Schreiben** — gilt genau einmal und verfällt nach einigen Minuten.
* **Bibliothekswurzel** — gilt für die laufende Sitzung, damit
  „Aktualisieren" denselben Ordner erneut öffnen darf.

Ohne verwalteten Betrieb (Entwicklung) ist die Prüfung abgeschaltet.
"""

from __future__ import annotations

import os
import threading
import time
from pathlib import Path

WRITE_GRANT_TTL_S = 15 * 60.0
"""Gültigkeit einer Schreibfreigabe. Deckt lange KI-Läufe vor dem Speichern."""

_ARRIVAL_WAIT_S = 2.0
"""Prozesskanal und HTTP-Anfrage überholen sich gelegentlich — kurz warten."""


class PathNotGrantedError(Exception):
    """Pfad wurde nicht im nativen Dialog bestätigt (HTTP 403)."""


def _canonical(path: str | Path) -> str:
    return os.path.normcase(str(Path(path).resolve()))


class GrantStore:
    def __init__(self) -> None:
        self.enforced = False
        self._changed = threading.Condition()
        self._writes: dict[str, float] = {}
        self._roots: set[str] = set()

    def reset(self, *, enforced: bool) -> None:
        with self._changed:
            self.enforced = enforced
            self._writes.clear()
            self._roots.clear()

    def allow_write(self, path: str | Path) -> None:
        with self._changed:
            self._writes[_canonical(path)] = time.monotonic() + WRITE_GRANT_TTL_S
            self._changed.notify_all()

    def allow_root(self, path: str | Path) -> None:
        with self._changed:
            self._roots.add(_canonical(path))
            self._changed.notify_all()

    def consume_write(self, path: str | Path, *, wait_s: float = _ARRIVAL_WAIT_S) -> None:
        """Verbraucht die Schreibfreigabe für ``path`` oder wirft."""
        if not self.enforced:
            return
        key = _canonical(path)
        with self._changed:
            self._changed.wait_for(lambda: key in self._writes, timeout=wait_s)
            expires = self._writes.pop(key, None)
        if expires is None or expires < time.monotonic():
            raise PathNotGrantedError(
                "Für dieses Ziel liegt keine gültige Freigabe vor. "
                "Bitte den Speicherort erneut im Dialog auswählen."
            )

    def require_root(self, path: str | Path, *, wait_s: float = _ARRIVAL_WAIT_S) -> None:
        """Prüft die Freigabe einer Bibliothekswurzel oder wirft."""
        if not self.enforced:
            return
        key = _canonical(path)
        with self._changed:
            granted = self._changed.wait_for(lambda: key in self._roots, timeout=wait_s)
        if not granted:
            raise PathNotGrantedError(
                "Dieser Ordner wurde nicht freigegeben. Bitte im Dialog auswählen."
            )


grants = GrantStore()
"""Freigaben dieser Instanz."""
