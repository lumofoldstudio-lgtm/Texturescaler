"""CLI: ``upscale_texture`` — Pipeline-Wrapper für Lanczos/Bicubic-Upscaling.

Argparse-Skeleton, :class:`ValidatedArgs`-Datenklasse, ein reiner Validierungs-Helper
:func:`validate_args` und :func:`main` mit Exit-Code-Mapping.

Schicht: ``backend.cli`` — importiert ausschließlich stdlib, :mod:`backend.cli.defaults`,
:mod:`backend.core.upscaling` und :mod:`backend.utils.image_io`. **Kein** FastAPI, kein HTTP, kein
Logger-Setup über stdlib hinaus, **kein tqdm**.

Der Mode-Choice-Set wird über :func:`typing.get_args` aus
:data:`backend.core.upscaling.Mode` abgeleitet (Single-Source-of-Truth):
wenn jemand den Mode-Typ erweitert, ohne die CLI mitzuziehen, brechen die
Tests sofort.

Duplikation gegenüber :mod:`backend.cli.scale_texture` (Suffix-Map, Exit-Konstanten,
``_print_error``, ``_infer_format_from_path``) ist bewusst — zwei CLIs sind kein
Abstraktions-Anlass. Falls eine dritte CLI dazukommt, wandert das gemeinsame Material nach
``backend/cli/_shared.py``.
"""

from __future__ import annotations

import argparse
import math
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import cast, get_args

from backend.cli.defaults import DEFAULTS
from backend.core.upscaling import Mode, UpscaleError, upscale
from backend.utils.image_io import InvalidImageError, load_image, save_image

# Exit-Codes.
_EXIT_OK = 0
_EXIT_VALIDATION = 1
_EXIT_IO = 2
_EXIT_ALGORITHM = 3

# Suffix → Format-Mapping. Bewusst nur die fünf kanonischen Suffixe; ``.jpeg``
# oder ``.tif`` führen zu einem klaren Validierungs-Fehler statt still auf
# ``jpg``/``tiff`` zu fallen — wer das will, setzt ``--format`` explizit.
_SUFFIX_TO_FORMAT: dict[str, str] = {
    ".png": "png",
    ".jpg": "jpg",
    ".tiff": "tiff",
    ".bmp": "bmp",
    ".webp": "webp",
}

_ALLOWED_FORMATS: frozenset[str] = frozenset(_SUFFIX_TO_FORMAT.values())

# Erlaubte Modi: aus dem Core-Typ abgeleitet, damit beide Seiten der
# Mode-Tabelle synchron bleiben.
_ALLOWED_MODES: tuple[str, ...] = get_args(Mode)

_EPILOG = """\
exit codes:
  0  OK — Output liegt am angegebenen Pfad
  1  Validierung — fehlende/ungültige Flags, semantische Verstöße
  2  IO — Input-Datei nicht lesbar, Output-Pfad nicht schreibbar
  3  Algorithmus — upscale() schlägt fehl (z. B. Source-Shape passt nicht)
"""


class ValidationError(Exception):
    """Semantische Validierung von CLI-Argumenten ist fehlgeschlagen.

    Lokale Exception, wird in :func:`main` auf Exit-Code 1 abgebildet. Bewusst nicht aus
    :mod:`backend.cli.scale_texture` importiert — klare Modul-Grenzen pro CLI.
    """


@dataclass(frozen=True)
class ValidatedArgs:
    """Bereinigte CLI-Argumente, fertig zum Pipeline-Aufruf."""

    input_path: Path
    output_path: Path
    factor: float
    mode: Mode
    output_format: str


