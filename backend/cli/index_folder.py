"""CLI: ``index_folder`` — argparse-Wrapper für den Index-Speicher.

Verdrahtet :func:`backend.core.index_store.build_or_update_index` mit einer
tqdm-Progress-Bar und einer stdout-Summary; persistiert den Lauf danach
atomar über :func:`backend.core.index_store.write_index`. Strukturell
analog zu :mod:`backend.cli.scale_texture` (tqdm + Exit-Code-Tabelle)
und :mod:`backend.cli.upscale_texture` (knappe Flag-Liste, kein
``defaults.py``-Eintrag).

Schicht: ``backend.cli`` — importiert ausschließlich stdlib,
:mod:`backend.core.index_store` und ``tqdm``. **Kein** FastAPI, kein
HTTP, kein Logger-Setup über stdlib hinaus.

Strategische Bezüge:

* **Exit-Codes** — 0 OK, 1 Validierung, 2 IO (inkl. korrupter Alt-Index ohne ``--rebuild``), 3
  reserviert.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from tqdm import tqdm

from backend.core.index_store import (
    IndexStoreError,
    build_or_update_index,
    write_index,
)

# Exit-Codes.
_EXIT_OK = 0
_EXIT_VALIDATION = 1
_EXIT_IO = 2

_EPILOG = """\
exit codes:
  0  OK — Index liegt am Pfad, auch bei skipped-Dateien
  1  Validierung — --folder fehlt oder ist keine Directory
  2  IO — Alt-Index korrupt ohne --rebuild, Schreib-/Lese-Fehler
"""


class ValidationError(Exception):
    """Semantische Validierung von CLI-Argumenten ist fehlgeschlagen.

    Lokale Exception, wird in :func:`main` auf Exit 1 abgebildet.
    """


def build_parser() -> argparse.ArgumentParser:
    """Erzeugt den argparse-Parser mit Required/Common-Gruppen.

    ``--folder`` ist die einzige required-Option; ``--rebuild`` und ``--quiet`` sind boolesche
    Flags.
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli.index_folder",
        description=(
            "Indiziere einen Texturen-Ordner inkrementell und schreibe "
            "_textureindex.json in dessen Wurzel."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--folder",
        type=Path,
        required=True,
        metavar="PATH",
        help="Wurzelverzeichnis des Index. Muss existieren und ein Directory sein.",
    )

    common = parser.add_argument_group("common")
    common.add_argument(
        "--rebuild",
        action="store_true",
        help="Ignoriert vorhandenen Index, rechnet alle Fingerprints neu.",
    )
    common.add_argument(
        "--quiet",
        action="store_true",
        help="Unterdrückt tqdm-Bar (auch bei TTY). Logger-Warnings bleiben.",
    )

    return parser


def validate_args(ns: argparse.Namespace) -> Path:
    """Semantische Validierung des argparse-Namespace.

    Geprüft wird ausschließlich, dass ``--folder`` auf eine existierende
    Directory zeigt. Schreibrechte werden **nicht** vorab geprüft —
    :func:`backend.core.index_store._atomic_write_json` meldet das beim
    eigentlichen Schreiben (TOCTOU-frei), und die CLI mappt den Fehler
    auf Exit 2.

    Wirft :class:`ValidationError`, wird in :func:`main` auf Exit 1
    abgebildet.
    """
    folder: Path = ns.folder
    if not folder.exists():
        raise ValidationError(f"--folder existiert nicht: {folder}.")
    if not folder.is_dir():
        raise ValidationError(f"--folder ist kein Verzeichnis: {folder}.")
    return folder


def _print_error(message: str) -> None:
    """User-facing Fehlermeldung **ohne** Traceback nach stderr."""
    print(f"Fehler: {message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """End-to-End-Eintrittspunkt für ``python -m backend.cli.index_folder``.

    Ablauf:

    1. argparse → :func:`validate_args` (Exit 1 bei Bruch).
    2. :func:`backend.core.index_store.build_or_update_index` mit tqdm-Callback (eine Update pro
       Datei). :class:`IndexStoreError` aus dem Lesen eines korrupten Alt-Index → Exit 2 mit
       Klartext-Hinweis auf ``--rebuild``.
    3. :func:`backend.core.index_store.write_index` → Exit 2 bei
       ``IndexStoreError`` (Permission/Disk-voll wird dort in unsere
       Exception umgepackt).
    4. Logger-Warnings je ``errors``-Eintrag (defensiv doppelt zur Walk-Phase).
    5. Summary auf stdout.
    """
    logging.basicConfig(
        level=logging.WARNING,
        format="%(levelname)s: %(message)s",
        stream=sys.stderr,
    )

    parser = build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exit_:
        # argparse hebt bei fehlenden Required-Flags ``SystemExit(2)``. Unser Schema reserviert 2
        # für IO; argparse-Exits mappen wir auf Validation (1).
        return _EXIT_VALIDATION if exit_.code != 0 else _EXIT_OK

    try:
        folder = validate_args(ns)
    except ValidationError as exc:
        _print_error(str(exc))
        return _EXIT_VALIDATION

    try:
        with tqdm(
            unit="file",
            file=sys.stderr,
            dynamic_ncols=True,
            disable=ns.quiet or not sys.stderr.isatty(),
        ) as bar:

            def _on_progress(done: int, total: int) -> None:
                # ``total`` ist erst nach dem Walk bekannt; setzen es beim
                # ersten Callback. Spätere Aufrufe lassen ``total`` stehen
                # — zuweisen wäre billig, aber unnötig.
                if bar.total != total:
                    bar.total = total
                    bar.refresh()
                bar.n = done
                bar.refresh()

            result = build_or_update_index(folder, rebuild=ns.rebuild, on_progress=_on_progress)
    except IndexStoreError as exc:
        # Alt-Index korrupt: Hinweis auf ``--rebuild`` als Notausgang.
        _print_error(f"{exc} — ggf. mit --rebuild regenerieren.")
        return _EXIT_IO

    # Defensive Logger-Doppelung: der Walk hat pro Datei schon einmal geloggt. Tests, die nur die
    # CLI fahren und den Walker mocken, bekommen so trotzdem ein deterministisches Warning-Echo.
    for relative_path, reason in result.errors:
        logging.warning("skipped %s: %s", relative_path, reason)

    try:
        index_path = write_index(folder, result.index)
    except IndexStoreError as exc:
        _print_error(str(exc))
        return _EXIT_IO

    total = result.new_count + result.reused_count
    print(
        f"Indexed: {total} (new: {result.new_count}, reused: {result.reused_count}, "
        f"skipped: {result.skipped_count}, removed: {result.removed_count})"
    )
    print(f"Index: {index_path}")
    return _EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
