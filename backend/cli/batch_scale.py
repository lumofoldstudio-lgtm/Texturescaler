"""Erzeugt für jeden Sample-File im Quellordner eine nahtlose Master-Kachel via LaMa-Inpainting.
Pipeline-Hoisting: das LaMa-Modell wird **einmal vor der File-Schleife** geladen und für alle
Dateien wiederverwendet — Folgeläufe profitieren so vom Cache, der Erstlauf zahlt die 3–5 min nur
einmal.

Schicht: :mod:`backend.cli` — importiert ausschließlich stdlib,
:mod:`backend.cli.defaults`, :mod:`backend.core.index_store` (Walk),
:mod:`backend.core.lama_filler`, :mod:`backend.core.seamless_offset`
(Orchestrator + Konstanten), :mod:`backend.utils.image_io`,
:mod:`backend.utils.model_store` und ``tqdm``.

Strategische Bezüge:

* **CLI hart umgestellt.** ``--filler={lama|quilting|cv}`` ersetzt das alte Schema. Default
  ``lama``; ``quilting`` und ``cv`` gibt es auf der Kommandozeile noch nicht (Exit-Code 4).
* **Resampling und Naht-Breite** über ``--master-px`` und ``--seam-width`` (Prozent, [4, 15]).
* **Pipeline-Hoisting.** Pipeline-Handle wird einmal in :func:`main` geladen und durch die
  File-Schleife durchgereicht.
* **Resume/Logfile-Feature pausiert.** Das Resume- und Logfile-Modell setzte auf das Quilting-Pfad
  (cm-zu-px-Maßstab, Pattern-Parser).

Exit-Codes:

* **0** Pipeline OK (auch wenn einzelne Files fehlschlagen)
* **1** Validierung (argparse + semantische Brüche)
* **2** IO (LaMa-Modell nicht ladbar)
* **4** Angefordert, aber noch nicht verfügbar (``--filler=quilting|cv``)
"""

from __future__ import annotations

import argparse
import logging
import sys
from dataclasses import dataclass
from pathlib import Path

import numpy as np
from tqdm import tqdm

from backend.cli.defaults import DEFAULTS
from backend.core.index_store import iter_image_files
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

# Exit-Codes.
_EXIT_OK = 0
_EXIT_VALIDATION = 1
_EXIT_IO = 2
_EXIT_UNAVAILABLE = 4

# Filler-Choices. Gleiche Semantik wie in scale_texture.py.
_FILLER_LAMA = "lama"
_FILLER_QUILTING = "quilting"
_FILLER_CV = "cv"
_ALLOWED_FILLERS: frozenset[str] = frozenset({_FILLER_LAMA, _FILLER_QUILTING, _FILLER_CV})

# Naht-Breite als CLI-Prozent (Range [4, 15]).
_MIN_SEAM_WIDTH_PCT_CLI = int(round(MIN_SEAM_WIDTH_PCT * 100))
_MAX_SEAM_WIDTH_PCT_CLI = int(round(MAX_SEAM_WIDTH_PCT * 100))
_DEFAULT_SEAM_WIDTH_PCT_CLI = int(round(DEFAULT_SEAM_WIDTH_PCT * 100))

# Patch-Kantenlänge in cm. Untergrenze 3 cm vermeidet zu feine Patches
# (Quilting-`matchTemplate`-Performance bricht ein); Obergrenze 12 cm bleibt unter dem typischen
# 60×60-cm-Sample. Bewusste Insel-Duplikation zu scale_texture.py, symmetrisch zu
# :data:`_ALLOWED_FORMATS`.
_MIN_PATCH_CM = 3.0
_MAX_PATCH_CM = 12.0

# Erlaubte Output-Formate.
_ALLOWED_FORMATS: frozenset[str] = frozenset({"png", "jpg", "tiff", "bmp", "webp"})
_FORMAT_TO_SUFFIX: dict[str, str] = {
    "png": ".png",
    "jpg": ".jpg",
    "tiff": ".tiff",
    "bmp": ".bmp",
    "webp": ".webp",
}