def build_parser() -> argparse.ArgumentParser:
    """Erzeuge den argparse-Parser mit Required/Common-Gruppen.

    Defaults werden ausschließlich aus :data:`backend.cli.defaults.DEFAULTS` gelesen, niemals
    inline. Der Epilog dokumentiert die Exit-Code-Tabelle; ``RawDescriptionHelpFormatter`` hält das
    Tabellen-Layout.
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli.upscale_texture",
        description="Skaliere ein Bild per Lanczos/Bicubic in höhere Auflösung.",
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--input",
        type=Path,
        required=True,
        metavar="PATH",
        help="Eingabe-Bild (PNG/JPG/TIFF/BMP/WEBP).",
    )
    required.add_argument(
        "--output",
        type=Path,
        required=True,
        metavar="PATH",
        help="Ziel-Datei. Suffix bestimmt das Format, falls --format fehlt.",
    )
    required.add_argument(
        "--factor",
        type=float,
        required=True,
        metavar="FLOAT",
        help="Skalierungsfaktor (uniform, > 0). --factor 4 heißt 4× hochskalieren.",
    )

    common = parser.add_argument_group("common")
    common.add_argument(
        "--mode",
        choices=sorted(_ALLOWED_MODES),
        default=DEFAULTS.upscale_mode,
        help=f"Resampling-Verfahren (Default: {DEFAULTS.upscale_mode}).",
    )
    common.add_argument(
        "--format",
        choices=sorted(_ALLOWED_FORMATS),
        default=None,
        help="Erzwingt Speicher-Format. Default: aus --output-Suffix abgeleitet.",
    )

    return parser


def _infer_format_from_path(path: Path) -> str:
    """Leite das Speicher-Format aus dem Suffix ab.

    Wirft :class:`ValidationError`, wenn das Suffix nicht in
    :data:`_SUFFIX_TO_FORMAT` liegt.
    """
    suffix = path.suffix.lower()
    if suffix not in _SUFFIX_TO_FORMAT:
        allowed = ", ".join(sorted(_SUFFIX_TO_FORMAT))
        raise ValidationError(
            f"Output-Suffix '{path.suffix}' wird nicht unterstützt "
            f"(erlaubt: {allowed}, oder --format explizit setzen)."
        )
    return _SUFFIX_TO_FORMAT[suffix]


def validate_args(ns: argparse.Namespace) -> ValidatedArgs:
    """Semantische Validierung des argparse-Namespace → :class:`ValidatedArgs`.

    Geprüft werden:

    * ``--factor`` ist endlich und > 0 (NaN/Inf/≤0 werden abgelehnt — argparse
      ``type=float`` lässt sie sonst durch, was später als Algorithmus-Fehler
      auf Exit 3 statt Validierungs-Fehler auf Exit 1 landen würde).
    * ``--input`` zeigt auf eine existierende Datei (kein Read).
    * Output-Verzeichnis existiert.
    * Output-Suffix liegt in der erlaubten Menge.
    * Falls ``--format`` gesetzt ist, muss es zum Suffix-inferierten Format
      passen.

    **Keine Datei-Reads** — File-IO liegt im Pipeline-Aufruf, damit
    :class:`backend.utils.image_io.InvalidImageError` getrennt von
    Validierungs-Fehlern auf Exit-Code 2 statt 1 abgebildet werden kann.
    """
    if not math.isfinite(ns.factor) or ns.factor <= 0:
        raise ValidationError(f"--factor muss > 0 und endlich sein, war {ns.factor}.")

    input_path: Path = ns.input
    if not input_path.is_file():
        raise ValidationError(f"--input zeigt nicht auf eine existierende Datei: {input_path}.")

    output_path: Path = ns.output
    parent = output_path.parent
    if not parent.is_dir():
        raise ValidationError(f"Output-Verzeichnis existiert nicht: {parent}.")

    output_format = _infer_format_from_path(output_path)
    if ns.format is not None and ns.format != output_format:
        raise ValidationError(
            f"--format '{ns.format}' passt nicht zum Output-Suffix '{output_path.suffix}' "
            f"(Suffix entscheidet → '{output_format}'). Lass --format weg oder passe das Suffix an."
        )

    return ValidatedArgs(
        input_path=input_path,
        output_path=output_path,
        factor=ns.factor,
        mode=cast(Mode, ns.mode),
        output_format=output_format,
    )


def _print_error(message: str) -> None:
    """Schreibe eine User-facing Fehlermeldung **ohne** Traceback nach stderr."""
    print(f"Fehler: {message}", file=sys.stderr)


def main(argv: list[str] | None = None) -> int:
    """End-to-End-Eintrittspunkt für ``python -m backend.cli.upscale_texture``.

    Verdrahtung ``image_io → upscaling → image_io`` mit einer einzigen stderr-Statuszeile.
    Exit-Codes:

    * **0**: Pipeline durchgelaufen, Output liegt am Pfad.
    * **1**: argparse- oder semantische Validierung schlägt fehl.
    * **2**: IO-Fehler (Input nicht lesbar, Output nicht schreibbar).
    * **3**: Algorithmus-Fehler aus :mod:`backend.core.upscaling`.
    """
    parser = build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exit_:
        return _EXIT_VALIDATION if exit_.code != 0 else _EXIT_OK

    try:
        validated = validate_args(ns)
    except ValidationError as e:
        _print_error(str(e))
        return _EXIT_VALIDATION

    try:
        source = load_image(validated.input_path)
    except InvalidImageError as e:
        _print_error(str(e))
        return _EXIT_IO

    src_h, src_w = source.shape[:2]
    target_h = round(src_h * validated.factor)
    target_w = round(src_w * validated.factor)
    print(
        f"Upscale {validated.mode} {src_w}×{src_h} → {target_w}×{target_h} …",
        file=sys.stderr,
    )

    try:
        out = upscale(source, factor=validated.factor, mode=validated.mode)
    except UpscaleError as e:
        _print_error(str(e))
        return _EXIT_ALGORITHM

    try:
        save_image(out, validated.output_path)
    except (OSError, ValueError) as e:
        _print_error(f"Speichern fehlgeschlagen ({validated.output_path}): {e}")
        return _EXIT_IO

    print(str(validated.output_path))
    return _EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
