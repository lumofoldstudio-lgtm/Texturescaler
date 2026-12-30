"""Batch-Modul — sequenzielle Mehr-Datei-Verarbeitung mit Resume + Logfile.

Komposition aus :func:`backend.core.quilting.quilt`,
:func:`backend.utils.image_io.load_image`/``save_image``, :func:`backend.utils.units.cm_to_px` und
:func:`backend.core.index_store.iter_image_files`.

**Dritte File-IO-Insel in :mod:`backend.core`** neben :mod:`backend.core.index_store` und
:func:`backend.core.quilting.quilt_to_file`. Die Resume-Datei wird atomar über das
tmp+os.replace-Muster geschrieben; das Logfile geht im Append-Modus mit ``flush()`` nach jeder
Zeile. Der spätere AST-Architektur-Guard muss dieses Modul whitelisten.

Strategische Entscheidungen:

* **Frozen-Dataclasses.** :class:`BatchEntry`, :class:`BatchJob`, :class:`BatchResult` sind
  ``slots=True`` und unveränderlich. Counter liegen ausschließlich auf ``BatchResult`` (Return),
  nicht im Job — symmetrisch zu :class:`backend.core.index_store.IndexResult`.
* Source≠Output wird in der CLI validiert; Core trusts inputs.
* **Filename-Pattern opt-in.** :func:`parse_filename_dimensions` ist per Default aus; mit
  ``use_filename_pattern=True`` versucht der Builder, ``WxH`` aus dem Stem zu lesen — Fallback auf
  den globalen ``source_cm``-Parameter mit Logger-Warning.
* **Output-Schema** ``<rel-dir>/<stem>_<int W>x<int H>cm.<format>``. Die Quell-Unterordner-Struktur
  wird relativ zu ``source_folder`` gespiegelt (sonst kollidieren gleichnamige Stems aus
  verschiedenen Ordnern still auf derselben flachen Datei). Skip-by-Default bei existierendem
  Output; ``overwrite=True`` bricht den Skip auf.
* **Resume-Datei** ``_batchresume.json`` im Output-Ordner, atomar pro Eintrag geschrieben,
  Schlüssel POSIX-relativ zum Source-Folder. Vollständiger Lauf löscht die Datei
  (``_delete_resume``); SIGINT-Interrupt lässt sie liegen.
* **Logfile** ``_batchlog.txt`` im Output-Ordner, append-only, eine Zeile pro Datei. Format
  ``<UTC-Z> [VERB] <rel> <details>``. Bei zweitem Lauf (Resume) werden Zeilen unten angehängt; eine
  ``=== Lauf gestartet … ===``-Headerzeile markiert jeden Lauf.
* **Sequenziell.** ``run()`` läuft in einer Schleife, prüft ein ``signal.SIGINT``-Flag zwischen
  Files, bricht *nach* dem laufenden File ab. Doppel-SIGINT innerhalb von
  :data:`_DOUBLE_INTERRUPT_WINDOW_S` ⇒ Hard-Exit via reraised :class:`KeyboardInterrupt`.
* **Globaler Seed.** Jede Datei nutzt ``entry.seed = job_global_seed``; kein Per-File-Derivat
  (wäre beim Fortsetzen fehleranfällig).
"""

from __future__ import annotations

import contextlib
import json
import logging
import os
import re
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from backend.core.index_store import iter_image_files
from backend.core.quilting import (
    QuiltError,
    default_overlap_px,
    default_patch_px,
    quilt,
)
from backend.utils.atomic_io import write_text_atomic
from backend.utils.image_io import InvalidImageError, load_image, resample_to_dpi, save_image
from backend.utils.units import cm_to_px

logger = logging.getLogger(__name__)

RESUME_FILENAME = "_batchresume.json"
"""Konventioneller Dateiname. Liegt direkt in ``--output-folder``."""

LOG_FILENAME = "_batchlog.txt"
"""Konventioneller Dateiname. Liegt direkt in ``--output-folder``."""

RESUME_SCHEMA_VERSION = 1
"""Format-Version der Resume-Datei. Schema-Drift ⇒ :class:`BatchError`."""

_DOUBLE_INTERRUPT_WINDOW_S = 0.5
"""Zeitfenster für „panic exit" via zweitem ``Strg+C``."""