_EPILOG = """\
exit codes:
  0  OK -- alle Dateien verarbeitet (auch mit Einzel-Failures)
  1  Validierung -- fehlende/ungueltige Flags, Source==Output, etc.
  2  IO -- LaMa-Modell nicht ladbar
  4  Angeforderter Filler ist noch nicht verfügbar

filler:
  lama      Offset + LaMa-Inpainting (Default ab V1.5). Pipeline-Handle
            wird einmal vor der File-Schleife geladen.
  quilting  Auf der Kommandozeile noch nicht verfügbar (Exit-Code 4).
  cv        Noch nicht verfügbar (Exit-Code 4).

ausgabe:
  <unterordner>/<name>_<endung>_master.<format>, z. B. a.jpg -> a_jpg_master.png.
  Liegt der Ausgabeordner im Quellordner, wird er nicht mit verarbeitet.

hinweise:
  --patch-cm wirkt aktuell nur im Quilting-Pfad, wird im LaMa-
  Pfad mitgeschleppt aber ignoriert.
  --seam-mask aktiviert den Pfad: externe Maske ersetzt das interne
  Naht-Kreuz für ALLE Dateien im Batch, kein Offset-Roundtrip
 .
"""


class ValidationError(Exception):
    """Semantische Validierung von CLI-Argumenten ist fehlgeschlagen.

    Lokale Exception, wird in :func:`main` auf Exit 1 abgebildet.
    """


@dataclass(frozen=True)
class ValidatedArgs:
    """Bereinigte CLI-Argumente, fertig für die LaMa-Schleife.

    ``source_cm`` ist ``(W, H)``. ``master_px`` und ``seam_width_pct`` sind die
    LaMa-Hyperparameter.
    """

    filler: str
    source_folder: Path
    output_folder: Path
    source_cm: tuple[float, float]
    seed: int
    output_format: str
    overwrite: bool
    quiet: bool
    master_px: int
    seam_width_pct: float
    patch_cm: float
    # Globale externe Naht-Maske (512² uint8) für alle Files im Batch, oder ``None`` für
    # Default-Pfad (internes Kreuz).
    seam_mask: np.ndarray | None


def build_parser() -> argparse.ArgumentParser:
    """Erzeugt den argparse-Parser mit Required/Common/LaMa-Gruppen."""
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli.batch_scale",
        description=(
            "Verarbeite einen Quellordner mit Sample-Texturen sequenziell zu "
            "nahtlosen Master-Kacheln via LaMa-Inpainting."
        ),
        epilog=_EPILOG,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )

    required = parser.add_argument_group("required arguments")
    required.add_argument(
        "--source-folder",
        type=Path,
        required=True,
        metavar="PATH",
        help="Wurzel der zu verarbeitenden Bilder.",
    )
    required.add_argument(
        "--output-folder",
        type=Path,
        required=True,
        metavar="PATH",
        help="Wohin die Master-Kacheln landen.",
    )
    required.add_argument(
        "--source-cm",
        type=float,
        nargs=2,
        required=True,
        metavar=("W", "H"),
        help="Quell-Maße in cm (global für alle Files).",
    )

    common = parser.add_argument_group("common")
    common.add_argument(
        "--filler",
        choices=sorted(_ALLOWED_FILLERS),
        default=_FILLER_LAMA,
        help=f"Filler-Wahl (Default: {_FILLER_LAMA}). Siehe Epilog.",
    )
    common.add_argument(
        "--seed",
        type=int,
        default=DEFAULTS.seed,
        metavar="INT",
        help=f"Globaler Seed (Default: {DEFAULTS.seed}).",
    )
    common.add_argument(
        "--format",
        choices=sorted(_ALLOWED_FORMATS),
        default=DEFAULTS.output_format,
        help=f"Output-Format (Default: {DEFAULTS.output_format}).",
    )
    common.add_argument(
        "--overwrite",
        action="store_true",
        help="Existierende Output-Dateien werden überschrieben.",
    )
    common.add_argument(
        "--quiet",
        action="store_true",
        help="Unterdrückt tqdm-Bar (auch bei TTY). Logger-Warnings bleiben.",
    )
    common.add_argument(
        "--patch-cm",
        type=float,
        default=DEFAULTS.patch_cm,
        metavar="FLOAT",
        help=(
            # ASCII-only: argparse formattiert help via %-Substitution -> literales %% bleibt
            # unkritisch ohne Prozent.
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
            f"Wertebereich [{MIN_SIDE_PX}, {MAX_SIDE_PX}]."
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
            "Wird einmal geladen und global für ALLE Dateien im Batch "
            "verwendet. Default: internes Naht-Kreuz."
        ),
    )

    return parser


