"""Erzeugt aus einem Sample-Bild eine nahtlose Master-Kachel via LaMa-Inpainting. Ab V1.5 ist der
CLI-Vertrag hart umgestellt:

* ``--filler={lama|quilting|cv}`` ersetzt das alte ``--engine``-Flag.
  Default ``lama``. ``quilting`` und ``cv`` gibt es auf der Kommandozeile
  noch nicht (Exit-Code 4).
* ``--master-px`` und ``--seam-width`` sind die LaMa-Hyperparameter.
* ``--target-cm`` (Großformat) gibt es auf der Kommandozeile noch nicht.
  Wer es setzt, bekommt Exit-Code 4, bevor Rechenzeit anfällt. In der
  Desktop-App übernimmt das „Generieren".
* Entfernt: ``--denoise-strength``, ``--steps`` (Img2Img-spezifisch, sinnlos für Inpainting),
  ``--tolerance``, ``--num-candidates``.
* ``--patch-cm`` lebt wieder am Steckplatz (Hebel 1.5 gegen Repetitions-Muster). Wirkt aktuell nur
  im Quilting-Pfad; im LaMa-Pfad wird der Wert mitgeschleppt und ignoriert.

Schicht: ``backend.cli`` — importiert ausschließlich stdlib,
:mod:`backend.cli.defaults`, :mod:`backend.core.seamless_offset`,
:mod:`backend.utils.image_io`, :mod:`backend.utils.model_store` und
``tqdm``. **Kein** FastAPI, kein HTTP, kein Logger-Setup über stdlib
hinaus. Datei-Reads gehören in die Pipeline-Stufe, nicht in
:func:`validate_args` (Exit-Code-Trennung 1 vs. 2).

Exit-Code-Mapping:

* **0** Pipeline OK
* **1** Validierung (argparse + semantische Brüche)
* **2** IO (Input-Read, Output-Write, LaMa-Modell nicht ladbar →
  :class:`~backend.utils.model_store.ModelNotAvailableError`)
* **3** Algorithmus (``OffsetError``, ``LamaFillerError``)
* **4** Angefordert, aber noch nicht verfügbar
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from backend.cli.defaults import DEFAULTS
from backend.core.lama_filler import LamaFillerError
from backend.core.seamless_offset import (
    DEFAULT_MASTER_PX,
    DEFAULT_SEAM_WIDTH_PCT,
    MAX_SEAM_WIDTH_PCT,
    MAX_SIDE_PX,
    MIN_SEAM_WIDTH_PCT,
    MIN_SIDE_PX,
    OffsetError,
    generate_seamless_tile,
)
from backend.utils.image_io import InvalidImageError, load_image, save_image
from backend.utils.model_store import ModelNotAvailableError, load_lama_pipeline

logger = logging.getLogger(__name__)

# Exit-Codes. Numerisch fixiert, damit Skripte sich darauf verlassen können — gehören sowohl ins
# ``--help``-Epilog als auch als Konstanten hierher (DRY).
_EXIT_OK = 0
_EXIT_VALIDATION = 1
_EXIT_IO = 2
_EXIT_ALGORITHM = 3
_EXIT_UNAVAILABLE = 4

# Filler-Choices. Default ``lama`` per Entscheidung. ``quilting`` / ``cv`` sind Platzhalter.
_FILLER_LAMA = "lama"
_FILLER_QUILTING = "quilting"
_FILLER_CV = "cv"
_ALLOWED_FILLERS: frozenset[str] = frozenset({_FILLER_LAMA, _FILLER_QUILTING, _FILLER_CV})

# Naht-Breite als CLI-Prozent (Range [4, 15]). Wird intern als Float (0..1) an
# ``generate_seamless_tile`` durchgereicht.
_MIN_SEAM_WIDTH_PCT_CLI = int(round(MIN_SEAM_WIDTH_PCT * 100))
_MAX_SEAM_WIDTH_PCT_CLI = int(round(MAX_SEAM_WIDTH_PCT * 100))
_DEFAULT_SEAM_WIDTH_PCT_CLI = int(round(DEFAULT_SEAM_WIDTH_PCT * 100))

# Patch-Kantenlänge in cm. Symmetrische Insel-Duplikation zu :mod:`backend.cli.batch_scale` — beide
# CLIs validieren gegen denselben Range. Untergrenze 3 cm hält Quilting-Performance stabil,
# Obergrenze 12 cm bleibt unter dem typischen 60×60-cm-Sample.
_MIN_PATCH_CM = 3.0
_MAX_PATCH_CM = 12.0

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

# Erlaubte Output-Formate für die ``--format``-Choice. Wird aus dem Suffix-
# Mapping abgeleitet, damit beide Seiten der Format-Tabelle synchron bleiben.
_ALLOWED_FORMATS: frozenset[str] = frozenset(_SUFFIX_TO_FORMAT.values())

_EPILOG = """\
exit codes:
  0  OK -- Output liegt am angegebenen Pfad
  1  Validierung -- fehlende/ungueltige Flags, semantische Verstöße
  2  IO -- Input-Datei nicht lesbar, Output-Pfad nicht schreibbar,
       LaMa-Modell nicht im Cache und nicht herunterladbar
  3  Algorithmus -- generate_seamless_tile schlägt fehl (z. B.
       Sample-Aspekt > 6:1)
  4  Angefordertes (--target-cm, --filler=quilting|cv) ist noch nicht
       verfügbar. Es wurde nichts berechnet und nichts geschrieben.