_FILENAME_PATTERN_RE = re.compile(
    r"(?P<w>\d+(?:\.\d+)?)\s*[x×]\s*(?P<h>\d+(?:\.\d+)?)",
    re.IGNORECASE,
)
"""Pattern für ``WxH``-Match im Stem.

Akzeptiert ASCII-``x`` und Unicode-``×``; case-insensitiv für ``X``;
beliebige Whitespaces zwischen Zahl und Trenner. Erster Match in
``re.search`` gewinnt — bei ``60x60_4096x4096.jpg`` ist das die Quellen-
Größe (60, 60).
"""

_SUPPORTED_FORMATS: frozenset[str] = frozenset({"png", "jpg", "tiff", "bmp", "webp"})
"""Erlaubte Output-Formate."""

_FORMAT_TO_SUFFIX: dict[str, str] = {
    "png": ".png",
    "jpg": ".jpg",
    "tiff": ".tiff",
    "bmp": ".bmp",
    "webp": ".webp",
}
"""Format → Suffix-Mapping für :func:`build_output_path`.

``jpg`` wird bewusst auf ``.jpg`` gemappt (nicht ``.jpeg``) — das ist das, was man typischerweise
erwartet, und :func:`save_image` akzeptiert beides.
"""


class BatchError(Exception):
    """Fehler im Batch-Modul.

    Geworfen bei korruptem oder schema-driftendem Resume-File, bei
    IO-Fehlern beim Logfile-Open / Resume-Write und bei
    Programmierfehlern in :func:`build_output_path`. Andere Fehler
    (per-Datei-Fehler im Lauf) landen als ``[FAILED]``-Zeile im Log und
    als ``status="failed"``-Eintrag im Resume — sie propagieren *nicht*
    als :class:`BatchError`.
    """


# --- Datenmodell --------------------------------------------------------


@dataclass(frozen=True, slots=True)
class BatchEntry:
    """Ein einzelner zu verarbeitender Datei-Auftrag.

    * ``input_path`` — absoluter Pfad ins Source-Verzeichnis.
    * ``output_path`` — absoluter Pfad ins Output-Verzeichnis,
      vorgebaut über :func:`build_output_path`.
    * ``relative_path`` — POSIX-Forward-Slash, **relativ zum
      Source-Folder**. Resume-Schlüssel und Log-Identifier in einem.
    * ``source_cm`` — Quell-Maße als ``(W, H)``. Bei ``use_filename_pattern=True`` aus dem Stem
      geparst, sonst aus dem globalen CLI-Argument.
    * ``target_cm`` — Ziel-Maße als ``(W, H)``, global aus der CLI.
    * ``dpi``, ``seed``, ``output_format`` — globale Lauf-Parameter.
    * ``tolerance``, ``num_candidates`` — Parameter für die Patch-Auswahl. Werden 1:1 an
      :func:`backend.core.quilting.quilt` durchgereicht. Höhere Toleranz / mehr Kandidaten = mehr
      Variation gegen Repetitions-Muster (Hebel 1).
    """

    input_path: Path
    output_path: Path
    relative_path: str
    source_cm: tuple[float, float]
    target_cm: tuple[float, float]
    dpi: int
    seed: int
    output_format: str
    tolerance: float
    num_candidates: int
    patch_cm: float
    """Patch-Kantenlänge in cm (Hebel 1.5 gegen Repetitions-Muster).

    Globaler Lauf-Wert, kein Per-File-Override. Wirkt nur im Quilting-Pfad (Aufruf in
    :func:`_process_entry`); der LaMa-Filler ignoriert den Wert. Default kommt aus
    :attr:`backend.cli.defaults.DEFAULTS.patch_cm` (6.0).
    """


@dataclass(frozen=True, slots=True)
class BatchJob:
    """Vollständig spezifizierter Lauf, fertig für :func:`run`.

    * ``entries`` — sortiert (Sortierung kommt aus
      :func:`backend.core.index_store.iter_image_files`).
    * ``output_folder`` — Wurzel der Output-Dateien sowie
      Verortung von ``_batchresume.json`` und ``_batchlog.txt``.
    * ``resume_path`` / ``log_path`` — vorgebaute, absolute Pfade.
    * ``overwrite`` — wenn ``True``, werden bestehende Output-Dateien überschrieben; sonst Skip.
    """

    entries: tuple[BatchEntry, ...]
    output_folder: Path
    resume_path: Path
    log_path: Path
    overwrite: bool


