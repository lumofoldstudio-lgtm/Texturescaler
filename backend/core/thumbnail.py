"""Thumbnail-Skalierung für die Library-Werkbank.

Pure-Function-Modul ohne File-IO, ohne FastAPI- oder Logger-Bezug — wie der Rest von
:mod:`backend.core`. Wird vom Thumbnail-Endpoint (``backend/api/routes/thumbnails.py``) gerufen,
der den Disk-Cache führt; hier wird nur die reine Pixel-Skalierung gemacht.

Konvention:

* **Isotrope Skalierung**: das längste Achsenmass wird auf ``size``
  gebracht, die andere Achse wird proportional skaliert (Aspekt
  erhalten).
* **Downsample-only**: Quellen kleiner als ``size`` werden unverändert zurückgegeben — die
  Library zeigt 200²/512²/1024²-Vorschauen, Upscaling auf eine kleine Quelle wäre visuell sinnlos
  und würde die JPG-Caches der ``thumbnails``-Route nur künstlich aufblähen.
* **Interpolation**: ``cv2.INTER_AREA`` — analog zu
  :func:`backend.core.preview.make_preview` (aliasing-arm und farbtreu
  beim Downsample).
* **Schichten-Vertrag**: Pure-NumPy/cv2, keine Pydantic-Modelle, kein ``backend.utils.image_io``
  (das macht der Aufrufer im API-Layer).
"""

from __future__ import annotations

import cv2
import numpy as np


def make_thumbnail(image: np.ndarray, size: int) -> np.ndarray:
    """Skaliert ``image`` isotrop auf eine Längsseite von ``size``.

    No-Op-Pfad: liegt die größte Achse bereits unter oder gleich
    ``size``, wird das Original ohne Kopie zurückgegeben — der
    Aufrufer behandelt das Ergebnis read-only. Sonst wird mit
    ``cv2.INTER_AREA`` auf ``(new_w, new_h)`` skaliert, wobei
    ``max(new_h, new_w) == size``.

    Args:
        image: ``uint8``-RGB-Array der Shape ``(H, W, 3)``. size: Ziel-Längsseite in Pixeln (> 0).
        In der Library sind 200, 512 und 1024 die typischen Werte.

    Returns:
        ``uint8``-RGB-Array; entweder das Original (No-Op) oder ein
        proportional verkleinertes neues Array der Form ``(new_h, new_w, 3)``.

    Raises:
        ValueError: bei falscher Shape, falschem dtype oder ``size <= 0``.
    """
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise ValueError(f"image muss dtype uint8 haben, war {image.dtype}")
    if size <= 0:
        raise ValueError(f"size muss > 0 sein, war {size}")

    h, w = image.shape[:2]
    longest = max(h, w)
    if longest <= size:
        return image

    scale = size / longest
    new_h = max(1, int(round(h * scale)))
    new_w = max(1, int(round(w * scale)))
    return cv2.resize(image, (new_w, new_h), interpolation=cv2.INTER_AREA)
