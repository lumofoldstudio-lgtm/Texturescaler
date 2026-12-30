"""``GET /api/v1/thumbnail`` — Library-Thumbnail-Endpoint.

Pipeline:

1. Query-Parameter ``path`` + ``size`` parsen und validieren.
2. Path-Traversal-Schutz: ``Path(path).resolve()`` muss innerhalb der aktiven Library-Wurzel
   (gesetzt durch ``POST /library/open``) liegen.
3. Suffix-Whitelist: nur Bild-Suffixe (Symmetrie zu
   :func:`backend.core.index_store.iter_image_files`); andere → ``415``.
4. Disk-Cache unter ``~/.texturescaler/cache/thumbs/``. Cache-Key:
   ``thumb_<sha256(absolute_path)>_<size>.jpg``. Cache-Hit, wenn das Cache-File existiert UND seine
   ``mtime >= mtime(original)`` ist — sonst neu rendern. Keine Auto-Eviction.
5. Cache-Miss: ``load_image`` → :func:`backend.core.thumbnail.make_thumbnail` →
   ``save_image`` als JPG (Quality 90).
6. Response: :class:`fastapi.responses.FileResponse` (Starlette setzt
   ``Content-Length`` aus ``stat()`` und liefert ``image/jpeg``).

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api.routes` und
ruft :mod:`backend.core.thumbnail` (Pure-Funktion) sowie
:mod:`backend.utils.image_io` (File-IO). Path-Traversal-Schutz und
Disk-Cache sind API-Layer-Verantwortung — Core kennt keinen Cache.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import logging
from concurrent.futures import ThreadPoolExecutor
from email.utils import formatdate
from pathlib import Path

from fastapi import APIRouter, Query
from fastapi.responses import FileResponse

from backend.api.budget import SOURCE_BYTES_PER_PX, SYNC_WAIT_S, get_budget
from backend.api.routes.library import get_active_library_root
from backend.api.schemas.library import THUMBNAIL_JPG_QUALITY, THUMBNAIL_SIZES
from backend.api.workspace import mark_used, prune_pool
from backend.core.thumbnail import make_thumbnail
from backend.utils.image_io import (
    InvalidImageError,
    load_image_reduced,
    read_image_size,
    save_image,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["thumbnails"])

_CACHE_ROOT_NAME = ".texturescaler"
"""Hidden-Dir unter ``Path.home()`` — analog zu ``~/.texturescaler/models/``
für das LaMa-Onnx-Bundle (vgl. :mod:`backend.utils.model_store`).
Test-Hook über :func:`set_cache_root` überschreibt das.
"""

_CACHE_SUB = ("cache", "thumbs")
"""Untervezeichnis unter ``~/.texturescaler/``."""

_THUMBNAIL_MEDIA_TYPE = "image/jpeg"

_CACHE_MAX_AGE_S = 90 * 24 * 3600.0
_CACHE_MAX_BYTES = 1024**3

_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="thumb")
"""Eigener Pool: Ein scrollender Browser fordert hunderte Thumbnails an. Sie
sollen weder den Event-Loop noch laufende Rechnungen ausbremsen."""

# Wir spiegeln den Suffix-Filter aus ``index_store`` bewusst lokal, damit dieses Modul nicht an
# ``index_store._SUPPORTED_SUFFIXES`` (private) ranmuss.
_SUPPORTED_SUFFIXES: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}
)

_cache_root_override: Path | None = None
"""Test-Anker: erlaubt es, den Cache woanders hin zu legen.

