"""CLI: ``find_similar`` — argparse-Wrapper für die Top-N-Suche.

Verdrahtet :func:`backend.core.similarity.top_n` mit dem Index und der Fingerprint-Berechnung.
Strukturell analog zu :mod:`backend.cli.index_folder` (Exit-Code-Tabelle, ``--quiet``-Flag,
``ValidationError``-Insel).

Schicht: ``backend.cli`` — importiert ausschließlich stdlib,
:mod:`backend.core.similarity`, :mod:`backend.core.fingerprints`,
:mod:`backend.core.index_store` und :mod:`backend.utils.image_io`.
**Kein** FastAPI, kein HTTP, keine Pydantic-Modelle.

Strategische Bezüge:

* Naive O(n)-Schleife reicht für den 100-Bild-Bench.
* Wir laden sie über :func:`backend.utils.image_io.load_image` und rufen
  :func:`backend.core.fingerprints.compute_fingerprint`. Wenn die Query zufällig im Index liegt,
  taucht sie auf Rang 1 mit Distanz 0 auf — man kann manuell überspringen, ein ``--exclude-self``
  käme erst.
* **Exit-Codes** — 0 OK, 1 Validierung (fehlende/kaputte Query, fehlender Folder, ``--top < 1``), 2
  IO (kein/korrupter Index in ``--folder``).
* ``--quiet`` dient nur dem stderr-Logger; stdout ist immer das Trefferformat (E2E-Tests
  konsumieren das ohne Stripping).

Stand: CLI bedienbar, E2E-Tests und Bench grün.
"""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from backend.core.fingerprints import FingerprintError, compute_fingerprint
from backend.core.index_store import IndexStoreError, read_index
from backend.core.similarity import top_n
from backend.utils.image_io import InvalidImageError, load_image

# Exit-Codes.
_EXIT_OK = 0
_EXIT_VALIDATION = 1
_EXIT_IO = 2

_EPILOG = """\
exit codes:
  0  OK — Trefferliste auf stdout
  1  Validierung — fehlende/kaputte Query, fehlender --folder, --top < 1
  2  IO — kein _textureindex.json im --folder oder Schema-Drift

Hinweis:
  benötigt einen vorhandenen _textureindex.json in --folder. Ist er
  nicht da oder veraltet, vorher 'python -m backend.cli.index_folder
  --folder <ordner>' laufen lassen.
"""


class ValidationError(Exception):
    """Semantische Validierung von CLI-Argumenten ist fehlgeschlagen.

    Lokale Exception, wird in :func:`main` auf Exit 1 abgebildet.
    """


def build_parser() -> argparse.ArgumentParser:
    """Erzeugt den argparse-Parser mit Required/Common-Gruppen.

    ``--query`` und ``--folder`` sind required; ``--top`` hat Default ``10``, ``--quiet`` ist ein
    Bool-Flag. Keine Gewichts-Flags — :data:`backend.core.similarity._DEFAULT_WEIGHTS` ist
    Modul-intern (kein User-Tuning auf dieser Ebene).
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli.find_similar",
        description=(
            "Suche die Top-N ähnlichsten Texturen zu einem Query-Bild "
            "in einem per index_folder.py vorindexierten Ordner."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--query",
        type=Path,
        required=True,
        metavar="PATH",
        help="Bild-Datei, deren Ähnlichkeit gegen den Index gesucht wird.",
    )
    required.add_argument(
        "--folder",
        type=Path,
        required=True,
        metavar="PATH",
        help="Wurzel des indexierten Ordners (muss _textureindex.json enthalten).",
    )

    common = parser.add_argument_group("common")
    common.add_argument(
        "--top",
        type=int,
        default=10,
        metavar="N",
        help="Anzahl der Treffer (Default: 10). Muss >= 1 sein.",
    )
    common.add_argument(
        "--quiet",
        action="store_true",
        help="Unterdrückt Logger-Info; stdout-Trefferliste bleibt.",
    )

    return parser


def validate_args(ns: argparse.Namespace) -> tuple[Path, Path, int]:
    """Semantische Validierung des argparse-Namespace.

    Geprüft wird:

    * ``--query`` muss existieren und eine reguläre Datei sein.
    * ``--folder`` muss existieren und ein Directory sein.
    * ``--top >= 1``.

    **Kein** Vorab-Check auf ``_textureindex.json`` in ``--folder`` —
    der Fehler kommt im :func:`backend.core.index_store.read_index`-Aufruf
    mit Klartext und wird auf Exit 2 gemappt.

    Wirft :class:`ValidationError`, wird in :func:`main` auf Exit 1
    abgebildet.
    """
    query: Path = ns.query
    folder: Path = ns.folder
    top: int = ns.top

    if not query.exists():
        raise ValidationError(f"--query existiert nicht: {query}.")
    if not query.is_file():
        raise ValidationError(f"--query ist keine Datei: {query}.")
    if not folder.exists():
        raise ValidationError(f"--folder existiert nicht: {folder}.")
    if not folder.is_dir():
        raise ValidationError(f"--folder ist kein Verzeichnis: {folder}.")
    if top < 1:
        raise ValidationError(f"--top muss >= 1 sein, war {top}.")
    return query, folder, top


def _print_error(message: str) -> None:
    """User-facing Fehlermeldung **ohne** Traceback nach stderr."""
    print(f"Fehler: {message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """End-to-End-Eintrittspunkt für ``python -m backend.cli.find_similar``.

    Ablauf:

    1. argparse → :func:`validate_args` (Exit 1 bei Bruch).
    2. :func:`backend.core.index_store.read_index`:
       * ``None`` → Exit 2 mit Hinweis auf ``index_folder.py``.
       * :class:`IndexStoreError` (Schema-Drift / korruptes JSON) → Exit 2
         mit Hinweis auf ``--rebuild``.
    3. :func:`backend.utils.image_io.load_image` → :class:`InvalidImageError`
       wird zu Exit 1 (Query ist eine User-Eingabe, also Validierung).
    4. :func:`backend.core.fingerprints.compute_fingerprint` →
       :class:`FingerprintError` zu Exit 1 (analoger Validierungs-Pfad).
    5. :func:`backend.core.similarity.top_n` →
       Output ``<rank>: <relative_path>  <score>%`` auf stdout.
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
        query, folder, top = validate_args(ns)
    except ValidationError as exc:
        _print_error(str(exc))
        return _EXIT_VALIDATION

    try:
        index = read_index(folder)
    except IndexStoreError as exc:
        _print_error(
            f"{exc} — ggf. mit 'python -m backend.cli.index_folder --rebuild' regenerieren."
        )
        return _EXIT_IO

    if index is None:
        _print_error(
            f"kein _textureindex.json in {folder}; vorher: "
            f"python -m backend.cli.index_folder --folder {folder}"
        )
        return _EXIT_IO

    try:
        image = load_image(query)
    except InvalidImageError as exc:
        _print_error(str(exc))
        return _EXIT_VALIDATION

    try:
        query_fp = compute_fingerprint(image)
    except FingerprintError as exc:
        _print_error(str(exc))
        return _EXIT_VALIDATION

    hits = top_n(query_fp, index, top)

    width = len(str(len(hits))) if hits else 1
    for rank, hit in enumerate(hits, start=1):
        print(f"{rank:>{width}}: {hit.relative_path}  {hit.score:6.2f}%")

    return _EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