def _load_seam_mask(path: Path) -> np.ndarray:
    """Lädt eine PNG-Datei als uint8-Graustufen-Maske.

    Schichten-Konform: PNG-Lesen lebt in der CLI, nicht im Core. Shape-
    /Wert-Validierung erfolgt in
    :func:`backend.core.seamless_offset._validate_seam_mask` — dieser
    Loader prüft nur, ob die Datei lesbar ist. Wird genau einmal pro
    Batch-Lauf aufgerufen; die Maske bleibt für alle Dateien dieselbe.

    :raises ValidationError: bei IO-Fehler oder ungültigem PNG.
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

    Geprüft wird:

    * Beide Folder existieren und sind Directories.
    * ``source_folder.resolve() != output_folder.resolve()`` (Edge-Case; sonst würden Outputs beim
      nächsten Lauf wieder als Input erscheinen).
    * ``--source-cm`` hat positive Komponenten.
    * ``--master-px`` in ``[MIN_SIDE_PX, MAX_SIDE_PX]``.
    * ``--seam-width`` in ``[MIN_SEAM_WIDTH_PCT_CLI, MAX_SEAM_WIDTH_PCT_CLI]``.
    * ``--format`` liegt in :data:`_ALLOWED_FORMATS`.
    * ``--patch-cm`` in ``[_MIN_PATCH_CM, _MAX_PATCH_CM]`` und strikt kleiner als
      ``min(source_cm_w, source_cm_h)`` (Konsistenz-Crash vor ``cv2.matchTemplate`` ist
      freundlicher als C++-Stacktrace „Template größer als Bild").
    """
    source_folder: Path = ns.source_folder
    output_folder: Path = ns.output_folder

    if not source_folder.exists():
        raise ValidationError(f"--source-folder existiert nicht: {source_folder}.")
    if not source_folder.is_dir():
        raise ValidationError(f"--source-folder ist kein Verzeichnis: {source_folder}.")
    if not output_folder.exists():
        raise ValidationError(f"--output-folder existiert nicht: {output_folder}.")
    if not output_folder.is_dir():
        raise ValidationError(f"--output-folder ist kein Verzeichnis: {output_folder}.")

    if source_folder.resolve() == output_folder.resolve():
        raise ValidationError(
            f"--source-folder und --output-folder dürfen nicht identisch sein "
            f"(beide zeigen auf {source_folder.resolve()})."
        )

    src_w, src_h = ns.source_cm
    if src_w <= 0 or src_h <= 0:
        raise ValidationError(f"--source-cm muss > 0 sein, war ({src_w}, {src_h}).")

    if not (MIN_SIDE_PX <= ns.master_px <= MAX_SIDE_PX):
        raise ValidationError(
            f"--master-px muss in [{MIN_SIDE_PX}, {MAX_SIDE_PX}] liegen, war {ns.master_px}."
        )
    if not (_MIN_SEAM_WIDTH_PCT_CLI <= ns.seam_width <= _MAX_SEAM_WIDTH_PCT_CLI):
        raise ValidationError(
            f"--seam-width muss in [{_MIN_SEAM_WIDTH_PCT_CLI}, "
            f"{_MAX_SEAM_WIDTH_PCT_CLI}] %% liegen, war {ns.seam_width}."
        )
    if ns.format not in _ALLOWED_FORMATS:
        raise ValidationError(
            f"--format '{ns.format}' nicht erlaubt; erlaubt: {sorted(_ALLOWED_FORMATS)}."
        )

    # Range-Check Patch-cm.
    if not (_MIN_PATCH_CM <= ns.patch_cm <= _MAX_PATCH_CM):
        raise ValidationError(
            f"--patch-cm muss in [{_MIN_PATCH_CM}, {_MAX_PATCH_CM}] liegen, war {ns.patch_cm}."
        )
    # Konsistenz-Check: Patch muss kleiner als die kürzeste Sample-Kante sein, sonst läuft
    # cv2.matchTemplate im Quilting-Pfad ins Leere (Template größer als Bild). Strikt kleiner,
    # keine 80%-Margin (Alternative verworfen).
    min_source_cm = min(src_w, src_h)
    if ns.patch_cm >= min_source_cm:
        raise ValidationError(
            f"--patch-cm {ns.patch_cm} ist nicht kleiner als die kürzeste "
            f"Sample-Kante {min_source_cm} cm — bitte --patch-cm < {min_source_cm} "
            f"wählen oder Sample mit längerer Kurzkante nutzen."
        )

    # PNG-Loader im Validate-Layer, damit IO-Fehler vor der Pipeline-Initialisierung gefangen
    # werden. Shape-/Wert-Validierung bleibt im Core. Maske wird einmal geladen und global
    # verwendet.
    seam_mask: np.ndarray | None = None
    if ns.seam_mask is not None:
        seam_mask = _load_seam_mask(ns.seam_mask)

    return ValidatedArgs(
        filler=ns.filler,
        source_folder=source_folder,
        output_folder=output_folder,
        source_cm=(src_w, src_h),
        seed=ns.seed,
        output_format=ns.format,
        overwrite=ns.overwrite,
        quiet=ns.quiet,
        master_px=ns.master_px,
        seam_width_pct=ns.seam_width / 100.0,
        patch_cm=ns.patch_cm,
        seam_mask=seam_mask,
    )