@dataclass(frozen=True, slots=True)
class BatchResult:
    """Zähler-Snapshot nach :func:`run` für Summary + Tests.

    Counter zählen ausschließlich, was *in diesem Lauf* erledigt wurde. Übernommene
    ``status="done"``-Einträge aus einem Resume-File schlagen sich **nicht** in ``done_count``
    nieder — man sieht in der Summary „in diesem Lauf gemacht" und im Logfile + Resume-File die
    Vollhistorie.
    """

    done_count: int
    skipped_count: int
    failed_count: int
    interrupted: bool


# --- Resume-File-Datenmodell -------------------------------------------


@dataclass(frozen=True, slots=True)
class _ResumeEntry:
    """Ein Eintrag im :class:`_ResumeFile`.

    ``status`` ∈ ``{"done", "skipped", "failed"}``. ``"pending"`` wird bewusst nicht persistiert —
    wer im Resume-File fehlt, ist schlicht noch nicht angefasst worden.
    """

    status: str
    output_relative_path: str | None
    error: str | None
    finished_at: str

    def to_dict(self) -> dict[str, object]:
        return {
            "status": self.status,
            "output_relative_path": self.output_relative_path,
            "error": self.error,
            "finished_at": self.finished_at,
        }

    @classmethod
    def from_dict(cls, path: str, data: object) -> _ResumeEntry:
        if not isinstance(data, dict):
            raise BatchError(f"Resume-Eintrag {path!r}: erwarte dict, war {type(data).__name__}")
        status = data.get("status")
        if status not in {"done", "skipped", "failed"}:
            raise BatchError(f"Resume-Eintrag {path!r}: ungültiger status {status!r}")
        output_rel = data.get("output_relative_path")
        if output_rel is not None and not isinstance(output_rel, str):
            raise BatchError(
                f"Resume-Eintrag {path!r}: output_relative_path muss str|None sein, "
                f"war {type(output_rel).__name__}"
            )
        error = data.get("error")
        if error is not None and not isinstance(error, str):
            raise BatchError(
                f"Resume-Eintrag {path!r}: error muss str|None sein, war {type(error).__name__}"
            )
        finished_at = data.get("finished_at")
        if not isinstance(finished_at, str):
            raise BatchError(
                f"Resume-Eintrag {path!r}: finished_at muss str sein, "
                f"war {type(finished_at).__name__}"
            )
        return cls(
            status=status,
            output_relative_path=output_rel,
            error=error,
            finished_at=finished_at,
        )


@dataclass(frozen=True, slots=True)
class _ResumeFile:
    """Wurzel-Datenstruktur des ``_batchresume.json``.

    ``schema_version`` ist die Format-Version (Drift ⇒
    :class:`BatchError`). ``started_at`` wird beim **aktuellen** Lauf
    gesetzt und überschreibt ggf. einen geerbten Wert aus einer
    vorherigen Run-Session — Resume-Run heißt: dieser Lauf beginnt neu.
    ``updated_at`` wird in :func:`_write_resume` bei jedem Schreiben
    auf ``_utc_iso_now()`` gesetzt.
    """

    schema_version: int
    started_at: str
    updated_at: str
    output_folder: str
    entries: dict[str, _ResumeEntry]

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "started_at": self.started_at,
            "updated_at": self.updated_at,
            "output_folder": self.output_folder,
            "entries": {key: entry.to_dict() for key, entry in self.entries.items()},
        }

    @classmethod
    def from_dict(cls, data: object) -> _ResumeFile:
        if not isinstance(data, dict):
            raise BatchError(f"Resume-Datei: erwarte dict, war {type(data).__name__}")
        version = data.get("schema_version")
        if version != RESUME_SCHEMA_VERSION:
            raise BatchError(
                f"Resume-Datei: unbekannte schema_version {version!r}; "
                f"erwartet wird {RESUME_SCHEMA_VERSION} — Resume-Datei manuell "
                f"löschen oder mit --rebuild laufen"
            )
        started_at = data.get("started_at")
        if not isinstance(started_at, str):
            raise BatchError(
                f"Resume-Datei: started_at muss str sein, war {type(started_at).__name__}"
            )
        updated_at = data.get("updated_at")
        if not isinstance(updated_at, str):
            raise BatchError(
                f"Resume-Datei: updated_at muss str sein, war {type(updated_at).__name__}"
            )
        output_folder = data.get("output_folder")
        if not isinstance(output_folder, str):
            raise BatchError(
                f"Resume-Datei: output_folder muss str sein, war {type(output_folder).__name__}"
            )
        entries_raw = data.get("entries")
        if not isinstance(entries_raw, dict):
            raise BatchError(
                f"Resume-Datei: entries muss dict sein, war {type(entries_raw).__name__}"
            )
        entries: dict[str, _ResumeEntry] = {}
        for path, entry_data in entries_raw.items():
            if not isinstance(path, str):
                raise BatchError(
                    f"Resume-Datei: entries-Schlüssel muss str sein, war {type(path).__name__}"
                )
            entries[path] = _ResumeEntry.from_dict(path, entry_data)
        return cls(
            schema_version=version,
            started_at=started_at,
            updated_at=updated_at,
            output_folder=output_folder,
            entries=entries,
        )