filler:
  lama      Offset + LaMa-Inpainting (Default ab V1.5). --master-px und
            --seam-width steuern die Geometrie.
  quilting  Auf der Kommandozeile noch nicht verfügbar (Exit-Code 4).
  cv        Noch nicht verfügbar (Exit-Code 4).

hinweise:
  --patch-cm wirkt aktuell nur im Quilting-Pfad, wird im LaMa-
  Pfad mitgeschleppt aber ignoriert.
  --seam-mask aktiviert den Pfad: externe Maske ersetzt das interne
  Naht-Kreuz, kein Offset-Roundtrip.
"""


class ValidationError(Exception):
    """Semantische Validierung von CLI-Argumenten ist fehlgeschlagen.

    Lokale Exception, **nicht** mit ``pydantic.ValidationError`` zu
    verwechseln. Wird in :func:`main` auf Exit-Code 1 abgebildet.
    """


@dataclass(frozen=True)
class ValidatedArgs:
    """Bereinigte CLI-Argumente, fertig zum Pipeline-Aufruf.

    ``source_cm`` ist ``(width_cm, height_cm)`` — Reihenfolge wie auf der
    CLI eingegeben (``--source-cm W H``). ``target_cm`` und ``dpi`` sind
    optional und triggern den Großformat-Sidecar; weggelassen heißt nur
    Master-Kachel.

    ``seam_width_pct`` ist der LaMa-Naht-Anteil als Float (0..1, intern),
    geparst aus ``--seam-width=8`` (Prozent, [4, 15]).
    """

    filler: str
    input_path: Path
    source_cm: tuple[float, float]
    target_cm: tuple[float, float] | None
    output_path: Path
    dpi: int
    seed: int
    output_format: str
    # LaMa-Hyperparameter:
    master_px: int
    seam_width_pct: float
    # Quilting-Hyperparameter (Hebel 1.5); im LaMa-Pfad ignoriert.
    patch_cm: float
    # Externe Naht-Maske (512² uint8), oder ``None`` für Default. Wird in :func:`validate_args` aus
    # dem PNG-Pfad geladen, damit IO-Fehler vor der Pipeline-Initialisierung gefangen werden.
    seam_mask: np.ndarray | None


def build_parser() -> argparse.ArgumentParser:
    """Erzeuge den argparse-Parser mit Required/Common/LaMa-Gruppen.

    Defaults werden ausschließlich aus :data:`backend.cli.defaults.DEFAULTS`
    und den Konstanten aus :mod:`backend.core.seamless_offset` gelesen,
    niemals inline. Der Epilog dokumentiert die Exit-Code-Tabelle und das
    Filler-Modell; ``RawDescriptionHelpFormatter`` hält den Tabellen-
    Layout.

    ``--target-cm`` und ``--dpi`` sind argparse-seitig **nicht** required —
    der Sidecar-Pfad ist optional. Pflicht-Brüche (z. B. ``--target-cm``
    ohne ``--dpi``) gibt es nicht, weil ``--dpi`` einen Default hat.
    """
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli.scale_texture",
        description=("Erzeuge eine nahtlose Master-Kachel via LaMa-Inpainting."),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--input",
        type=Path,
        required=True,
        metavar="PATH",
        help="Sample-Bild (PNG/JPG/TIFF/BMP/WEBP).",
    )
    required.add_argument(
        "--source-cm",
        type=float,
        nargs=2,
        required=True,
        metavar=("W", "H"),
        help="Physikalische Maße des Samples in cm.",
    )
    required.add_argument(
        "--output",
        type=Path,
        required=True,
        metavar="PATH",
        help="Ziel-Datei. Suffix bestimmt das Format, falls --format fehlt.",
    )

    common = parser.add_argument_group("common")
    common.add_argument(
        "--filler",
        choices=sorted(_ALLOWED_FILLERS),
        default=_FILLER_LAMA,
        help=f"Filler-Wahl (Default: {_FILLER_LAMA}). Siehe Epilog.",
    )
    common.add_argument(
        "--target-cm",
        type=float,
        nargs=2,
        default=None,
        metavar=("W", "H"),
        help=(
            "Grossformat in cm. Auf der Kommandozeile noch nicht verfügbar "
            "(Exit-Code 4); in der Desktop-App über 'Generieren'."
        ),
    )
    common.add_argument(
        "--dpi",
        type=int,
        default=DEFAULTS.dpi,
        metavar="INT",
        help=(
            f"Ziel-Auflösung in dpi (Default: {DEFAULTS.dpi}). Nur relevant "
            f"wenn --target-cm gesetzt ist (Sidecar-Auflösung)."
        ),
    )
    common.add_argument(
        "--seed",
        type=int,
        default=DEFAULTS.seed,
        metavar="INT",
        help=f"Basis-Seed für Determinismus (Default: {DEFAULTS.seed}).",
    )
    common.add_argument(
        "--format",
        choices=sorted(_ALLOWED_FORMATS),
        default=None,
        help="Erzwingt Speicher-Format. Default: aus --output-Suffix abgeleitet.",
    )
    common.add_argument(
        "--patch-cm",
        type=float,
        default=DEFAULTS.patch_cm,
        metavar="FLOAT",
        help=(
            # ASCII-only: kein Umlaut im argparse-Help-Text.
            f"Patch-Kantenlänge in cm (Range {_MIN_PATCH_CM}..{_MAX_PATCH_CM}, "
            f"Default {DEFAULTS.patch_cm}). Kleiner = feinkörnigere Textur, "
            f"größer = boldere Patch-Struktur. Muss kleiner als die "
            f"kürzeste Sample-Kante sein. Wirkt nur im Quilting-Pfad."
        ),
    )

    lama = parser.add_argument_group("lama filler")
    lama.add_argument(
        "--master-px",
        type=int,
        default=DEFAULT_MASTER_PX,
        metavar="INT",
        help=(
            f"Längsseite der Master-Kachel in px (Default: {DEFAULT_MASTER_PX}). "
            f"Wertebereich [{MIN_SIDE_PX}, {MAX_SIDE_PX}], Vielfache von 64."
        ),
    )
    lama.add_argument(
        "--seam-width",
        type=int,
        default=_DEFAULT_SEAM_WIDTH_PCT_CLI,
        metavar="PCT",
        help=(
            f"Naht-Breite in Prozent (Default: {_DEFAULT_SEAM_WIDTH_PCT_CLI}). "
            # argparse formattiert help via %-Substitution — literales %
            # muss als %% escaped werden, sonst ValueError bei --help.
            f"Wertebereich [{_MIN_SEAM_WIDTH_PCT_CLI}, {_MAX_SEAM_WIDTH_PCT_CLI}] %%."
        ),
    )
    lama.add_argument(
        "--seam-mask",
        type=Path,
        default=None,
        metavar="PATH",
        help=(
            # ASCII-only: kein Umlaut im argparse-Help-Text.
            "PNG-Pfad zu einer Graustufen-Maske (512x512). "
            "Konvention: weiß = inpainten, schwarz = behalten. "
            "Default: internes Naht-Kreuz. Power-User-Flag."
        ),
    )

    return parser


def _infer_format_from_path(path: Path) -> str:
    """Leite das Speicher-Format aus dem Suffix ab.

    Wirft :class:`ValidationError`, wenn das Suffix nicht in
    :data:`_SUFFIX_TO_FORMAT` liegt — Aufrufer können in dem Fall
    ``--format`` explizit setzen, um den Suffix-Check zu umgehen.
    """
    suffix = path.suffix.lower()
    if suffix not in _SUFFIX_TO_FORMAT:
        allowed = ", ".join(sorted(_SUFFIX_TO_FORMAT))
        raise ValidationError(
            f"Output-Suffix '{path.suffix}' wird nicht unterstützt "
            f"(erlaubt: {allowed}, oder --format explizit setzen)."
        )
    return _SUFFIX_TO_FORMAT[suffix]


def _load_seam_mask(path: Path) -> np.ndarray:
    """Lädt eine PNG-Datei als uint8-Graustufen-Maske.

    Schichten-Konform: PNG-Lesen lebt in der CLI (Frontend-Schicht),
    nicht im Core. Core bekommt die Maske als ``np.ndarray`` übergeben.
    Shape-/Wert-Validierung erfolgt in
    :func:`backend.core.seamless_offset._validate_seam_mask` —
    dieser Loader prüft nur, ob die Datei lesbar ist.

    :raises ValidationError: bei IO-Fehler oder ungültigem PNG. PIL-
        Import erfolgt innerhalb der Funktion, damit der CLI-Start-Pfad
        nicht verlangsamt wird, wenn ``--seam-mask`` ungenutzt ist.
    """
    if not path.is_file():
        raise ValidationError(f"--seam-mask zeigt nicht auf eine existierende Datei: {path}.")
    try:
        from PIL import Image

        with Image.open(path) as img:
            gray = img.convert("L")
            return np.array(gray, dtype=np.uint8)
    except (OSError, ValueError) as exc:
        raise ValidationError(
            f"--seam-mask konnte nicht als PNG geladen werden: {path} - {exc}"
        ) from exc


def validate_args(ns: argparse.Namespace) -> ValidatedArgs:
    """Semantische Validierung des argparse-Namespace → :class:`ValidatedArgs`.

    Geprüft werden:

    * Positiv-Constraints für ``--source-cm``, ``--dpi``.
    * ``--target-cm`` (wenn gesetzt) hat positive Komponenten.
    * ``--master-px`` in ``[MIN_SIDE_PX, MAX_SIDE_PX]``.
    * ``--seam-width`` in ``[MIN_SEAM_WIDTH_PCT_CLI, MAX_SEAM_WIDTH_PCT_CLI]``.
    * ``--patch-cm`` in ``[_MIN_PATCH_CM, _MAX_PATCH_CM]`` und strikt kleiner als
      ``min(source_cm_w, source_cm_h)``.
    * ``--input`` zeigt auf eine existierende Datei (kein Read, nur
      Path-Check).
    * Output-Verzeichnis existiert.
    * Output-Suffix liegt in der erlaubten Menge.
    * Falls ``--format`` gesetzt ist, muss es zum Suffix-inferierten
      Format passen.

    **Keine Datei-Reads** — File-IO liegt im Pipeline-Aufruf, damit
    :class:`~backend.utils.image_io.InvalidImageError` und
    :class:`~backend.utils.model_store.ModelNotAvailableError` getrennt
    von Validierungs-Fehlern auf Exit-Code 2 statt 1 abgebildet werden.
    """
    src_w, src_h = ns.source_cm
    if src_w <= 0 or src_h <= 0:
        raise ValidationError(f"--source-cm muss > 0 sein, war ({src_w}, {src_h}).")

    target_cm: tuple[float, float] | None
    if ns.target_cm is None:
        target_cm = None
    else:
        tgt_w, tgt_h = ns.target_cm
        if tgt_w <= 0 or tgt_h <= 0:
            raise ValidationError(f"--target-cm muss > 0 sein, war ({tgt_w}, {tgt_h}).")
        target_cm = (tgt_w, tgt_h)

    if ns.dpi <= 0:
        raise ValidationError(f"--dpi muss > 0 sein, war {ns.dpi}.")

    if not (MIN_SIDE_PX <= ns.master_px <= MAX_SIDE_PX):
        raise ValidationError(
            f"--master-px muss in [{MIN_SIDE_PX}, {MAX_SIDE_PX}] liegen, war {ns.master_px}."
        )
    if not (_MIN_SEAM_WIDTH_PCT_CLI <= ns.seam_width <= _MAX_SEAM_WIDTH_PCT_CLI):
        raise ValidationError(
            f"--seam-width muss in [{_MIN_SEAM_WIDTH_PCT_CLI}, "
            f"{_MAX_SEAM_WIDTH_PCT_CLI}] %% liegen, war {ns.seam_width}."
        )

    # Range-Check Patch-cm.
    if not (_MIN_PATCH_CM <= ns.patch_cm <= _MAX_PATCH_CM):
        raise ValidationError(
            f"--patch-cm muss in [{_MIN_PATCH_CM}, {_MAX_PATCH_CM}] liegen, war {ns.patch_cm}."
        )
    # Konsistenz-Check: Patch < kürzeste Sample-Kante.
    min_source_cm = min(src_w, src_h)
    if ns.patch_cm >= min_source_cm:
        raise ValidationError(
            f"--patch-cm {ns.patch_cm} ist nicht kleiner als die kürzeste "
            f"Sample-Kante {min_source_cm} cm — bitte --patch-cm < {min_source_cm} "
            f"wählen oder Sample mit längerer Kurzkante nutzen."
        )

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

    # PNG-Loader im Validate-Layer, damit IO-Fehler vor der Pipeline-Initialisierung gefangen
    # werden. Shape-/Wert-Validierung bleibt im Core (siehe seam_mask-Pfad in
    # generate_seamless_tile).
    seam_mask: np.ndarray | None = None
    if ns.seam_mask is not None:
        seam_mask = _load_seam_mask(ns.seam_mask)

    return ValidatedArgs(
        filler=ns.filler,
        input_path=input_path,
        source_cm=(src_w, src_h),
        target_cm=target_cm,
        output_path=output_path,
        dpi=ns.dpi,
        seed=ns.seed,
        output_format=output_format,
        master_px=ns.master_px,
        seam_width_pct=ns.seam_width / 100.0,
        patch_cm=ns.patch_cm,
        seam_mask=seam_mask,
    )


def _print_error(message: str) -> None:
    """User-facing Fehlermeldung **ohne** Traceback nach stderr."""
    print(f"Fehler: {message}", file=sys.stderr)


def _lama_progress_cb(fraction: float, message: str) -> None:
    """Klartext-Progress-Callback für :func:`load_lama_pipeline`.

    Schreibt ``"AI-Lade [XX.X %] <message>"``-Zeilen nach stderr — bewusst
    ohne tqdm, weil ``load_lama_pipeline`` schon zwei Phasen (Download +
    Onnx-Konvertierung) mit eigenem Sub-Progress meldet und die
    tqdm-Sub-Bars von ``huggingface_hub`` ohnehin direkt durchschlagen.
    Ein zusätzliches tqdm-Wrap würde übereinander rendern.
    """
    percent = max(0.0, min(1.0, fraction)) * 100.0
    print(f"AI-Lade [{percent:5.1f} %] {message}", file=sys.stderr, flush=True)


def _run_lama(validated: ValidatedArgs) -> int:
    """Führt den LaMa-Pfad (Primär-Filler) aus und liefert den Exit-Code.

    Ablauf:

    1. Sample laden — Lese-Fehler → Exit 2.
    2. Pipeline laden (Cache-Hit < 5 s, Erstlauf 3–5 min) —
       :class:`ModelNotAvailableError` → Exit 2.
    3. Master-Kachel erzeugen — :class:`OffsetError` /
       :class:`LamaFillerError` → Exit 3.
    4. Master speichern — IO-Fehler → Exit 2.
    """
    # --patch-cm ist Quilting-spezifisch und im LaMa-Pfad ohne Wirkung. Bewusst stumm
    # (logger.debug, kein Warning) — man darf das Flag im Shell-History stehen lassen, ohne dass
    # jeder LaMa-Lauf eine Warnung produziert.
    if validated.patch_cm != DEFAULTS.patch_cm:
        logger.debug(
            "--patch-cm=%s gesetzt, im LaMa-Pfad ohne Wirkung.",
            validated.patch_cm,
        )

    try:
        source = load_image(validated.input_path)
    except InvalidImageError as e:
        _print_error(str(e))
        return _EXIT_IO

    try:
        pipeline = load_lama_pipeline(progress_cb=_lama_progress_cb)
    except ModelNotAvailableError as e:
        _print_error(str(e))
        return _EXIT_IO

    try:
        master = generate_seamless_tile(
            source,
            validated.source_cm,
            pipeline=pipeline,
            seed=validated.seed,
            seam_width_pct=validated.seam_width_pct,
            master_px=validated.master_px,
            seam_mask=validated.seam_mask,
        )
    except (OffsetError, LamaFillerError) as e:
        _print_error(str(e))
        return _EXIT_ALGORITHM

    try:
        save_image(master, validated.output_path)
    except (OSError, ValueError) as e:
        _print_error(f"Speichern fehlgeschlagen ({validated.output_path}): {e}")
        return _EXIT_IO

    print(str(validated.output_path))

    return _EXIT_OK


def _unavailable_request(validated: ValidatedArgs) -> str | None:
    """Beschreibt, was angefordert, aber noch nicht umgesetzt ist."""
    if validated.filler != _FILLER_LAMA:
        return f"--filler={validated.filler} ist noch nicht verfügbar. Möglich ist: lama."
    if validated.target_cm is not None:
        return (
            "--target-cm ist auf der Kommandozeile noch nicht verfügbar. Ohne --target-cm "
            "entsteht die nahtlose Master-Kachel; Großformate erzeugt die Desktop-App."
        )
    return None


def main(argv: list[str] | None = None) -> int:
    """End-to-End-Eintrittspunkt für ``python -m backend.cli.scale_texture``.

    Filler-Dispatch:

    * ``--filler=lama`` (Default) → :func:`_run_lama`
    * alles andere → Exit-Code 4, siehe :func:`_unavailable_request`

    Exit-Codes + Erweiterung (siehe Epilog).
    """
    parser = build_parser()
    try:
        ns = parser.parse_args(argv)
    except SystemExit as exit_:
        # argparse hebt bei fehlenden Required-Flags ``SystemExit(2)``. Unser
        # Schema reserviert Exit-Code 2 für IO; daher mappen wir argparse-Exits
        # auf Validation (1).
        return _EXIT_VALIDATION if exit_.code != 0 else _EXIT_OK

    try:
        validated = validate_args(ns)
    except ValidationError as e:
        _print_error(str(e))
        return _EXIT_VALIDATION

    unavailable = _unavailable_request(validated)
    if unavailable is not None:
        _print_error(unavailable)
        return _EXIT_UNAVAILABLE
    return _run_lama(validated)


if __name__ == "__main__":
    sys.exit(main())
