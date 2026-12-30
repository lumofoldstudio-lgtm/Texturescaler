"""Preview-Skalierung für JPEG-Thumbnails der Job-Resultate (Anker).

Pure-Function-Modul ohne File-IO, ohne FastAPI- oder Logger-Bezug — wie der Rest von
:mod:`backend.core`.

Konvention:

* **Aspect-preserving**: das längste Achsenmass wird auf ``max_side``
  gebracht, die andere Achse wird proportional skaliert. Bei
  ``max(image.shape[:2]) <= max_side`` bleibt das Bild bit-identisch
  (No-Op-Pfad).
* **Downsample-only**: Upscaling auf ein Preview ergibt keinen Sinn —
  Vorschauen müssen nicht größer als das Original werden. Der Pfad
  ist bewusst nicht implementiert; das Bild wird in dem Fall einfach
  unverändert zurückgegeben.
* **Interpolation**: ``cv2.INTER_AREA`` (richtige Wahl beim Downsample —
  aliasing-arm und farbtreu, analog
  :func:`backend.utils.image_io.resample_to_dpi`).
"""

from __future__ import annotations

import cv2
import numpy as np

DEFAULT_PREVIEW_MAX_SIDE = 2048
"""Default-Längsseite."""


def make_preview(image: np.ndarray, max_side: int = DEFAULT_PREVIEW_MAX_SIDE) -> np.ndarray:
    """Skaliert ``image`` auf eine Längsseite von ``max_side`` (aspect-preserving).

    No-Op-Pfad: liegt die größte Achse bereits unter ``max_side``,
    wird das Original zurückgegeben (keine Kopie nötig; der Aufrufer
    behandelt das Ergebnis read-only).

    Args:
        image: ``uint8``-RGB-Array der Shape ``(H, W, 3)``.
        max_side: Längsseite in Pixeln (> 0).

    Returns:
        ``uint8``-RGB-Array; entweder das Original (No-Op) oder ein
        proportional verkleinertes neues Array.

    Raises:
        ValueError: bei falscher Shape/dtype oder ``max_side <= 0``.
    """
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise ValueError(f"image muss dtype uint8 haben, war {image.dtype}")
    if max_side <= 0:
        raise ValueError(f"max_side muss > 0 sein, war {max_side}")

    h, w = image.shape[:2]
    longest = max(h, w)
    if longest <= max_side:
        return image

    scale = max_side / longest
    new_h = max(1, int(round(h * scale)))
    new_w = max(1, int(round(w * scale)))
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
