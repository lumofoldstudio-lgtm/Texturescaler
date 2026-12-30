"""Robustes Laden und Speichern von Bilddateien als RGB-NumPy-Arrays.

* **Pillow als Loader.** Pillow ist tolerant bei Format-Quirks (TIFF-Tags, EXIF-Orientation,
  WEBP-Alpha). OpenCV bleibt für interne Operationen reserviert.
* **sRGB-naiv.** Ausgabe ist immer ``uint8`` RGB, ICC-Profile werden ignoriert und nicht
  durchgereicht. Enthält die Datei ein Profil, das nicht sRGB ist, weist ein Logger-Warning auf
  mögliche Farbabweichung hin.
* **Alpha → Weiß-Komposit.** Jede Form von Transparenz (RGBA, Graustufe mit Alpha, Palette,
  tRNS-Farbe) wird auf weißem Hintergrund komponiert; ein Logger-Warning macht das transparent.
* **EXIF-Auto-Rotate.** ``ImageOps.exif_transpose`` wird vor jeder weiteren Verarbeitung
  angewendet, der EXIF-Tag wird verworfen.
* **Grenzen vor dem Dekodieren.** Nur die Decoder aus
  :data:`DECODER_FORMATS` sind erlaubt, und die Pixelzahl wird aus dem
  Header geprüft, bevor Speicher für die Bilddaten angelegt wird.
* **Atomares Speichern.** :func:`save_image` ersetzt ein vorhandenes Ziel
  erst, wenn das neue Bild vollständig geschrieben ist.

PIL-Exceptions werden grundsätzlich in :class:`InvalidImageError`
verpackt — Aufrufer dürfen keinen Roh-PIL-Crash sehen.
"""

from __future__ import annotations

import logging
import math
import warnings
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import cv2
import numpy as np
from PIL import ExifTags, Image, ImageOps, UnidentifiedImageError

from backend.utils.atomic_io import atomic_target
from backend.utils.units import CM_PER_INCH

logger = logging.getLogger(__name__)

WHITE_BACKGROUND = (255, 255, 255)

DECODER_FORMATS: tuple[str, ...] = ("PNG", "JPEG", "TIFF", "BMP", "WEBP")
"""Erlaubte Pillow-Decoder. Pillow kennt rund 40 Formate, viele davon selten
genutzt und wiederholt mit Sicherheitslücken — die App braucht nur diese."""

MAX_IMAGE_PIXELS = 178_956_970
"""Obergrenze beim Laden (rund 13.377 × 13.377 px). Entspricht der harten
Grenze, ab der Pillow selbst eine ``DecompressionBombError`` wirft."""

RESAMPLE_ASPECT_WARNING_RATIO = 1.05
"""Schwelle für den cm-Aspect-Inkonsistenz-Warning in :func:`resample_to_dpi`.

Liegen die beiden Achsen-Faktoren um mehr als 5 % auseinander, hat der
User die cm-Schätzung auf einer Achse vermutlich falsch — der isotrope
Resample kompromittiert dann geometrisch (Output-Aspect = Image-Aspect),
und der Warning macht das transparent.
"""


class InvalidImageError(Exception):
    """Bild konnte nicht geladen werden (Datei fehlt, korrupt oder unlesbar).

    Hält Pfad und Grund als Attribute, damit Aufrufer sie strukturiert
    weiterverwenden können (Logging, UI-Fehlertext).
    """

    def __init__(self, path: Path, reason: str) -> None:
        self.path = path
        self.reason = reason
        super().__init__(f"Bild konnte nicht geladen werden ({path}): {reason}")


class ImageTooLargeError(InvalidImageError):
    """Bild hat mehr Pixel als :data:`MAX_IMAGE_PIXELS`."""


_DECODE_ERRORS = (
    UnidentifiedImageError,
    Image.DecompressionBombError,
    OSError,
    ValueError,
    SyntaxError,
)
"""Alles, was Pillow bei kaputten oder feindlichen Dateien wirft."""


@contextmanager
def open_checked(path: Path) -> Iterator[Image.Image]:
    """Öffnet ein Bild mit erlaubtem Decoder und geprüfter Pixelzahl.

    Liest nur den Header; die Bilddaten dekodiert erst der Aufrufer.
    Pillow-Fehler — auch aus dem ``with``-Block — werden zu
    :class:`InvalidImageError`.
    """
    if not path.is_file():
        raise InvalidImageError(path, "Datei nicht gefunden")
    try:
        with warnings.catch_warnings():
            # Die Warnschwelle liegt bei der Hälfte unserer eigenen Grenze.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            raw = Image.open(path, formats=DECODER_FORMATS)
        with raw:
            width, height = raw.size
            if width * height > MAX_IMAGE_PIXELS:
                raise ImageTooLargeError(path, _too_large_reason(width, height))
            yield raw
    except InvalidImageError:
        raise
    except Image.DecompressionBombError as e:
        raise ImageTooLargeError(path, f"zu viele Pixel ({e})") from e
    except _DECODE_ERRORS as e:
        raise InvalidImageError(path, f"PIL: {e}") from e