def _print_error(message: str) -> None:
    """User-facing Fehlermeldung **ohne** Traceback nach stderr."""
    print(f"Fehler: {message}", file=sys.stderr)


def _lama_progress_cb(fraction: float, message: str) -> None:
    """Klartext-Progress-Callback für :func:`load_lama_pipeline`."""
    percent = max(0.0, min(1.0, fraction)) * 100.0
    print(f"AI-Lade [{percent:5.1f} %] {message}", file=sys.stderr, flush=True)


def _build_output_path(
    input_path: Path, source_folder: Path, output_folder: Path, output_format: str
) -> Path:
    """Output-Pfad: ``<output_folder>/<relative_stem>_<endung>_master.<format>``.

    Die Quell-Endung gehört immer in den Namen: ``a.jpg`` und ``a.png`` im
    selben Ordner würden sich sonst gegenseitig überschreiben. Unterordner-
    Struktur bleibt erhalten.
    """
    relative = input_path.relative_to(source_folder)
    suffix = _FORMAT_TO_SUFFIX[output_format]
    name = f"{relative.stem}_{relative.suffix[1:].lower()}_master{suffix}"
    return output_folder / relative.parent / name


def _plan_batch(validated: ValidatedArgs) -> list[tuple[Path, Path]]:
    """Liefert alle Paare aus Quelle und Ziel, bevor etwas geschrieben wird.

    Raises:
        ValidationError: Zwei Quellen hätten dasselbe Ziel.
    """
    output_root = validated.output_folder.resolve()
    plan: list[tuple[Path, Path]] = []
    sources_by_target: dict[str, Path] = {}
    for input_path in iter_image_files(validated.source_folder):
        if input_path.resolve().is_relative_to(output_root):
            continue
        output_path = _build_output_path(
            input_path, validated.source_folder, validated.output_folder, validated.output_format
        )
        # Windows unterscheidet keine Groß-/Kleinschreibung.
        key = str(output_path).casefold()
        if key in sources_by_target:
            raise ValidationError(
                f"{sources_by_target[key]} und {input_path} ergäben dieselbe Datei "
                f"{output_path}. Bitte eine davon umbenennen."
            )
        sources_by_target[key] = input_path
        plan.append((input_path, output_path))
    return plan


