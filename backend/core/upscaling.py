"""Upscaling-Modul — Lanczos/Bicubic-Resampling als pure Pipeline-Funktion.

Pixel-Domäne, kein cm/dpi (das passiert in der CLI-Schicht). Keine File-IO-,
FastAPI- oder Logger-Abhängigkeiten — analog zu :mod:`backend.core.quilting`.

Strategische Entscheidungen:

* **Backend OpenCV.** ``cv2.resize`` mit ``INTER_LANCZOS4`` (8-Tap) bzw. ``INTER_CUBIC``. Schnell
  (C-Level), keine zusätzliche Dependency, konsistent mit dem Stack. Pillow bleibt für Datei-IO
  reserviert. Border-Mode bleibt cv2-Default (``BORDER_REFLECT_101``); für Stein-/ Marmor-Material
  ohne Rand-Detail unkritisch.
* **API: XOR factor / target_size.** Genau einer der beiden Wege muss gesetzt sein. Der Core bleibt
  rein pixel-domain; cm/dpi-Umrechnung bleibt in der CLI.
* **dtype-Konvention.** ``uint8``-Input → ``uint8``-Output; cv2 castet bei ``uint8``-Input
  automatisch mit Clipping. Lanczos und Bicubic sind reine Pixel-Funktionen, kein Seed nötig —
  gleicher Input + gleicher Mode → bit-identischer Output (innerhalb einer cv2-Version).
* **No-Op-Pfad.** ``factor=1.0`` bzw. ``target_size == source.shape[:2]``
  liefert eine bit-identische ``np.ndarray.copy()`` zurück, kein
  Resize-Round-Trip.
"""

from __future__ import annotations

import math
from typing import Literal

import cv2
import numpy as np

Mode = Literal["lanczos", "bicubic"]
"""Erlaubte Resampling-Verfahren. Wird auch von der CLI als Choice-Quelle
über :func:`typing.get_args` ausgelesen — Single-Source-of-Truth."""

_INTERPOLATION: dict[str, int] = {
    "lanczos": cv2.INTER_LANCZOS4,
    "bicubic": cv2.INTER_CUBIC,
}


class UpscaleError(Exception):
    """Algorithmus-Fehler im Upscaling-Modul.

    Analog zu :class:`backend.core.quilting.QuiltError`. Wird geworfen bei
    Verletzungen der :func:`upscale`-Vor­bedingungen (Shape, dtype, Argument-
    Kombination, Wertebereich).
    """


def upscale(
    source: np.ndarray,
    *,
    factor: float | None = None,
    target_size: tuple[int, int] | None = None,
    mode: Mode = "lanczos",
) -> np.ndarray:
    """Skaliert ein RGB-Bild auf eine neue Auflösung.

    Genau einer von ``factor`` und ``target_size`` muss gesetzt sein (XOR-Vertrag). Die Rundung von
    ``factor`` auf Pixel folgt dem Banker-Rounding aus :func:`backend.utils.units.cm_to_px` —
    Konsistenz über die gesamte Pipeline.

    Args:
        source: Eingabe-Bild als ``uint8``-Array der Form ``(H, W, 3)``.
        factor: Uniformer Skalierungsfaktor (> 0, endlich). ``factor=1.0``
            liefert eine bit-identische Kopie ohne Resize.
        target_size: Ziel-Auflösung als ``(height, width)`` in Pixeln
            (beide > 0). Reihenfolge ist analog zu ``np.ndarray.shape[:2]``.
        mode: ``"lanczos"`` (Default, 8-Tap) oder ``"bicubic"``.

    Returns:
        Ausgabe-Bild als ``uint8``-Array der Form ``(target_h, target_w, 3)``.
        Bei No-Op-Pfad eine ``copy()`` der Source.

    Raises:
        UpscaleError: Bei Shape-/dtype-Verletzungen, ungültiger Argument-
            Kombination oder ungültigen Werten (``factor <= 0``, NaN/Inf,
            ``target_size``-Komponente ≤ 0, unbekannter ``mode``).
    """
    _validate_source(source)
    target_h, target_w = _resolve_target_size(source, factor=factor, target_size=target_size)
    interpolation = _resolve_interpolation(mode)

    src_h, src_w = source.shape[:2]
    if target_h == src_h and target_w == src_w:
        return source.copy()

    # cv2.resize erwartet dsize als (W, H) — Reihenfolge gegenüber numpy umgedreht.
    return cv2.resize(source, (target_w, target_h), interpolation=interpolation)


def _validate_source(source: np.ndarray) -> None:
    """Prüft Shape ``(H, W, 3)`` und dtype ``uint8``."""
    if not isinstance(source, np.ndarray):
        raise UpscaleError(f"source muss ein np.ndarray sein, war {type(source).__name__}")
    if source.ndim != 3 or source.shape[2] != 3:
        raise UpscaleError(f"source muss Shape (H, W, 3) haben, war {source.shape}")
    if source.dtype != np.uint8:
        raise UpscaleError(f"source muss dtype uint8 haben, war {source.dtype}")


def _resolve_target_size(
    source: np.ndarray,
    *,
    factor: float | None,
    target_size: tuple[int, int] | None,
) -> tuple[int, int]:
    """Bestimmt ``(target_h, target_w)`` aus genau einem der beiden Argumente."""
    if (factor is None) == (target_size is None):
        raise UpscaleError(
            "Genau eines von 'factor' und 'target_size' muss gesetzt sein "
            f"(factor={factor!r}, target_size={target_size!r})"
        )

    src_h, src_w = source.shape[:2]
    if factor is not None:
        if not math.isfinite(factor) or factor <= 0:
            raise UpscaleError(f"factor muss > 0 und endlich sein, war {factor!r}")
        return round(src_h * factor), round(src_w * factor)

    assert target_size is not None  # mypy-Hinweis; durch XOR-Check oben garantiert
    if len(target_size) != 2:
        raise UpscaleError(f"target_size muss (height, width) sein, war {target_size!r}")
    target_h, target_w = target_size
    if not isinstance(target_h, int) or not isinstance(target_w, int):
        raise UpscaleError(
            f"target_size muss ganzzahlige Pixel-Werte enthalten, war {target_size!r}"
        )
    if target_h <= 0 or target_w <= 0:
        raise UpscaleError(f"target_size-Komponenten müssen > 0 sein, war {target_size!r}")
    return target_h, target_w


def _resolve_interpolation(mode: str) -> int:
    """Mappt den ``mode``-String auf den passenden cv2-Interpolations-Code."""
    try:
        return _INTERPOLATION[mode]
    except KeyError as exc:
        valid = ", ".join(sorted(_INTERPOLATION))
        raise UpscaleError(f"mode muss einer von {{{valid}}} sein, war {mode!r}") from exc
