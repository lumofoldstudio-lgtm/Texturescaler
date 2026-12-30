"""Tile-Wise-LaMa für Composer-Canvases (Option-A).

Der ``compose_mode``-Pfad in :mod:`backend.api.routes.generate` ist entfernt; die heutige
Compose-Pipeline läuft über :mod:`backend.api.routes.compose` mit der 512x512-Master von
:mod:`backend.core.seamless_offset`. ``fill_canvas_with_lama`` bleibt trotzdem im Repo (A) als
Vorbereitung für eine spätere **Multi-Crop-Master**-Variante: wenn der Composer mehrere
quadratische Crops zu einer größeren Master verschmelzen soll, braucht das exakt die hier
eingebaute Tile-Wise-LaMa-Logik. Tests (``test_lama_canvas``) laufen weiter, Coverage bleibt
erhalten — Löschen nach Git-History wäre im V3-Pfad teurer als der Pflege-Overhead heute.

Pure-Function-Modul, das eine vorgeladene LaMa-Inferenz-Pipeline aus
:mod:`backend.utils.model_store` über ein arbitrary-N*512 x M*512-Canvas loslässt, indem es das
Canvas in 512x512-Kacheln zerlegt und jede nicht-leere Kachel einzeln durch
:func:`backend.core.lama_filler.fill_with_lama` schickt. Damit kann der V2-Composer beliebig große
Compositionen mit derselben fix-512x512-Onnx-Pipeline blenden, ohne dass die LaMa-Session N*M-mal
neu instanziiert werden muss.

Schicht-Vertrag:

* **Reine Core-Funktion.** Keine FastAPI-, HTTP-, File-IO- oder Logger-
  Konstruktions-Imports. Logger wird per :mod:`logging` lokal bezogen,
  keine Handler-Konfiguration.
* **Pipeline-Handle kommt von außen.** Analog
  :mod:`backend.core.lama_filler` ist die :class:`LamaSession` ein
  Protocol; dieses Modul lädt keine Modelle.
* **OffsetError als gemeinsamer Fehlertyp.** Verletzt der Aufrufer den
  Shape-/dtype-/Vielfaches-von-512-Vertrag, wird
  :class:`backend.core.seamless_offset.OffsetError` geworfen — derselbe
  Typ wie bei :func:`backend.core.seamless_offset._validate_seam_mask`,
  damit der API-Layer beide Pfade einheitlich behandeln kann.

Performance-Notiz: Leere Tiles (``mask == 0`` vollständig) überspringen
den LaMa-Call komplett (kein Overhead). Bei typischen Composer-
Workflows (4-16 Tiles, davon ~30% mit Nahtkante) reduziert das die
LaMa-Inferenz-Zeit auf ein Drittel.
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from backend.core import OperationCancelledError
from backend.core.lama_filler import LamaSession, fill_with_lama
from backend.core.seamless_offset import OffsetError

logger = logging.getLogger(__name__)

TILE_PX: int = 512
"""Kantenlänge der LaMa-Kacheln in Pixeln.

Hart auf 512 gepinnt, weil das Carve/LaMa-Onnx-Bundle keine anderen Input-Achsen akzeptiert.
Änderung verlangt ein ONNX-Modell mit dynamischen Achsen —."""

MAX_CANVAS_PX: int = 4608
"""Obergrenze für jede Canvas-Achse (9 * TILE_PX).