# --- Pure Funktionen ---------------------------------------------------------


def parse_filename_dimensions(stem: str) -> tuple[float, float] | None:
    """Erster ``WxH``-Match aus dem Dateinamen-Stem.

    Erkennt ASCII-``x`` und Unicode-``×`` als Trenner, beliebige
    Whitespaces drumherum, ganze Zahlen und Dezimalzahlen.
    Case-insensitiv für ``X``. Erster Match in ``re.search`` gewinnt
    (stabil bei ``60x60_4096x4096.jpg`` — das erste Pärchen ist die
    Quellen-Größe).

    Liefert ``None`` bei keinem Match **und** bei ``W <= 0`` oder
    ``H <= 0`` (``0x0_strange.png`` darf nicht crashen, sondern zum
    Fallback rutschen).

    Args:
        stem: ``Path.stem`` einer Datei (ohne Suffix).

    Returns:
        ``(width_cm, height_cm)`` als Floats, oder ``None``.
    """
    match = _FILENAME_PATTERN_RE.search(stem)
    if match is None:
        return None
    w = float(match.group("w"))
    h = float(match.group("h"))
    if w <= 0 or h <= 0:
        return None
    return w, h


def build_output_path(
    input_path: Path,
    source_folder: Path,
    output_folder: Path,
    target_cm: tuple[float, float],
    output_format: str,
) -> Path:
    """Baut den Output-Pfad nach Schema ``<rel-dir>/<stem>_<int W>x<int H>cm.<suffix>``.

    Die Unterordner-Struktur relativ zu ``source_folder`` wird im Output
    **gespiegelt** (``wood/oak.jpg`` → ``<out>/wood/oak_80x80cm.png``).
    Ohne die Spiegelung würden gleichnamige Stems aus verschiedenen
    Quell-Unterordnern (``wood/oak.jpg`` und ``stone/oak.jpg``) auf
    dieselbe flache Output-Datei zeigen — der zweite Lauf überschreibt
    oder überspringt still und es entsteht unbemerkter Datenverlust.

    ``target_cm`` wird über Pythons :func:`round` auf ``int`` gerundet (Banker-Rounding — ``80.5``
    → ``80``, ``80.6`` → ``81``, ``360.6`` → ``361``). Float-Targets sind erlaubt, kommen im
    Filename aber als Ganzzahl an. Dezimal-Filenames sind in V1 bewusst nicht unterstützt — man
    kann das Schema bei Bedarf in einer eigenen Insel überschreiben.

    Args:
        input_path: Source-Datei (absolut, muss unter ``source_folder`` liegen).
        source_folder: Wurzel der Quell-Suche; bestimmt den gespiegelten
            Unterordner-Pfad im Output.
        output_folder: Zielverzeichnis (absolut).
        target_cm: ``(W, H)`` in cm (gerundet auf int).
        output_format: Eintrag aus :data:`_SUPPORTED_FORMATS`.

    Returns:
        Vollständiger Output-Pfad inklusive gespiegeltem Unterordner.

    Raises:
        ValueError: ``output_format`` nicht in :data:`_SUPPORTED_FORMATS`.
    """
    if output_format not in _SUPPORTED_FORMATS:
        raise ValueError(
            f"Unbekanntes Output-Format {output_format!r}; erlaubt: {sorted(_SUPPORTED_FORMATS)}"
        )
    relative = input_path.relative_to(source_folder)
    w_int = round(target_cm[0])
    h_int = round(target_cm[1])
    suffix = _FORMAT_TO_SUFFIX[output_format]
    name = f"{relative.stem}_{w_int}x{h_int}cm{suffix}"
    return output_folder / relative.parent / name