def _too_large_reason(width: int, height: int) -> str:
    return (
        f"{width} × {height} px sind mehr als die erlaubten "
        f"{MAX_IMAGE_PIXELS / 1e6:.0f} Megapixel. Bild vorher verkleinern."
    )


def read_image_size(path: Path) -> tuple[int, int]:
    """Liefert ``(Breite, Höhe)`` nach EXIF-Drehung, ohne zu dekodieren."""
    with open_checked(path) as raw:
        width, height = raw.size
        orientation = raw.getexif().get(ExifTags.Base.Orientation)
    return (height, width) if orientation in (5, 6, 7, 8) else (width, height)


def _warn_about_profile(img: Image.Image, path: Path) -> None:
    profile = img.info.get("icc_profile")
    if profile and b"sRGB" not in profile and b"s\x00R\x00G\x00B" not in profile:
        logger.warning(
            f"{path}: eingebettetes Farbprofil wird ignoriert (Annahme sRGB), "
            "Farben können abweichen"
        )


def to_rgb(img: Image.Image, path: Path) -> Image.Image:
    """Konvertiert nach RGB; Transparenz wird auf Weiß gelegt."""
    if img.has_transparency_data:
        logger.warning(f"{path}: Alpha-Kanal verworfen, weißer Hintergrund eingesetzt")
        rgba = img if img.mode == "RGBA" else img.convert("RGBA")
        background = Image.new("RGB", rgba.size, WHITE_BACKGROUND)
        background.paste(rgba, mask=rgba.getchannel("A"))
        return background
    return img if img.mode == "RGB" else img.convert("RGB")


def load_image(path: Path) -> np.ndarray:
    """Lädt ein Bild als ``uint8``-RGB-Array der Form ``(H, W, 3)``.

    Unterstützt PNG, JPG, TIFF, BMP, WEBP. EXIF-Orientation wird
    angewendet, transparente Bilder werden mit Warning auf weißen
    Hintergrund komponiert, alle anderen Modi werden auf RGB konvertiert.

    Wirft :class:`InvalidImageError` mit Pfad und Grund, wenn die Datei
    fehlt, zu viele Pixel hat (:class:`ImageTooLargeError`) oder nicht
    dekodiert werden kann.
    """
    with open_checked(path) as raw:
        raw.load()
        _warn_about_profile(raw, path)
        return np.array(to_rgb(ImageOps.exif_transpose(raw), path), dtype=np.uint8)


def load_image_reduced(path: Path, min_side: int) -> np.ndarray:
    """Wie :func:`load_image`, darf aber gröber dekodieren (für Thumbnails).

    JPEG kann direkt in 1/2, 1/4 oder 1/8 dekodiert werden. Gewählt wird die
    kleinste Stufe, deren **kürzere** Seite noch mindestens ``min_side`` hat.
    Andere Formate werden normal geladen.
    """
    with open_checked(path) as raw:
        if raw.format == "JPEG":
            raw.draft("RGB", (min_side, min_side))
        raw.load()
        return np.array(to_rgb(ImageOps.exif_transpose(raw), path), dtype=np.uint8)


# --- Resample ---------------------------------------------------------------


