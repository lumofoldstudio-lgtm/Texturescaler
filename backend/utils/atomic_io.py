"""Atomares Schreiben von Dateien.

Ein direktes ``open(ziel, "wb")`` kürzt eine vorhandene Datei sofort auf 0
Byte. Bricht das Schreiben danach ab (Encoder-Fehler, voller Datenträger,
Absturz), ist die einzige Kopie verloren. Deshalb schreibt alles, was ein
bestehendes Ziel treffen kann, über :func:`atomic_target`:

1. Inhalt in eine eindeutige temporäre Datei **im Zielordner** schreiben
   (gleiches Laufwerk — nur dann ist der Tausch atomar).
2. Daten per ``fsync`` auf den Datenträger bringen.
3. Per :func:`os.replace` tauschen.

Bei jedem Fehler wird nur die eigene temporäre Datei entfernt; das Ziel
bleibt Byte für Byte unverändert.
"""

from __future__ import annotations

import contextlib
import os
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

_REPLACE_RETRIES = 5
"""Versuche beim Tausch. Virenscanner und Vorschau-Dienste halten frisch
geschriebene Dateien unter Windows für Sekundenbruchteile offen."""

_REPLACE_RETRY_DELAY_S = 0.05

TEMP_SUFFIX = ".tstmp"
"""Endung der temporären Dateien. Bewusst keine Bild-Endung, damit ein
gleichzeitiger Bibliotheks-Scan sie nicht als Textur aufnimmt."""


def _replace(source: Path, target: Path) -> None:
    for attempt in range(_REPLACE_RETRIES):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == _REPLACE_RETRIES - 1:
                raise
            time.sleep(_REPLACE_RETRY_DELAY_S * (attempt + 1))


@contextlib.contextmanager
def atomic_target(path: Path) -> Iterator[Path]:
    """Liefert einen temporären Pfad, der nach Erfolg ``path`` ersetzt.

    Ein symbolischer Link als Ziel bleibt erhalten — ersetzt wird die Datei,
    auf die er zeigt.

    Raises:
        IsADirectoryError: wenn ``path`` ein Verzeichnis ist.
        OSError: bei Schreib- oder Tausch-Fehlern (Ziel unverändert).
    """
    target = path.resolve() if path.is_symlink() else path
    if target.is_dir():
        raise IsADirectoryError(f"Ziel ist ein Verzeichnis: {target}")
    temp = target.with_name(f".{uuid.uuid4().hex}{TEMP_SUFFIX}")
    try:
        yield temp
        # ``r+b``: fsync verlangt unter Windows ein beschreibbares Handle.
        with temp.open("r+b") as handle:
            os.fsync(handle.fileno())
        _replace(temp, target)
    finally:
        with contextlib.suppress(OSError):
            temp.unlink(missing_ok=True)


def write_text_atomic(path: Path, text: str) -> None:
    """Schreibt ``text`` als UTF-8 atomar nach ``path``."""
    with atomic_target(path) as temp:
        temp.write_text(text, encoding="utf-8")
