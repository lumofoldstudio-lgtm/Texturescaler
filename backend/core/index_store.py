"""Index-Speicher für `_textureindex.json` — Daten-Modell + Walk + atomares IO.

Persistenz-Schicht der Pipeline: dieses Modul ist die einzige File-IO-Insel in :mod:`backend.core`
neben :mod:`backend.core.quilting`'s ``quilt_to_file()``. Alle anderen Core-Module bleiben pure
NumPy-Funktionen ohne Disk-Berührung.

Strategische Entscheidungen:

* **eine `_textureindex.json` pro Wurzel, rekursive Einträge.** Pfad-Schlüssel sind
  POSIX-Forward-Slash, relativ zur Wurzel. Niemals absolut, niemals OS-spezifisch. Verschobene
  Unterordner zahlen einmaligen Re-Compute-Preis (kein Path-Tracking in V1).
* **deklarierte File-IO-Insel in `backend/core/`.** ``read_index``, ``write_index`` und der private
  ``_atomic_write_json`` sind die einzigen Funktionen hier, die das Dateisystem berühren. Der
  spätere AST-Architektur-Guard muss dieses Modul whitelisten — analog zu
  :func:`backend.core.quilting.quilt_to_file`. **Kein** FastAPI/Pydantic-Import; Walk- und
  Compute-Logik bezieht Bild-Inhalte über :mod:`backend.utils.image_io`, niemals selbst.
* **`mtime_ns + size_bytes` als Cache-Key, kein Content-Hash.** Schneller Heuristik-Vergleich pro
  Datei (ein ``stat()``-Syscall), bricht das 200-s-Budget für 100 Bilder nicht. Wer eine identisch
  große Datei mit identischer mtime ersetzt, fällt durchs Raster — akzeptabler V1-Trade-off,
  ``--rebuild`` ist der Sicherheits-Schalter.
* Pydantic gehört zur API-Schicht und kommt als ``backend/api/schemas/index.py``.
* **zwei unabhängige `schema_version`-Felder.** :data:`INDEX_SCHEMA_VERSION` ist das Format der
  Index-Datei selbst; der eingebettete :class:`backend.core.fingerprints.Fingerprint` trägt seine
  eigene ``schema_version``. V3-CLIP würde das Fingerprint-Schema hochziehen, ohne die Index-Wurzel
  zu brechen; ein additives Index-Feld würde umgekehrt :data:`INDEX_SCHEMA_VERSION` erhöhen, ohne
  den Fingerprint anzufassen.
* **atomares Schreiben über `tmp + os.replace`.** Verhindert halb-geschriebene Index-Dateien bei
  Strg+C oder Stromausfall. ``os.replace`` ist auf Windows und POSIX atomar (Python 3.3+).
* **korrupte Bilder brechen den Lauf nicht ab.** :func:`build_or_update_index` fängt
  :class:`InvalidImageError` und :class:`FingerprintError` pro Datei, loggt eine Warning und zählt
  ``skipped_count`` hoch. Andere Exceptions (``MemoryError``, ``KeyboardInterrupt``) propagieren —
  die sind System-Signal, kein Daten-Fehler.

Stand: Walk + inkrementelles Update + per-Datei-Fehler-Behandlung komplett. CLI-Wrapper kommt.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from backend.core.fingerprints import (
    Fingerprint,
    FingerprintError,
    compute_fingerprint,
)
from backend.utils.atomic_io import write_text_atomic
from backend.utils.image_io import InvalidImageError, load_image

logger = logging.getLogger(__name__)

INDEX_FILENAME = "_textureindex.json"
"""Konventioneller Dateiname. Liegt direkt in der Wurzel des `--folder`."""

INDEX_SCHEMA_VERSION = 1
"""Format-Version der Index-Wurzel. Unabhängig von `Fingerprint.schema_version`."""

_SUPPORTED_SUFFIXES: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".tiff", ".tif", ".bmp", ".webp"}
)
"""Symmetrisch zu :data:`backend.utils.image_io._SUFFIX_TO_FORMAT`.

