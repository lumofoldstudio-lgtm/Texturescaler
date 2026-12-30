"""Registriert einen Ordner als **aktive Library-Wurzel** und liefert die Liste der enthaltenen
Bilddateien. Die Modul-Variable :data:`_active_library_root` hält die kanonisierte Wurzel; ``GET
/thumbnail`` und ``POST /prep`` in den Schwestermodulen rufen :func:`get_active_library_root`, um
den Path-Traversal-Schutz durchzusetzen.

Konvention:

* **Disk-Walk übernimmt :func:`backend.core.index_store.iter_image_files`.** Symmetrisch zur
  Indizierung; ``_textureindex.json`` / ``.tmp`` werden dort schon ausgeschlossen, und das
  Suffix-Set ist die kanonische Bild-Whitelist.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api.routes` und
darf :mod:`backend.core` und :mod:`backend.utils` importieren.
"""

from __future__ import annotations

import logging
from pathlib import Path

from fastapi import APIRouter

from backend.api.grants import grants
from backend.api.schemas.library import (
    LibraryEntry,
    LibraryOpenRequest,
    LibraryOpenResponse,
)
from backend.core.index_store import iter_image_files

logger = logging.getLogger(__name__)

router = APIRouter(tags=["library"])

_active_library_root: Path | None = None
"""Aktuell registrierte Library-Wurzel (kanonisiert via ``Path.resolve()``).

Wird durch ``POST /library/open`` gesetzt und von
:func:`backend.api.routes.thumbnails.get_thumbnail` sowie :func:`backend.api.routes.prep.post_prep`
über :func:`get_active_library_root` gelesen (Path-Traversal-Check). ``None`` heißt: noch keine
Library geöffnet — die Schwestermodule antworten dann mit ``400``.
"""


def get_active_library_root() -> Path | None:
    """Liefert die aktuell registrierte Library-Wurzel (oder ``None``)."""
    return _active_library_root


def reset_active_library_root() -> None:
    """Setzt die aktive Wurzel zurück (Test-Anker; nicht im UI-Pfad)."""
    global _active_library_root
    _active_library_root = None


def _build_entries(root: Path) -> list[LibraryEntry]:
    """Baut die :class:`LibraryEntry`-Liste für einen Library-Ordner.

    Nicht-fatale ``stat``-Fehler (Datei während des Walks gelöscht)
    werden geloggt und stillschweigend übersprungen — der Walk soll
    den Lauf nicht abbrechen, das Frontend zeigt nur die lesbaren
    Einträge.
    """
    entries: list[LibraryEntry] = []
    for path in iter_image_files(root):
        try:
            stat = path.stat()
        except OSError as exc:
            logger.warning("library/open: stat fehlgeschlagen für %s: %s", path, exc)
            continue
        entries.append(
            LibraryEntry(
                absolute_path=str(path),
                relative_path=path.relative_to(root).as_posix(),
                filename=path.name,
                bytes=stat.st_size,
                mtime=stat.st_mtime,
                ctime=getattr(stat, "st_birthtime", None) or stat.st_ctime,
            )
        )
    return entries


@router.post("/library/open", response_model=LibraryOpenResponse, status_code=200)
def open_library(body: LibraryOpenRequest) -> LibraryOpenResponse:
    """Registriert ``folder_path`` als aktive Library-Wurzel.

    Aufrufer bekommt die Liste der enthaltenen Bilddateien zurück. Path-Traversal-Schutz für die
    Folge-Endpoints (``/thumbnail``, ``/prep``) lebt in den Schwester- modulen und liest die hier
    gesetzte Wurzel.

    Bewusst ``def`` statt ``async def``: Der Ordnerlauf kann auf Netzlaufwerken
    Sekunden dauern und läuft so in einem Thread statt im Event-Loop.

    Fehlerbilder:

    * Ordner nicht im nativen Dialog freigegeben →
      :class:`backend.api.grants.PathNotGrantedError` (403).

    * Pfad existiert nicht → :class:`FileNotFoundError` (gemappt auf
      404 in :func:`backend.main._file_not_found`).
    * Pfad existiert, ist aber keine Directory → :class:`ValueError`
      (gemappt auf 400).
    """
    global _active_library_root

    raw = Path(body.folder_path)
    grants.require_root(raw)
    if not raw.exists():
        raise FileNotFoundError(f"Library-Ordner nicht gefunden: {body.folder_path}")
    if not raw.is_dir():
        raise ValueError(f"Library-Pfad ist kein Verzeichnis: {body.folder_path}")

    resolved = raw.resolve()
    if _active_library_root is not None and _active_library_root != resolved:
        logger.info(
            "library/open: Wurzel wechselt %s -> %s (Frontend verwirft prepOps).",
            _active_library_root,
            resolved,
        )
    _active_library_root = resolved

    entries = _build_entries(resolved)
    return LibraryOpenResponse(folder_path=str(resolved), entries=entries)