def _run_lama_batch(validated: ValidatedArgs) -> int:
    """Per-File-Lama-Schleife mit Pipeline-Hoisting.

    1. Pipeline einmal vor der Schleife laden.
    2. :func:`_plan_batch` liefert Quellen und Ziele deterministisch.
    3. Pro Datei: load → ``generate_seamless_tile`` → save.
    4. Per-File-Fehler (InvalidImage, OffsetError, LamaFillerError) loggen und überspringen — Lauf
       läuft weiter.
    """
    # --patch-cm ist Quilting-spezifisch und im LaMa-Pfad ohne Wirkung. Bewusst stumm
    # (logger.debug, kein Warning) — man darf das Flag im Shell-History stehen lassen und beide
    # Filler hintereinander probieren, ohne dass jeder LaMa-Lauf einen Warning produziert.
    if validated.patch_cm != DEFAULTS.patch_cm:
        logger.debug(
            "--patch-cm=%s gesetzt, im LaMa-Pfad ohne Wirkung.",
            validated.patch_cm,
        )

    try:
        plan = _plan_batch(validated)
    except ValidationError as exc:
        _print_error(str(exc))
        return _EXIT_VALIDATION

    try:
        pipeline = load_lama_pipeline(progress_cb=_lama_progress_cb)
    except ModelNotAvailableError as exc:
        _print_error(str(exc))
        return _EXIT_IO

    done = skipped = failed = 0

    bar = tqdm(
        total=len(plan),
        unit="file",
        file=sys.stderr,
        dynamic_ncols=True,
        disable=validated.quiet or not sys.stderr.isatty(),
    )
    try:
        for input_path, output_path in plan:
            if output_path.exists() and not validated.overwrite:
                logger.info("skip (existing): %s", output_path)
                skipped += 1
                bar.update(1)
                continue

            try:
                sample = load_image(input_path)
                master = generate_seamless_tile(
                    sample,
                    validated.source_cm,
                    pipeline=pipeline,
                    seed=validated.seed,
                    seam_width_pct=validated.seam_width_pct,
                    master_px=validated.master_px,
                    seam_mask=validated.seam_mask,
                )
                output_path.parent.mkdir(parents=True, exist_ok=True)
                save_image(master, output_path)
            except (InvalidImageError, OffsetError, LamaFillerError, OSError, ValueError) as exc:
                logger.warning("failed: %s — %s: %s", input_path, type(exc).__name__, exc)
                failed += 1
                bar.update(1)
                continue
            done += 1
            bar.update(1)
    finally:
        bar.close()

    print(f"Batch: done={done} skipped={skipped} failed={failed}")
    return _EXIT_OK


def main(argv: list[str] | None = None) -> int:
    """End-to-End-Eintrittspunkt für ``python -m backend.cli.batch_scale``.

    Filler-Dispatch:

    * ``--filler=lama`` (Default) → :func:`_run_lama_batch` mit
      Pipeline-Hoisting.
    * ``--filler=quilting`` und ``--filler=cv`` → Exit-Code 4.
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
        return _EXIT_VALIDATION if exit_.code != 0 else _EXIT_OK

    try:
        validated = validate_args(ns)
    except ValidationError as exc:
        _print_error(str(exc))
        return _EXIT_VALIDATION

    if validated.filler != _FILLER_LAMA:
        _print_error(f"--filler={validated.filler} ist noch nicht verfügbar. Möglich ist: lama.")
        return _EXIT_UNAVAILABLE

    return _run_lama_batch(validated)


if __name__ == "__main__":
    sys.exit(main())