Begrenzt indirekt das Composer-Grid auf 8x8 Tiles bei Composite-Maßen <= 4096 px — das hier ist
512 px höher als das Frontend-Limit, damit historische Aufrufer ein Padding auf das nächste
512-Vielfache vornehmen können."""


def fill_canvas_with_lama(
    canvas: np.ndarray,
    mask: np.ndarray,
    *,
    pipeline: LamaSession,
    cancel_token: threading.Event | None = None,
) -> np.ndarray:
    """Füllt die Maske im ``canvas`` per Tile-Wise-LaMa-Inpainting.

    Algorithmus (Option-A):

    1. Validiere Shape/dtype-Verträge (siehe :func:`_validate_canvas_and_mask`).
    2. Iteriere zeilenweise über alle ``(TILE_PX, TILE_PX)``-Kacheln.
    3. Pro Kachel: wenn die Tile-Maske leer ist, kopiere die
       Canvas-Tile direkt in den Output (LaMa-Call gespart).
    4. Sonst: rufe :func:`backend.core.lama_filler.fill_with_lama` mit
       dem 512x512-Crop und schreibe das Ergebnis an dieselbe Position
       im Output.

    Pixel-Identität: Pixel mit ``mask == 0`` bleiben bit-identisch zur Eingabe. ``fill_with_lama``
    macht die Post-Korrektur tile-lokal, der Tile-Wise-Wrapper hier muss sie nicht nochmal anwenden
    — die nicht-Maske-Pixel landen unverändert im Output.

    Cancel-Hook: Vor jeder Sub-Tile-Iteration prüft die Funktion ``cancel_token.is_set()`` und
    wirft :class:`OperationCancelledError` bei Cancel. Maximale Reaktionszeit ist damit ein
    Sub-Tile-LaMa-Call (typisch ~1.7 s); der Pool-Wrapper in :mod:`backend.api.jobs` konvertiert
    die Exception in einen ``CancelledEvent``-Frame.

    :param canvas: ``uint8``-Array ``(H, W, 3)`` RGB. ``H`` und ``W``
        müssen Vielfache von :data:`TILE_PX` und <= :data:`MAX_CANVAS_PX`
        sein.
    :param mask: ``uint8``-Array ``(H, W)``. ``255`` = füllen, ``0`` =
        unverändert. Werte zwischen 0 und 255 werden von
        :func:`fill_with_lama` an die LaMa-Inferenz durchgereicht (LaMa
        behandelt alles ``> 0`` als Maske).
    :param pipeline: :class:`LamaSession`-konformer Handle, vom Aufrufer
        injiziert. Dieses Modul lädt keine Pipeline.
    :param cancel_token: Optionaler :class:`threading.Event`-Token. Wenn
        gesetzt wirft die Funktion vor der nächsten Sub-Tile-Iteration
        eine :class:`OperationCancelledError`.
    :returns: ``uint8``-Array gleicher Shape wie ``canvas`` mit
        gefüllten Maskenbereichen.
    :raises OffsetError: bei Verletzung des Shape-/dtype-/Vielfaches-
        Vertrags.
    :raises OperationCancelledError: wenn ``cancel_token`` zwischen zwei
        Sub-Tile-Iterationen gesetzt wird.
    """
    _validate_canvas_and_mask(canvas, mask)
    out = canvas.copy()
    h, w = canvas.shape[:2]
    n_tiles = (h // TILE_PX) * (w // TILE_PX)
    n_active = 0
    for r0 in range(0, h, TILE_PX):
        for c0 in range(0, w, TILE_PX):
            if cancel_token is not None and cancel_token.is_set():
                raise OperationCancelledError(f"lama_canvas abgebrochen nach {n_active} Sub-Tiles")
            tile_mask = mask[r0 : r0 + TILE_PX, c0 : c0 + TILE_PX]
            if not tile_mask.any():
                continue
            n_active += 1
            tile_canvas = canvas[r0 : r0 + TILE_PX, c0 : c0 + TILE_PX]
            filled = fill_with_lama(tile_canvas, tile_mask, pipeline=pipeline)
            out[r0 : r0 + TILE_PX, c0 : c0 + TILE_PX] = filled
    logger.debug("lama_canvas: %d tiles, %d non-empty", n_tiles, n_active)
    return out


def _validate_canvas_and_mask(canvas: np.ndarray, mask: np.ndarray) -> None:
    """Shape-/dtype-/Vielfaches-Validierung gemäß :func:`fill_canvas_with_lama`-Vertrag.

    Wirft :class:`backend.core.seamless_offset.OffsetError` — derselbe Typ wie bei
    :func:`backend.core.seamless_offset._validate_seam_mask`, damit der API-Layer den Fehler
    einheitlich auf ``400 /errors/invalid-request`` mappen kann.
    """
    if not isinstance(canvas, np.ndarray):
        raise OffsetError(f"canvas muss numpy.ndarray sein, war {type(canvas).__name__}")
    if canvas.ndim != 3 or canvas.shape[2] != 3:
        raise OffsetError(f"canvas muss Shape (H, W, 3) haben, war {canvas.shape}")
    if canvas.dtype != np.uint8:
        raise OffsetError(f"canvas muss dtype uint8 haben, war {canvas.dtype}")

    if not isinstance(mask, np.ndarray):
        raise OffsetError(f"mask muss numpy.ndarray sein, war {type(mask).__name__}")
    if mask.ndim != 2:
        raise OffsetError(f"mask muss Shape (H, W) haben, war {mask.shape}")
    if mask.dtype != np.uint8:
        raise OffsetError(f"mask muss dtype uint8 haben, war {mask.dtype}")

    if canvas.shape[:2] != mask.shape:
        raise OffsetError(
            f"canvas.shape[:2]={canvas.shape[:2]} stimmt nicht mit mask.shape={mask.shape} überein"
        )

    h, w = mask.shape
    if h % TILE_PX != 0 or w % TILE_PX != 0:
        raise OffsetError(
            f"Canvas-Shape ({h}, {w}) muss in beiden Achsen Vielfaches von {TILE_PX} sein."
        )
    if h > MAX_CANVAS_PX or w > MAX_CANVAS_PX:
        raise OffsetError(
            f"Canvas-Shape ({h}, {w}) überschreitet "
            f"{MAX_CANVAS_PX}px-Limit ({MAX_CANVAS_PX // TILE_PX}x{TILE_PX})."
        )
    if h < TILE_PX or w < TILE_PX:
        raise OffsetError(
            f"Canvas-Shape ({h}, {w}) ist kleiner als die LaMa-Tile-Größe ({TILE_PX}x{TILE_PX})."
        )