Default-Verhalten (``None``): Cache liegt unter ``Path.home() /
.texturescaler/cache/thumbs/``. Tests setzen das auf ``tmp_path``,
damit ein Test-Run nicht das User-Home anpackt.
"""


class UnsupportedThumbnailSuffixError(ValueError):
    """Marker-Exception: Suffix nicht in der Bild-Whitelist.

    Wird im :func:`backend.main`-:class:`ValueError`-Handler abgefangen
    und auf 400 gemappt — der 415-Code wäre strenger HTTP-konform,
    aber der Frontend-Pfad behandelt 400 + Klartext-Message identisch
    zum 415-Fall. Eigene Exception-Klasse, damit der Handler bei Bedarf
    den Code ausdifferenzieren kann.
    """


def set_cache_root(root: Path | None) -> None:
    """Überschreibt die Cache-Wurzel (Test-Hook).

    ``root=None`` schaltet auf den Default zurück. Tests sollen das
    nach Gebrauch wieder zurücksetzen, sonst leakt der ``tmp_path`` in
    Nachfolge-Tests.
    """
    global _cache_root_override
    _cache_root_override = root


def _cache_dir() -> Path:
    """Liefert das Cache-Verzeichnis und legt es bei Bedarf an."""
    if _cache_root_override is not None:
        base = _cache_root_override
    else:
        base = Path.home() / _CACHE_ROOT_NAME
    cache = base.joinpath(*_CACHE_SUB)
    cache.mkdir(parents=True, exist_ok=True)
    return cache


def _cache_path_for(absolute_path: Path, size: int, identity: str) -> Path:
    """Cache-Pfad: ``thumb_<sha256(pfad)>_<size>_<identity>.jpg``.

    ``identity`` steckt Änderungszeit (ns) und Dateigröße der Quelle in den
    Namen. Jede Änderung — auch das Zurückspielen einer **älteren** Datei —
    führt damit zu einem neuen Eintrag.
    """
    return _cache_dir() / f"{_cache_prefix(absolute_path, size)}_{identity}.jpg"


def _cache_prefix(absolute_path: Path, size: int) -> str:
    digest = hashlib.sha256(str(absolute_path).encode("utf-8")).hexdigest()
    return f"thumb_{digest}_{size}"


def prune_cache() -> int:
    """Begrenzt den Thumbnail-Cache nach Alter und Größe."""
    return prune_pool(
        _cache_dir(),
        max_age_s=_CACHE_MAX_AGE_S,
        max_bytes=_CACHE_MAX_BYTES,
        pattern="thumb_*.jpg",
    )


def _ensure_thumbnail(source: Path, size: int, identity: str) -> Path:
    """Liefert das Thumbnail aus dem Cache oder rendert es (Worker-Thread)."""
    cache_path = _cache_path_for(source, size, identity)
    if cache_path.is_file():
        mark_used(cache_path)
        return cache_path
    try:
        width, height = read_image_size(source)
        need = width * height * SOURCE_BYTES_PER_PX
        with get_budget().reserve(need, "Das Vorschaubild", timeout_s=SYNC_WAIT_S):
            # Doppelte Zielgröße lässt INTER_AREA genug Pixel zum Mitteln.
            image = load_image_reduced(source, 2 * size)
            save_image(make_thumbnail(image, size), cache_path, quality=THUMBNAIL_JPG_QUALITY)
    except InvalidImageError as exc:
        raise ValueError(f"Bild konnte nicht geladen werden: {exc}") from exc
    for outdated in cache_path.parent.glob(f"{_cache_prefix(source, size)}*.jpg"):
        if outdated != cache_path:
            with contextlib.suppress(OSError):
                outdated.unlink()
    return cache_path


@router.get("/thumbnail", response_class=FileResponse)
async def get_thumbnail(
    path: str = Query(
        ...,
        description=(
            "Absoluter Pfad zur Bilddatei (muss innerhalb der aktiven Library-Wurzel liegen)."
        ),
    ),
    size: int = Query(
        ...,
        description="Ziel-Längsseite in Pixeln; eines von ``200``, ``512``, ``1024``.",
    ),
) -> FileResponse:
    """Liefert ein JPG-Thumbnail einer Library-Datei.

    Cache-Hit ``< 50 ms`` warm, Cache-Miss erstes Render ``< 600 ms`` cold (Office-Hardware,
    2k-Quelle → 200²).
    """
    if size not in THUMBNAIL_SIZES:
        allowed = ", ".join(str(s) for s in sorted(THUMBNAIL_SIZES))
        raise ValueError(f"size muss eines von {{{allowed}}} sein, war {size}.")

    root = get_active_library_root()
    if root is None:
        raise ValueError("Keine Library geöffnet. Bitte zuerst POST /library/open aufrufen.")

    resolved = Path(path).resolve()
    # ``is_relative_to`` ist auf Python 3.12 stabil; macht keine Disk-Prüfung,
    # nur Pfad-String-Vergleich nach Resolve. Genau das wollen wir für den
    # Path-Traversal-Check — wir vertrauen nicht auf Datei-Existenz, sondern
    # auf die Präfix-Beziehung der kanonisierten Pfade.
    if not resolved.is_relative_to(root):
        raise ValueError(f"Pfad ``{path}`` liegt nicht innerhalb der aktiven Library-Wurzel.")

    if resolved.suffix.lower() not in _SUPPORTED_SUFFIXES:
        # 415 ist konsistent zu HTTP-Semantik (Unsupported Media Type) und
        # wird vom Frontend als „dieses Suffix kennen wir nicht" gelesen.
        # FastAPI hat keinen Standard-Handler für 415; wir erzwingen es
        # über den ``ValueError``-Handler mit angereicherter Meldung.
        # ``InvalidImageError`` bei Pillow-Fehlern oben
        # mappt auch auf 400 — der Suffix-Filter hier ist die billigere
        # Vorabwehr (kein Pillow-Decode-Versuch für ``.txt``-Pfade).
        raise UnsupportedThumbnailSuffixError(
            f"Suffix ``{resolved.suffix}`` ist kein unterstütztes Bildformat."
        )

    if not resolved.is_file():
        raise FileNotFoundError(f"Bilddatei nicht gefunden: {path}")

    stat = resolved.stat()
    identity = f"{stat.st_mtime_ns:x}-{stat.st_size:x}"
    cache_path = await asyncio.get_running_loop().run_in_executor(
        _pool, _ensure_thumbnail, resolved, size, identity
    )

    # Revalidierungs-Header: ``no-cache`` zwingt den WebView, vor jeder
    # Wiederverwendung zu revalidieren statt blind aus dem eigenen Cache
    # zu liefern. ``ETag``/``Last-Modified`` leiten wir aus der Identität der
    # **Originaldatei** ab (nicht der Cache-Datei) — so ändert sich das
    # Validator-Token genau dann, wenn der User die Quelle überschreibt.
    # Wir setzen die Header explizit, damit Starlettes ``set_stat_headers``
    # (``setdefault`` aus der Cache-Datei-Stat) sie nicht überschreibt.
    etag = f'"{identity}-{size}"'
    headers = {
        "Cache-Control": "no-cache",
        "ETag": etag,
        "Last-Modified": formatdate(stat.st_mtime, usegmt=True),
    }
    return FileResponse(
        path=cache_path,
        media_type=_THUMBNAIL_MEDIA_TYPE,
        headers=headers,
    )