Suffix-Vergleich erfolgt nach ``.lower()`` — ``OUT.PNG`` zählt also als PNG.
"""


class IndexStoreError(Exception):
    """Fehler im Index-Speicher-Modul.

    Analog zu :class:`backend.core.fingerprints.FingerprintError` und
    :class:`backend.core.quilting.QuiltError`. Wird geworfen bei:

    * Schema-Drift (``schema_version`` weicht von
      :data:`INDEX_SCHEMA_VERSION` ab).
    * Korrupter JSON-Struktur (fehlende Felder, falsche Typen).
    * Eingebettetem Fingerprint-Schema-Drift.
    * IO-Fehler beim Lesen/Schreiben werden in :class:`IndexStoreError`
      umgepackt mit Klartext-Hinweis (Pfad + Grund).
    """


@dataclass(frozen=True, slots=True)
class IndexEntry:
    """Ein Eintrag im :class:`TextureIndex`.

    * ``relative_path`` — POSIX-Forward-Slash, relativ zur Index-Wurzel.
      Lebt außerhalb von :meth:`to_dict` (er ist der dict-Schlüssel in
      ``TextureIndex.entries``), wird aber für O(1)-Lookup im Update-
      Pfad ein zweites Mal in der Dataclass gehalten.
    * ``mtime_ns`` / ``size_bytes`` — Cache-Key für inkrementelles Re-Index. Beides aus einem
      einzigen ``stat()``-Syscall pro Datei.
    * Trägt seine eigene ``schema_version``.
    """

    relative_path: str
    mtime_ns: int
    size_bytes: int
    fingerprint: Fingerprint

    def to_dict(self) -> dict[str, object]:
        """Serialisiert den Eintrag **ohne** ``relative_path``.

        Der Pfad ist der dict-Key in :attr:`TextureIndex.entries` und
        würde sonst doppelt im JSON liegen.
        """
        return {
            "mtime_ns": self.mtime_ns,
            "size_bytes": self.size_bytes,
            "fingerprint": self.fingerprint.to_dict(),
        }

    @classmethod
    def from_dict(cls, path: str, data: dict[str, object]) -> IndexEntry:
        """Rekonstruiert einen :class:`IndexEntry` aus :meth:`to_dict`-Output.

        ``path`` wird vom Aufrufer übergeben (er kennt den dict-Key der
        Wurzel-``entries``-Map). Backslashes im übergebenen ``path``
        werden defensiv auf Forward-Slash normalisiert — schreibend
        emittieren wir niemals ``\\``, lesend bleiben wir tolerant gegen
        einen alten Index, der vor der POSIX-Konvention geschrieben
        wurde.
        """
        if not isinstance(data, dict):
            raise IndexStoreError(f"Eintrag {path!r}: erwarte dict, war {type(data).__name__}")

        mtime_ns = data.get("mtime_ns")
        if not isinstance(mtime_ns, int) or isinstance(mtime_ns, bool):
            raise IndexStoreError(
                f"Eintrag {path!r}: mtime_ns muss int sein, war {type(mtime_ns).__name__}"
            )

        size_bytes = data.get("size_bytes")
        if not isinstance(size_bytes, int) or isinstance(size_bytes, bool):
            raise IndexStoreError(
                f"Eintrag {path!r}: size_bytes muss int sein, war {type(size_bytes).__name__}"
            )

        fp_raw = data.get("fingerprint")
        if not isinstance(fp_raw, dict):
            raise IndexStoreError(
                f"Eintrag {path!r}: fingerprint muss dict sein, war {type(fp_raw).__name__}"
            )
        try:
            fingerprint = Fingerprint.from_dict(fp_raw)
        except FingerprintError as exc:
            raise IndexStoreError(f"Eintrag {path!r}: Fingerprint ungültig — {exc}") from exc

        return cls(
            relative_path=path.replace("\\", "/"),
            mtime_ns=mtime_ns,
            size_bytes=size_bytes,
            fingerprint=fingerprint,
        )


@dataclass(frozen=True, slots=True)
class TextureIndex:
    """Wurzel-Datenstruktur des `_textureindex.json`.

    * ``schema_version`` — :data:`INDEX_SCHEMA_VERSION`. User verlassen sich darauf, dass ein
      gelesener Index dieser Klasse die aktuelle Version trägt.
    * ``generated_at`` — ISO-8601-UTC-String, ``"Z"``-Suffix. Wird vom Walker gesetzt, vom
      Aufrufer.
    * ``root`` — Konvention ``"."``. Lässt für V3 einen „Index zeigt auf einen anderen
      Ordner"-Modus offen.
    * ``entries`` — ``dict[relative_path, IndexEntry]``. O(1)-Lookup
      für den inkrementellen Update-Pfad. **Konvention:** das dict
      wird nicht in-place mutiert; Updates gehen über
      ``dataclasses.replace(idx, entries=new_dict)``.
    """

    schema_version: int
    generated_at: str
    root: str
    entries: dict[str, IndexEntry]

    def to_dict(self) -> dict[str, object]:
        """Serialisiert den Index in JSON-kompatible ``dict``-Form."""
        return {
            "schema_version": self.schema_version,
            "generated_at": self.generated_at,
            "root": self.root,
            "entries": {path: entry.to_dict() for path, entry in self.entries.items()},
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> TextureIndex:
        """Rekonstruiert den Index aus :meth:`to_dict`-Output.

        Validiert Schema-Version, Wurzel-Felder, Typen — und delegiert
        die Eintrags-Validierung an :meth:`IndexEntry.from_dict`. Bei
        einem eingebetteten Fingerprint-Schema-Drift wird der
        :class:`FingerprintError` zu :class:`IndexStoreError`
        umgepackt.
        """
        if not isinstance(data, dict):
            raise IndexStoreError(f"erwarte dict, war {type(data).__name__}")

        version = data.get("schema_version")
        if version != INDEX_SCHEMA_VERSION:
            raise IndexStoreError(
                f"unbekannte schema_version {version!r}; erwartet wird {INDEX_SCHEMA_VERSION}"
            )

        generated_at = data.get("generated_at")
        if not isinstance(generated_at, str):
            raise IndexStoreError(f"generated_at muss str sein, war {type(generated_at).__name__}")

        root = data.get("root")
        if not isinstance(root, str):
            raise IndexStoreError(f"root muss str sein, war {type(root).__name__}")

        entries_raw = data.get("entries")
        if not isinstance(entries_raw, dict):
            raise IndexStoreError(f"entries muss dict sein, war {type(entries_raw).__name__}")

        entries: dict[str, IndexEntry] = {}
        for path, entry_data in entries_raw.items():
            if not isinstance(path, str):
                raise IndexStoreError(f"entries-Schlüssel muss str sein, war {type(path).__name__}")
            entry = IndexEntry.from_dict(path, entry_data)
            entries[entry.relative_path] = entry

        return cls(
            schema_version=version,
            generated_at=generated_at,
            root=root,
            entries=entries,
        )


def _atomic_write_json(path: Path, data: dict[str, object]) -> None:
    """Schreibt ``data`` atomar als JSON nach ``path``.

    Jeder Schreiber nutzt eine eigene temporäre Datei
    (:mod:`backend.utils.atomic_io`). Auch zwei gleichzeitig laufende
    Programme hinterlassen so immer einen vollständigen Index.

    ``json.dumps`` wird mit ``indent=2``, ``sort_keys=True`` und
    ``ensure_ascii=False`` aufgerufen — diff-freundlich für git-Reviews,
    deutsche Dateinamen bleiben lesbar.
    """
    write_text_atomic(path, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))


def read_index(folder: Path) -> TextureIndex | None:
    """Liest ``<folder>/_textureindex.json`` und liefert den Index zurück.

    * Liefert ``None``, wenn die Datei nicht existiert — „Erstindex" ist
      ein normaler Pfad, kein Fehler.
    * Wirft :class:`IndexStoreError` bei kaputter JSON-Datei, Schema-Drift oder fehlenden Feldern.
      Der Pfad wird in der Fehlermeldung mitgegeben, damit man sofort sieht, welche Datei gemeint
      ist.
    """
    index_path = folder / INDEX_FILENAME
    if not index_path.exists():
        return None

    try:
        raw = index_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise IndexStoreError(f"Index konnte nicht gelesen werden: {index_path} — {exc}") from exc

    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise IndexStoreError(
            f"Index ist kein gültiges JSON: {index_path} — {exc.msg} "
            f"(Zeile {exc.lineno}, Spalte {exc.colno})"
        ) from exc

    try:
        return TextureIndex.from_dict(data)
    except IndexStoreError as exc:
        raise IndexStoreError(f"Index ungültig: {index_path} — {exc}") from exc


def write_index(folder: Path, idx: TextureIndex) -> Path:
    """Schreibt ``idx`` atomar nach ``<folder>/_textureindex.json``.

    Validiert vor dem Schreiben, dass ``idx.schema_version ==
    INDEX_SCHEMA_VERSION`` — sonst :class:`IndexStoreError`. ``OSError``
    aus dem File-IO-Pfad (Permission denied, Disk-voll, Datei wird
    verwendet) wird zu :class:`IndexStoreError` umgepackt; die CLI
    mappt das auf Exit 2.
    """
    if idx.schema_version != INDEX_SCHEMA_VERSION:
        raise IndexStoreError(
            f"Index-schema_version {idx.schema_version} ungleich erwartet {INDEX_SCHEMA_VERSION}"
        )

    index_path = folder / INDEX_FILENAME
    try:
        _atomic_write_json(index_path, idx.to_dict())
    except OSError as exc:
        raise IndexStoreError(
            f"Index konnte nicht geschrieben werden: {index_path} — {exc}"
        ) from exc
    return index_path


# --- Walk + inkrementelles Update ---------------------------------------


@dataclass(frozen=True, slots=True)
class IndexResult:
    """Rückgabe von :func:`build_or_update_index` — Index plus Zähler.

    * ``index`` — das frisch berechnete :class:`TextureIndex`. Noch **nicht** geschrieben;
      Persistenz übernimmt der CLI-Wrapper.
    * ``new_count`` / ``reused_count`` / ``skipped_count`` / ``removed_count`` — die vier Achsen
      für die Summary-Zeile.
    * ``errors`` — Liste der übersprungenen Dateien als ``(relative_path, reason)``. Defensive
      Doppelung der Logger-Warnings, damit die CLI eine deterministische Quelle für die
      Stderr-Aufzählung hat.
    """

    index: TextureIndex
    new_count: int
    reused_count: int
    skipped_count: int
    removed_count: int
    errors: tuple[tuple[str, str], ...]


def iter_image_files(folder: Path) -> Iterator[Path]:
    """Listet alle indizierbaren Bilddateien unter ``folder`` rekursiv.

    Filter:

    * ``is_file()`` — Symlinks auf Dateien zählen, Verzeichnisse nicht.
    * Suffix in :data:`_SUPPORTED_SUFFIXES` (case-insensitiv).
    * :data:`INDEX_FILENAME` und sein ``.tmp``-Pendant werden
      **explizit** ausgeschlossen — defensiv, falls jemand die Index-
      Datei zu ``_textureindex.png`` umbenennt.

    Reihenfolge ist deterministisch sortiert (``sorted(...)``), damit git-Diffs des Index
    reproduzierbar bleiben. Symlink-Loops werden nicht erkannt — Thema, falls in der Praxis nötig.
    """
    candidates = (p for p in folder.rglob("*") if p.is_file())
    filtered: list[Path] = []
    for candidate in candidates:
        name = candidate.name
        if name == INDEX_FILENAME or name == f"{INDEX_FILENAME}.tmp":
            continue
        if candidate.suffix.lower() in _SUPPORTED_SUFFIXES:
            filtered.append(candidate)
    yield from sorted(filtered)


def _utc_iso_now() -> str:
    """Aktueller UTC-Zeitstempel als ISO-8601 mit ``Z``-Suffix.

    Sekunden-Granularität reicht; Microseconds würden den Index nur aufblähen. ``+00:00`` wird zu
    ``Z`` ersetzt — JSON-Reader haben es leichter, man liest es leichter.
    """
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


def build_or_update_index(
    folder: Path,
    *,
    rebuild: bool = False,
    on_progress: Callable[[int, int], None] | None = None,
) -> IndexResult:
    """Baut oder aktualisiert den Index für ``folder``.

    Ablauf:

    1. Bestehenden Index lesen (sofern vorhanden). Bei
       :class:`IndexStoreError` und ``rebuild=False`` propagiert der
       Fehler — CLI mappt auf Exit 2. Bei ``rebuild=True`` wird der
       Lese-Fehler verschluckt und der Index komplett neu gebaut.
    2. Bilddateien sammeln (:func:`iter_image_files`).
    3. Pro Datei:
       * ``stat()``-Syscall → ``mtime_ns`` + ``size_bytes``.
       * Falls Eintrag mit gleichem Pfad **und** gleichem ``mtime_ns``
         **und** gleichem ``size_bytes`` existiert und ``rebuild`` nicht
         gesetzt → ``reused``.
       * Sonst :func:`backend.utils.image_io.load_image` +
         :func:`backend.core.fingerprints.compute_fingerprint`.
         :class:`InvalidImageError` und :class:`FingerprintError` werden
         pro Datei abgefangen, geloggt, ``skipped_count++`` — die Datei
         landet **nicht** im neuen Index.
    4. Orphan-Removal: alte Einträge ohne entsprechende Datei →
       ``removed_count++``.

    Schreibt **nicht** selbst. Persistenz ist Aufgabe des Aufrufers; Tests können so ohne
    Disk-Beschmutzung gegen die Compute-Logik prüfen.
    """
    existing_entries = _load_existing_entries(folder, rebuild=rebuild)

    files = list(iter_image_files(folder))
    total = len(files)

    new_entries: dict[str, IndexEntry] = {}
    new_count = 0
    reused_count = 0
    skipped_count = 0
    errors: list[tuple[str, str]] = []
    seen_paths: set[str] = set()

    for idx, file in enumerate(files):
        relative_path = file.relative_to(folder).as_posix()
        seen_paths.add(relative_path)
        stat = file.stat()
        mtime_ns = stat.st_mtime_ns
        size_bytes = stat.st_size

        existing = existing_entries.get(relative_path)
        if (
            existing is not None
            and existing.mtime_ns == mtime_ns
            and existing.size_bytes == size_bytes
        ):
            new_entries[relative_path] = existing
            reused_count += 1
        else:
            try:
                image = load_image(file)
                fingerprint = compute_fingerprint(image)
            except (InvalidImageError, FingerprintError) as exc:
                logger.warning("skipped %s: %s", relative_path, exc)
                errors.append((relative_path, str(exc)))
                skipped_count += 1
            else:
                new_entries[relative_path] = IndexEntry(
                    relative_path=relative_path,
                    mtime_ns=mtime_ns,
                    size_bytes=size_bytes,
                    fingerprint=fingerprint,
                )
                new_count += 1

        if on_progress is not None:
            on_progress(idx + 1, total)

    removed_count = sum(1 for path in existing_entries if path not in seen_paths)

    new_index = TextureIndex(
        schema_version=INDEX_SCHEMA_VERSION,
        generated_at=_utc_iso_now(),
        root=".",
        entries=new_entries,
    )
    return IndexResult(
        index=new_index,
        new_count=new_count,
        reused_count=reused_count,
        skipped_count=skipped_count,
        removed_count=removed_count,
        errors=tuple(errors),
    )


def _load_existing_entries(folder: Path, *, rebuild: bool) -> dict[str, IndexEntry]:
    """Liest den vorhandenen Index oder liefert ``{}`` bei `--rebuild`.

    Bei ``rebuild=False`` propagiert :class:`IndexStoreError` aus :func:`read_index` (kaputter
    Alt-Index → CLI-Exit 2). Konsequenz: ``removed_count`` ist bei ``--rebuild`` immer 0 — das ist
    korrekt, weil die alten Einträge schlicht nicht in den Vergleich eingehen.
    """
    if rebuild:
        return {}
    existing = read_index(folder)
    return dict(existing.entries) if existing is not None else {}