def resample_to_dpi(
    image: np.ndarray,
    source_cm: tuple[float, float],
    dpi: int,
) -> np.ndarray:
    """Skaliert ein Roh-Bild isotrop auf den Ziel-px/cm-Raum von ``dpi``.

    Image-Quilting hat einen impliziten Maßstabs-Vertrag: Source und
    Target sollen die gleichen px/cm haben. Ohne diese Normalisierung
    sampelt :func:`backend.core.quilting.quilt` Patches in roh-px,
    ignoriert die User-cm-Angabe und liefert Output im falschen
    Maßstab. Dieser Helper erzwingt den Vertrag, indem er das Bild —
    dessen px-Maße in ``source_cm`` interpretiert werden — auf den
    Ziel-px/cm-Raum bringt.

    **Isotrop** — das Image-Aspect bleibt bit-genau erhalten, kein
    Verzerren. Verlässlich ist nur das Verhältnis der grafischen
    Formen; die cm-Maße sind User-Schätzung und dürfen das Bild nicht
    kippen.

    Skalierungsfaktor ist das **geometrische Mittel** der beiden
    Achsen-Faktoren ``fx``, ``fy``. Bei perfekt passender User-cm-
    Aspect sind beide Faktoren identisch (Mittel trivial); bei
    Abweichung wird symmetrisch kompromittiert. Liegen die Faktoren
    um mehr als :data:`RESAMPLE_ASPECT_WARNING_RATIO` auseinander,
    geht ein ``logger.warning`` raus.

    No-op (Bit-Identität), wenn die scale-bedingte Pixel-Differenz
    auf der größeren Achse unter 1 px liegt — sonst:

    * ``scale < 1`` → ``cv2.INTER_AREA`` (saubere Downscale-Filter).
    * ``scale > 1`` → ``cv2.INTER_LANCZOS4`` (schärfster Upscale).

    Args:
        image: ``uint8``-RGB-Array der Form ``(H, W, 3)``.
        source_cm: Physikalische Quell-Maße ``(W_cm, H_cm)`` —
            CLI-Konvention Width zuerst, symmetrisch zu ``target_cm``.
        dpi: Ziel-Auflösung in Punkten pro Zoll.

    Returns:
        ``uint8``-RGB-Array im Ziel-px/cm-Raum.

    Raises:
        ValueError: bei falscher Shape/dtype, nicht-positiven cm oder
            ``dpi <= 0``.
    """
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise ValueError(f"image muss dtype uint8 haben, war {image.dtype}")
    w_cm, h_cm = source_cm
    if w_cm <= 0 or h_cm <= 0:
        raise ValueError(f"source_cm muss positiv sein, war {source_cm}")
    if dpi <= 0:
        raise ValueError(f"dpi muss > 0 sein, war {dpi}")

    img_h, img_w = image.shape[:2]
    fx = w_cm * dpi / CM_PER_INCH / img_w
    fy = h_cm * dpi / CM_PER_INCH / img_h

    ratio = max(fx, fy) / min(fx, fy)
    if ratio > RESAMPLE_ASPECT_WARNING_RATIO:
        logger.warning(
            "resample_to_dpi: cm-Aspect-Inkonsistenz "
            "(fx=%.4f, fy=%.4f, Verhältnis=%.3f) — "
            "Image-Aspect bleibt, geometrisches Mittel angewandt",
            fx,
            fy,
            ratio,
        )

    scale = math.sqrt(fx * fy)

    if abs(scale - 1.0) < 1.0 / max(img_h, img_w):
        return image

    new_w = round(img_w * scale)
    new_h = round(img_h * scale)
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LANCZOS4
    return cv2.resize(image, (new_w, new_h), interpolation=interp)


# --- Speichern --------------------------------------------------------------

# Lookup ist case-insensitiv (siehe ``save_image``), damit ``OUT.PNG`` genauso funktioniert wie
# ``out.png``.
_SUFFIX_TO_FORMAT: dict[str, str] = {
    ".png": "PNG",
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".bmp": "BMP",
    ".webp": "WEBP",
}

# Nur diese Formate werten ``quality`` aus; bei den anderen wird der
# Parameter still ignoriert (statt PIL einen unbekannten Key durchzureichen).
_QUALITY_AWARE_FORMATS = frozenset({"JPEG", "WEBP"})

#: Öffentliche, case-insensitive Whitelist der von :func:`save_image` schreibbaren Datei-Endungen
#: (inkl. führendem Punkt, lowercase). Aufrufer können damit eine Ziel-Endung **vor** einem
#: teuren Render validieren (``POST /prep-save`` prüft ``save_path`` vorab statt erst beim
#: Schreiben zu crashen).
SUPPORTED_SAVE_SUFFIXES: frozenset[str] = frozenset(_SUFFIX_TO_FORMAT)


def save_image(image: np.ndarray, path: Path, *, quality: int = 85) -> None:
    """Speichert ein ``uint8``-RGB-Array als Bilddatei.

    Das Zielformat wird aus ``path.suffix`` abgeleitet; unterstützt sind
    PNG, JPG/JPEG, TIFF/TIF, BMP und WEBP. ``quality`` greift nur bei
    JPEG und WEBP — bei verlustfreien Formaten wird der Parameter
    ignoriert, ein expliziter Default-Wert führt also nicht zum Crash.

    Geschrieben wird atomar (:func:`backend.utils.atomic_io.atomic_target`):
    Scheitert das Kodieren oder der Tausch, bleibt eine vorhandene Datei
    unverändert.

    Wirft :class:`ValueError`, wenn das Suffix unbekannt ist oder das
    Array nicht in der erwarteten Form ``(H, W, 3)`` mit ``dtype=uint8``
    vorliegt.
    """
    suffix = path.suffix.lower()
    if suffix not in _SUFFIX_TO_FORMAT:
        supported = ", ".join(sorted(_SUFFIX_TO_FORMAT))
        raise ValueError(f"Unbekanntes Datei-Suffix '{path.suffix}' (unterstützt: {supported})")
    if image.dtype != np.uint8:
        raise ValueError(f"Bild muss dtype uint8 haben, ist {image.dtype}")
    if image.ndim != 3:
        raise ValueError(f"Bild muss 3-dimensional sein (H, W, 3), Shape ist {image.shape}")
    if image.shape[2] != 3:
        raise ValueError(f"Bild muss 3 Kanäle (RGB) haben, hat {image.shape[2]}")

    fmt = _SUFFIX_TO_FORMAT[suffix]
    save_kwargs: dict[str, object] = {"format": fmt}
    if fmt in _QUALITY_AWARE_FORMATS:
        save_kwargs["quality"] = quality

    with atomic_target(path) as temp:
        Image.fromarray(image).save(temp, **save_kwargs)