def _utc_iso_now() -> str:
    """Aktueller UTC-Zeitstempel als ISO-8601 mit ``Z``-Suffix.

    Bewusst dupliziert aus :func:`backend.core.index_store._utc_iso_now`; falls eine vierte Stelle
    das braucht, wandert das nach ``backend/utils/timestamps.py``.
    """
    return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")


# --- IO-Funktionen ------------------------------------------------------


def _atomic_write_json(path: Path, data: dict[str, object]) -> None:
    """Atomar als JSON nach ``path`` schreiben.

    Identisches Muster zu
    :func:`backend.core.index_store._atomic_write_json` — bewusste
    Insel-Duplikation, weil beide Module ihre eigene Persistenz tragen.
    Eine vorhandene Resume-Datei bleibt bei jedem Fehler intakt.
    """
    write_text_atomic(path, json.dumps(data, indent=2, sort_keys=True, ensure_ascii=False))


def _read_resume(output_folder: Path) -> _ResumeFile | None:
    """Liest ``<output_folder>/_batchresume.json`` und liefert den Inhalt.

    * ``None`` wenn die Datei nicht existiert — kein Resume-Vorgänger.
    * :class:`BatchError` bei korruptem JSON, Schema-Drift oder
      fehlenden Feldern; der Pfad wird mitgegeben.
    """
    path = output_folder / RESUME_FILENAME
    if not path.exists():
        return None
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise BatchError(f"Resume-Datei konnte nicht gelesen werden: {path} — {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise BatchError(
            f"Resume-Datei ist kein gültiges JSON: {path} — {exc.msg} "
            f"(Zeile {exc.lineno}, Spalte {exc.colno})"
        ) from exc
    try:
        return _ResumeFile.from_dict(data)
    except BatchError as exc:
        raise BatchError(f"Resume-Datei ungültig: {path} — {exc}") from exc


def _write_resume(file: _ResumeFile, output_folder: Path) -> None:
    """Schreibt ``file`` atomar; setzt ``updated_at`` auf den aktuellen Zeitstempel.

    Frischer ``updated_at``-Wert pro Schreibvorgang verhindert, dass ein
    geerbter Snapshot „eingefroren" persistiert wird. ``OSError`` wird
    in :class:`BatchError` umgepackt — die CLI mappt das auf Exit 2.
    """
    fresh = replace(file, updated_at=_utc_iso_now())
    path = output_folder / RESUME_FILENAME
    try:
        _atomic_write_json(path, fresh.to_dict())
    except OSError as exc:
        raise BatchError(f"Resume-Datei konnte nicht geschrieben werden: {path} — {exc}") from exc


def _delete_resume(output_folder: Path) -> None:
    """Löscht die Resume-Datei; tolerant gegen :class:`FileNotFoundError`.

    Wird am Ende eines vollständigen Laufs aufgerufen. Bei Interrupt bleibt die Datei liegen — der
    Aufrufer entscheidet.
    """
    path = output_folder / RESUME_FILENAME
    with contextlib.suppress(FileNotFoundError):
        os.unlink(path)


# --- Builder -----------------------------------------------------------------


