"""LaMa-Inpainting-Filler für die Pipeline.

LaMa = **L**arge **Ma**sk inpainting, Apache-2.0-Modell von Samsung
Research, speziell für große rechteckige Masken-Regionen trainiert.

Schicht-Vertrag:

* **Pipeline-Handle kommt von außen.** Dieses Modul importiert weder
  ``onnxruntime`` noch ``huggingface_hub`` noch ``optimum`` noch
  ``torch`` — die Pipeline ist ein :class:`LamaSession`-Protokoll
  und wird vom Aufrufer (CLI über :mod:`backend.utils.model_store`)
  übergeben. So bleibt :mod:`backend.core` frei von Netz- und Modell-IO.
* **Reine Pure-Function:** kein File-IO, kein Logger, keine
  Pipeline-Konstruktion. Determinismus: gleiches Bild + gleiche Maske
  + gleiche Pipeline → bit-identische Ausgabe (Pipeline selbst ist
  deterministisch, LaMa hat keinen Rausch-Anteil im Inpainting-Pfad).

Schmale Streifen (4 × seam_width × volle Breite) würden zur Inferenz-Zeit mit
``onnxruntime.InvalidArgument`` brechen. Default ist daher ``tile_strategy=False``
(Vollbild-Inferenz auf 512²).

Post-Korrektur: Außerhalb der Maske werden **Original-Pixel hart zurückkopiert** — LaMa schreibt
manchmal Pixel knapp neben der Maske wegen Quantisierungs-Rundung, und die
Pixel-Identitäts-Property darf das nicht durchgehen lassen.
"""

from __future__ import annotations

from typing import Protocol

import numpy as np


class LamaSession(Protocol):
    """Minimaler Pipeline-Vertrag für LaMa-Inpainting.

    Die konkrete Pipeline (Onnx-Runtime-Inferenz-Session) wird in :mod:`backend.utils.model_store`
    geladen und nach außen als Protocol durchgereicht — dieses Modul importiert weder
    ``onnxruntime`` noch ``huggingface_hub``. Mock-Pipelines im Test erfüllen das Protocol per
    Duck-Typing.
    """

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        """Führe LaMa-Inferenz auf ``image`` mit ``mask`` aus.

        :param image: ``uint8``-Array ``(H, W, 3)`` RGB.
        :param mask: ``uint8``-Array ``(H, W)``. ``255`` markiert zu
            füllende Pixel, ``0`` markiert zu erhaltende Pixel.
        :returns: ``uint8``-Array ``(H, W, 3)`` RGB mit gefüllten Pixeln.
            Pixel außerhalb der Maske dürfen geringfügig abweichen
            (Quantisierungs-Rundung) — die Post-Korrektur in
            :func:`fill_with_lama` stellt Pixel-Identität wieder her.
        """
        ...


class LamaFillerError(ValueError):
    """Ungültige Eingaben für :func:`fill_with_lama`.

    Bewusst ``ValueError``-Subklasse, weil alle Fehlerfälle Eingabe-
    Verträge betreffen (Shape/dtype/Maske-Geometrie) — der Aufrufer
    soll die Eingabe korrigieren, nicht den Algorithmus debuggen.
    """


def fill_with_lama(
    image: np.ndarray,
    mask: np.ndarray,
    *,
    pipeline: LamaSession,
    tile_strategy: bool = False,
) -> np.ndarray:
    """Füllt die Maske im ``image`` per LaMa-Inpainting.

    :param image: ``uint8``-Array ``(H, W, 3)`` RGB. Bei Pipeline bereits offset-verschoben — diese
        Funktion macht keine Offset-Logik. :param mask: ``uint8``-Array ``(H, W)``. ``255`` =
        füllen, ``0`` = unverändert (vgl.
        :func:`backend.core.seamless_offset.compute_offset_mask`). :param pipeline:
        :class:`LamaSession`-konformer Handle, vom Aufrufer injiziert. Dieser Modul lädt keine
        Pipeline. :param tile_strategy: Wenn ``False`` läuft das Vollbild durch die Pipeline — der
        einzige Modus, den die fix-512²-Carve/LaMa-Onnx-Variante akzeptiert. Wenn ``True``, wird
        LaMa auf zwei schmale Streifen um die Naht-Linien angewendet. :returns: ``uint8``-Array
        ``(H, W, 3)`` mit gefüllter Maske. Pixel außerhalb der Maske sind bit-identisch zu
        ``image`` (Post-Korrektur). :raises LamaFillerError: bei Shape-, dtype- oder
        Maske-Geometrie-Verletzungen.
    """
    _validate_inputs(image, mask)
    if tile_strategy:
        return _fill_two_strips(image, mask, pipeline)
    return _fill_full_frame(image, mask, pipeline)


# --- Validierung -------------------------------------------------------------