def collect_entries(
    source_folder: Path,
    output_folder: Path,
    *,
    source_cm: tuple[float, float],
    target_cm: tuple[float, float],
    dpi: int,
    seed: int,
    output_format: str,
    use_filename_pattern: bool,
    tolerance: float,
    num_candidates: int,
    patch_cm: float,
) -> tuple[BatchEntry, ...]:
    """Sammelt alle indizierbaren Bilder unter ``source_folder`` als Entries.

    Reihenfolge ist deterministisch (kommt aus :func:`backend.core.index_store.iter_image_files`).
    Pattern-Parsing läuft bei ``use_filename_pattern=True`` über :func:`parse_filename_dimensions`;
    Fallback auf den globalen ``source_cm`` mit Logger-Warning. Fehlende Pattern-Match-Stellen
    bleiben **nicht** stumm — man soll im stderr-Log sehen, welche Dateien das Pattern verfehlt
    haben.

    ``output_format`` wird hier vorab validiert, damit ein
    Programmierfehler in der CLI nicht erst beim ersten ``save_image``
    auffällt.

    Raises:
        ValueError: ``output_format`` nicht in
            :data:`_SUPPORTED_FORMATS`.
    """
    if output_format not in _SUPPORTED_FORMATS:
        raise ValueError(
            f"Unbekanntes Output-Format {output_format!r}; erlaubt: {sorted(_SUPPORTED_FORMATS)}"
        )
    entries: list[BatchEntry] = []
    for input_path in iter_image_files(source_folder):
        relative_path = input_path.relative_to(source_folder).as_posix()
        entry_source_cm = source_cm
        if use_filename_pattern:
            parsed = parse_filename_dimensions(input_path.stem)
            if parsed is None:
                logger.warning("pattern-parse fallback: %s — kein WxH im Namen", relative_path)
            else:
                entry_source_cm = parsed
        output_path = build_output_path(
            input_path, source_folder, output_folder, target_cm, output_format
        )
        entries.append(
            BatchEntry(
                input_path=input_path,
                output_path=output_path,
                relative_path=relative_path,
                source_cm=entry_source_cm,
                target_cm=target_cm,
                dpi=dpi,
                seed=seed,
                output_format=output_format,
                tolerance=tolerance,
                num_candidates=num_candidates,
                patch_cm=patch_cm,
            )
        )
    targets = {str(entry.output_path).casefold() for entry in entries}
    if len(targets) != len(entries):
        raise BatchError(
            "Mehrere Quelldateien ergäben dieselbe Ausgabedatei (gleicher Name, andere Endung)."
        )
    return tuple(entries)


def build_job(
    source_folder: Path,
    output_folder: Path,
    *,
    source_cm: tuple[float, float],
    target_cm: tuple[float, float],
    dpi: int,
    seed: int,
    output_format: str,
    use_filename_pattern: bool,
    overwrite: bool,
    tolerance: float,
    num_candidates: int,
    patch_cm: float,
) -> BatchJob:
    """Wrapper, der :func:`collect_entries` + Pfad-Konstanten zusammenbaut.

    Source-≠-Output-Validierung ist Aufgabe des CLI-``validate_args`` — Core trusts inputs.
    """
    entries = collect_entries(
        source_folder,
        output_folder,
        source_cm=source_cm,
        target_cm=target_cm,
        dpi=dpi,
        seed=seed,
        output_format=output_format,
        use_filename_pattern=use_filename_pattern,
        tolerance=tolerance,
        num_candidates=num_candidates,
        patch_cm=patch_cm,
    )
    return BatchJob(
        entries=entries,
        output_folder=output_folder,
        resume_path=output_folder / RESUME_FILENAME,
        log_path=output_folder / LOG_FILENAME,
        overwrite=overwrite,
    )


# --- Lauf ---------------------------------------------------------------


def _process_entry(entry: BatchEntry) -> None:
    """Lädt, quiltet und speichert einen einzelnen Entry.

    Hot-Path-Wrapper, damit :func:`run` lesbar bleibt. ``tolerance``, ``num_candidates`` und
    ``patch_cm`` kommen aus dem ``entry``. Die ``overlap_px``-Heuristik bleibt algorithmisch
    (``patch_px // 4``, siehe :func:`backend.core.quilting.default_overlap_px`).

    Vor dem Quilting wird die geladene Source über :func:`backend.utils.image_io.resample_to_dpi`
    in den Ziel-px/cm-Raum (``entry.dpi``) gebracht. Ohne diesen Schritt ignoriert :func:`quilt`
    die ``source_cm``-Angabe und sampelt Patches in Roh-Source-Pixeln → Output im falschen Maßstab
    (Fix).
    """
    image = load_image(entry.input_path)
    image = resample_to_dpi(image, entry.source_cm, entry.dpi)
    target_h_px = cm_to_px(entry.target_cm[1], entry.dpi)
    target_w_px = cm_to_px(entry.target_cm[0], entry.dpi)
    target_px = (target_h_px, target_w_px)
    patch_px = default_patch_px(entry.dpi, patch_cm=entry.patch_cm)
    overlap_px = default_overlap_px(patch_px)
    out = quilt(
        image,
        target_px,
        patch_px=patch_px,
        overlap_px=overlap_px,
        num_candidates=entry.num_candidates,
        tolerance=entry.tolerance,
        seed=entry.seed,
    )
    # Gespiegelter Unterordner existiert beim ersten Treffer noch nicht — vor dem Schreiben
    # anlegen, sonst scheitert save_image.
    entry.output_path.parent.mkdir(parents=True, exist_ok=True)
    save_image(out, entry.output_path)