def _validate_inputs(image: np.ndarray, mask: np.ndarray) -> None:
    """Shape/dtype-Validierung gemäß ``fill_with_lama``-Vertrag."""
    if not isinstance(image, np.ndarray):
        raise LamaFillerError(f"image muss numpy.ndarray sein, war {type(image).__name__}")
    if image.ndim != 3 or image.shape[2] != 3:
        raise LamaFillerError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise LamaFillerError(f"image muss dtype uint8 haben, war {image.dtype}")

    if not isinstance(mask, np.ndarray):
        raise LamaFillerError(f"mask muss numpy.ndarray sein, war {type(mask).__name__}")
    if mask.ndim != 2:
        raise LamaFillerError(f"mask muss Shape (H, W) haben, war {mask.shape}")
    if mask.dtype != np.uint8:
        raise LamaFillerError(f"mask muss dtype uint8 haben, war {mask.dtype}")
    if image.shape[:2] != mask.shape:
        raise LamaFillerError(
            f"image.shape[:2]={image.shape[:2]} stimmt nicht mit mask.shape={mask.shape} überein"
        )


# --- Tile-Strategie -----------------------------------------------------


def _infer_strip_geometry(mask: np.ndarray) -> tuple[int, int]:
    """Leitet ``(sw_y, sw_x)`` aus einer Kreuz-Maske ab.

    Erwartet die von :func:`backend.core.seamless_offset.compute_offset_mask`
    erzeugte Naht-Kreuz-Maske: ein horizontaler Streifen mit ``sw_y``
    voll-255-Reihen und ein vertikaler Streifen mit ``sw_x`` voll-255-
    Spalten, die sich in der Bildmitte kreuzen.

    Ableitung:

    - ``sw_y`` = Anzahl Reihen, in denen *jeder* Pixel = 255 ist
      (genau die Reihen des horizontalen Naht-Arms).
    - ``sw_x`` = Anzahl Spalten, in denen *jeder* Pixel = 255 ist
      (genau die Spalten des vertikalen Naht-Arms).

    :raises LamaFillerError: wenn weder Reihen noch Spalten voll-255
        sind — das wäre keine Kreuz-Maske.
    """
    row_full = (mask == 255).all(axis=1)
    col_full = (mask == 255).all(axis=0)
    sw_y = int(row_full.sum())
    sw_x = int(col_full.sum())
    if sw_y == 0 or sw_x == 0:
        raise LamaFillerError(
            "Maske enthält kein Naht-Kreuz (keine voll-255-Reihen oder "
            "-Spalten). Erwartet ist eine Maske von "
            "backend.core.seamless_offset.compute_offset_mask."
        )
    return sw_y, sw_x


def _strip_range(center: int, strip_size: int, axis_size: int) -> tuple[int, int]:
    """Berechnet ein Index-Intervall ``[start, end)`` der Länge ``strip_size``
    zentriert um ``center``, geclampt auf ``[0, axis_size]``.

    Wird nur bei Vorbedingung ``strip_size <= axis_size`` aufgerufen
    (für seam_width_pct ≤ 0.15 ist ``4 × sw <= 0.6 × axis``, also weit
    unterhalb der Grenze).
    """
    start = center - strip_size // 2
    if start < 0:
        start = 0
    end = start + strip_size
    if end > axis_size:
        end = axis_size
        start = end - strip_size
    return start, end


def _fill_two_strips(image: np.ndarray, mask: np.ndarray, pipeline: LamaSession) -> np.ndarray:
    """Tile-Strategie: zwei Streifen statt Vollbild.

    1. ``sw_y``, ``sw_x`` aus Maske ableiten.
    2. Horizontaler Streifen (volle Breite, Höhe ``4 × sw_y``) um die
       horizontale Naht-Linie inferieren und in ``out`` zurückkopieren.
    3. Vertikaler Streifen (volle Höhe, Breite ``4 × sw_x``) um die
       vertikale Naht-Linie inferieren und in ``out`` zurückkopieren.
    4. Post-Korrektur: Pixel außerhalb der Maske aus dem Original hart zurücksetzen (kompensiert
       Quantisierungs-Pixel-Drift).
    """
    h, w = mask.shape
    sw_y, sw_x = _infer_strip_geometry(mask)

    h_strip = 4 * sw_y
    w_strip = 4 * sw_x

    y0, y1 = _strip_range(h // 2, h_strip, h)
    x0, x1 = _strip_range(w // 2, w_strip, w)

    out = image.copy()

    horiz = image[y0:y1, :, :]
    horiz_mask = mask[y0:y1, :]
    horiz_filled = pipeline.infer(horiz, horiz_mask)
    out[y0:y1, :, :] = horiz_filled

    vert = image[:, x0:x1, :]
    vert_mask = mask[:, x0:x1]
    vert_filled = pipeline.infer(vert, vert_mask)
    out[:, x0:x1, :] = vert_filled

    inactive = mask == 0
    out[inactive] = image[inactive]
    return out


def _fill_full_frame(image: np.ndarray, mask: np.ndarray, pipeline: LamaSession) -> np.ndarray:
    """Vollbild-Variante (``tile_strategy=False``) — nur für Vergleich.

    Wird produktiv nicht genutzt (RAM-Skalierung). Test-Property „Tile-Strategie ≡ Vollbild" prüft,
    dass beide Pfade unter einer konstant-fillenden Mock-Pipeline numerisch identisch sind.
    """
    filled = pipeline.infer(image, mask)
    out = filled.copy()
    inactive = mask == 0
    out[inactive] = image[inactive]
    return out