def run(
    job: BatchJob,
    *,
    on_progress: Callable[[int, int], None] | None = None,
    rebuild: bool = False,
) -> BatchResult:
    """Führt einen :class:`BatchJob` sequenziell aus.

    Ablauf:

    1. Resume-Datei lesen — bei ``rebuild=True`` ignoriert; sonst
       wird sie bei :class:`BatchError` propagiert (kaputter Resume).
    2. SIGINT-Handler installieren (``try/finally`` zum Restoren).
    3. Logfile im Append-Modus öffnen — ``OSError`` ⇒
       :class:`BatchError`.
    4. Schleife über ``job.entries``; pro Entry:

       a. Resume-``done``-Skip (kein Counter, kein Log).
       b. Output existiert + ``overwrite=False`` → ``[SKIPPED]``-Log
          + Resume-Eintrag, Counter, ``on_progress``.
       c. Sonst: ``_process_entry``; Erfolg ⇒ ``[DONE]``-Log +
          ``status="done"``-Resume; bekannter Fehler ⇒ ``[FAILED]`` +
          ``status="failed"``.
       d. Resume-Datei nach jedem Eintrag atomar schreiben.
       e. SIGINT-Flag prüfen — gesetzt ⇒ Schleife abbrechen
          (``interrupted=True``).

    5. Bei vollständigem Lauf (kein Interrupt): Resume-Datei löschen,
       ``=== Lauf beendet ===``-Zeile loggen.
       Bei Interrupt: Resume-Datei bleibt, Hinweis-Zeile im Log.

    ``MemoryError``, ``KeyboardInterrupt`` (Doppel-SIGINT) und
    unerwartete Exceptions propagieren — die sind System-Signal, kein
    per-Datei-Fehler.

    Args:
        job: Vorbereiteter :class:`BatchJob`.
        on_progress: Optional ``(done+skipped+failed, total)``-Hook.
            Wird **nach** jedem verarbeiteten Eintrag aufgerufen
            (Resume-Skip-Pfad ruft den Hook nicht — der Aufrufer sieht
            keinen Counter-Sprung für übernommene Files).
        rebuild: Ignoriert eine vorhandene Resume-Datei und rechnet
            alle Entries neu. ``done_count`` zählt entsprechend alle
            Entries.

    Returns:
        :class:`BatchResult` mit Lauf-internen Countern.

    Raises:
        BatchError: Resume-Datei korrupt (ohne ``rebuild``); Logfile
            kann nicht geöffnet werden; Resume-Datei kann nicht
            geschrieben werden.
    """
    existing_resume = None if rebuild else _read_resume(job.output_folder)
    existing_entries: dict[str, _ResumeEntry] = (
        dict(existing_resume.entries) if existing_resume is not None else {}
    )

    started_at = _utc_iso_now()
    resume = _ResumeFile(
        schema_version=RESUME_SCHEMA_VERSION,
        started_at=started_at,
        updated_at=started_at,
        output_folder=str(job.output_folder),
        entries=dict(existing_entries),
    )

    interrupt_state = {"interrupted": False, "last_time": 0.0}
    original_handler = signal.getsignal(signal.SIGINT)

    def _sigint_handler(signum, frame):  # noqa: ARG001 — Standard-Handler-Signatur
        now = time.monotonic()
        if (
            interrupt_state["interrupted"]
            and (now - interrupt_state["last_time"]) < _DOUBLE_INTERRUPT_WINDOW_S
        ):
            # „Panic exit": Default-Handler restoren und reraise.
            signal.signal(signal.SIGINT, original_handler)
            raise KeyboardInterrupt
        interrupt_state["interrupted"] = True
        interrupt_state["last_time"] = now

    done_count = 0
    skipped_count = 0
    failed_count = 0
    total = len(job.entries)
    interrupted = False

    try:
        try:
            # ``with open(...)`` wäre lesbarer, aber dann müsste der
            # ``signal.signal``-Block im selben ``with``-Body liegen, und der
            # Restore-finally müsste *innerhalb* des ``with`` stehen — das
            # verschachtelt zwei try-Pfade, die hier sauber getrennt sind:
            # eine Exception aus dem Open ist :class:`BatchError`, eine aus dem
            # Lauf-Body propagiert (oder ist per-Datei-Fehler oben gefangen).
            log_file = open(job.log_path, "a", encoding="utf-8")  # noqa: SIM115
        except OSError as exc:
            raise BatchError(
                f"Logfile konnte nicht geöffnet werden: {job.log_path} — {exc}"
            ) from exc

        signal.signal(signal.SIGINT, _sigint_handler)

        try:
            log_file.write(
                f"=== Lauf gestartet {started_at} (entries={total}, "
                f"output={job.output_folder}) ===\n"
            )
            log_file.flush()

            for entry in job.entries:
                if interrupt_state["interrupted"]:
                    interrupted = True
                    break

                rel = entry.relative_path
                # POSIX-Pfad relativ zum Output-Ordner — inkl. gespiegeltem Unterordner. Bei
                # verschachtelten Quellen sonst mehrdeutig (gleicher Leaf-Name aus verschiedenen
                # Quell-Ordnern).
                out_rel = entry.output_path.relative_to(job.output_folder).as_posix()
                existing = existing_entries.get(rel)

                # 1) Resume-Skip: vorheriger Lauf hat den Eintrag schon erledigt.
                #    Kein Counter-Increment, kein Log — der Eintrag bleibt
                #    transparent für die Lauf-Summary.
                if existing is not None and existing.status == "done" and not rebuild:
                    continue

                # 2) Output existiert + kein --overwrite → Skip. Greift unabhängig vom
                #    Resume-Status (failed/skipped/None); man kann mit --overwrite forcieren.
                if entry.output_path.exists() and not job.overwrite:
                    finished_at = _utc_iso_now()
                    log_file.write(
                        f"{finished_at} [SKIPPED] {rel}  -> {out_rel}  "
                        f"(existiert, kein --overwrite)\n"
                    )
                    log_file.flush()
                    new_entry = _ResumeEntry(
                        status="skipped",
                        output_relative_path=out_rel,
                        error=None,
                        finished_at=finished_at,
                    )
                    resume = replace(
                        resume,
                        entries={**resume.entries, rel: new_entry},
                    )
                    _write_resume(resume, job.output_folder)
                    skipped_count += 1
                    if on_progress is not None:
                        on_progress(done_count + skipped_count + failed_count, total)
                    continue

                # 3) Echte Verarbeitung: load → quilt → save.
                start_t = time.perf_counter()
                try:
                    _process_entry(entry)
                except (InvalidImageError, QuiltError, OSError, ValueError) as exc:
                    finished_at = _utc_iso_now()
                    error_str = f"{type(exc).__name__}: {exc}"
                    log_file.write(f"{finished_at} [FAILED]  {rel}  {error_str}\n")
                    log_file.flush()
                    new_entry = _ResumeEntry(
                        status="failed",
                        output_relative_path=None,
                        error=error_str,
                        finished_at=finished_at,
                    )
                    resume = replace(
                        resume,
                        entries={**resume.entries, rel: new_entry},
                    )
                    _write_resume(resume, job.output_folder)
                    failed_count += 1
                else:
                    duration = time.perf_counter() - start_t
                    finished_at = _utc_iso_now()
                    log_file.write(
                        f"{finished_at} [DONE]    {rel} -> {out_rel}  ({duration:.1f}s)\n"
                    )
                    log_file.flush()
                    new_entry = _ResumeEntry(
                        status="done",
                        output_relative_path=out_rel,
                        error=None,
                        finished_at=finished_at,
                    )
                    resume = replace(
                        resume,
                        entries={**resume.entries, rel: new_entry},
                    )
                    _write_resume(resume, job.output_folder)
                    done_count += 1

                if on_progress is not None:
                    on_progress(done_count + skipped_count + failed_count, total)

            # Schleife endet entweder regulär oder durch break (interrupted).
            interrupted = interrupted or interrupt_state["interrupted"]

            if interrupted:
                log_file.write(f"=== Unterbrochen, Resume-Datei bleibt: {job.resume_path} ===\n")
                log_file.flush()
            else:
                log_file.write(f"=== Lauf beendet {_utc_iso_now()} ===\n")
                log_file.flush()
        finally:
            log_file.close()

        if not interrupted:
            _delete_resume(job.output_folder)
    finally:
        signal.signal(signal.SIGINT, original_handler)

    return BatchResult(
        done_count=done_count,
        skipped_count=skipped_count,
        failed_count=failed_count,
        interrupted=interrupted,
    )
