"""Kacheln-Q-Modus: Grid-Komposition + Naht-Quilting-Orchestrator.

Pure-Function-Modul, das aus einer A x B-Eingangskachel und einer Layout-
Liste (:class:`backend.core.tile_compose.CellSpec`) ein Komposit
zusammensetzt und die inneren Naht-Linien per
:func:`backend.core.quilting_filler.fill_with_quilting` glättet —
**ohne LaMa-Modell**, vollständig offline.

Schwester zu :mod:`backend.core.tile_compose`. Beide Module teilen sich die Grid-Komposition und
die Naht-Masken-Ableitung; nur die Naht-Füll-Strategie unterscheidet sich:

* :mod:`backend.core.tile_compose` ruft :func:`fill_canvas_with_lama`
  (Sub-Tile-Wise-LaMa-Inpainting). Braucht ein ONNX-Modell-Handle.
* Dieses Modul ruft :func:`fill_with_quilting` (Naht-Streifen-Quilting
  mit Min-Cut). Braucht nur die Eingangskachel als Patch-Quelle.

Pipeline (Orchestrator :func:`compose_tiles_q`):

1. Komposit aus per-Zellen-Transformen der Eingangskachel zusammensetzen
   (:func:`backend.core.tile_compose.compose_grid` — reuse, kein Duplikat).
2. Innere Naht-Maske ableiten
   (:func:`backend.core.tile_compose.derive_inner_seam_mask` — reuse).
3. :func:`backend.core.quilting_filler.fill_with_quilting` auf dem Komposit. Die Funktion blendet
   ihr Resultat per Maske an die alten Komposit-Pixel zurück.

**Keine** Padding-/Crop-Phase wie: Quilting kennt keine harte 512-Sub-Tile-Grenze. **Kein**
Soft-Edge-Alpha-Blend: Quilting macht den Min-Cut-Übergang an Patch-Grenzen selbst.

Schicht-Vertrag:

* **Reine Core-Funktion.** Kein File-IO, kein FastAPI-Import.
* **Source-Kachel + Patch-Parameter kommen von außen.** Dieses Modul
  lädt keine Modelle und keine Bilder.
* **Fehlertyp ist :class:`QuiltError`** für Quilting-Vertragsbrüche,
  :class:`OffsetError` für Komposit-Layout-Verstöße (gleiche
  Konvention wie :mod:`backend.core.tile_compose`).
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from backend.core.quilting import QuiltError
from backend.core.quilting_filler import fill_with_quilting
from backend.core.seamless_offset import OffsetError
from backend.core.tile_compose import (
    CellSpec,
    compose_grid,
    derive_inner_seam_mask,
)

logger = logging.getLogger(__name__)


MAX_COMPOSITE_PX: int = 4096
"""Obergrenze für die Komposit-Achse.

Spiegelt :data:`backend.core.tile_compose.MAX_COMPOSITE_PX`. Quilting braucht zwar nicht das
Sub-Tile-Vielfaches, aber beide Kachel-Modi sollen dasselbe Limit haben."""


def compose_tiles_q(
    tile: np.ndarray,
    layout: list[CellSpec],
    *,
    seam_width_px: int,
    patch_px: int,
    overlap_px: int,
    tolerance: float = 0.1,
    num_candidates: int = 50,
    seed: int = 0,
    baked: dict[tuple[int, int], np.ndarray] | None = None,
    cancel_token: threading.Event | None = None,
) -> np.ndarray:
    """Orchestrator für die Kacheln-Q-Pipeline.

    Schritte: :func:`compose_grid` -> :func:`derive_inner_seam_mask` ->
    :func:`fill_with_quilting`. Kein Padding, kein Alpha-Blend (siehe
    Modul-Header).

    ``baked`` reicht vorab gebackene Per-Zellen-Raster (aus ``POST /tiles-q-cell-fill``) an
    :func:`compose_grid` durch: enthaltene Zellen werden direkt platziert statt neu
    transformiert/gefuellt — das Pendant zur „Ecken füllen"-Stufe der KI-Seite.

    :param tile: ``uint8``-Array ``(H_tile, W_tile, 3)`` RGB.
    :param layout: Liste von :class:`CellSpec`, siehe
        :func:`backend.core.tile_compose.compose_grid`.
    :param seam_width_px: Mask-Breite. Definiert das Sichtbarkeits-Fenster des Quilting-Outputs.
        :param patch_px: Quilting-Patch-Kantenlänge. Muss Constraint erfüllen (``<=
        min(tile.shape[:2]) // 2``). :param overlap_px: Patch-Überlappung. ``< patch_px // 2``.
        :param tolerance: L2-Toleranz für das Patch-Sampling. :param num_candidates: Hard-Cap für
        die akzeptable Patch-Menge. :param seed: Basis-Seed (deterministisch). :param cancel_token:
        Optionales :class:`threading.Event`. :returns: ``uint8``-Array ``(N_rows * H_tile, N_cols *
        W_tile, 3)`` — das gefüllte Komposit. :raises OffsetError: bei Komposit-Layout-Verstoss
        oder Limit-Überschreitung. :raises QuiltError: bei Quilting-Vertragsbruch. :raises
        OperationCancelledError: bei gesetztem ``cancel_token``.
    """
    if not layout:
        raise OffsetError("layout darf nicht leer sein.")
    if tile.ndim != 3 or tile.shape[2] != 3 or tile.dtype != np.uint8:
        raise OffsetError(
            f"tile muss uint8 (H, W, 3) sein, war shape={tile.shape} dtype={tile.dtype}."
        )

    h_tile, w_tile = tile.shape[:2]
    n_rows = max(c.row for c in layout) + 1
    n_cols = max(c.col for c in layout) + 1
    h_comp = n_rows * h_tile
    w_comp = n_cols * w_tile

    if h_comp > MAX_COMPOSITE_PX or w_comp > MAX_COMPOSITE_PX:
        raise OffsetError(
            f"Komposit-Shape ({h_comp}, {w_comp}) überschreitet {MAX_COMPOSITE_PX}-px-Limit."
        )

    # Eigene Doppel-Prüfung hier wäre redundant.

    # ``fill_voids=False`` (KI-Parität, vgl. :func:`backend.api.routes.tiles.run_tiles_compose`):
    # gedrehte/gezoomte Zellen behalten ihre schwarzen Voids im Komposit. Das Füllen der
    # Per-Zellen-Voids ist ein expliziter Schritt („Ecken füllen", ``POST /tiles-q-cell-fill``).
    # Identitäts-Zellen (Default) sind davon unberührt — reine Pixel-Kopie ohne Void.
    composite = compose_grid(tile, layout, fill_voids=False, baked=baked)

    # Bei 1x1-Grid gibt es keine inneren Nähte — wir können den
    # Quilting-Lauf komplett überspringen.
    if n_rows == 1 and n_cols == 1:
        return composite

    mask = derive_inner_seam_mask(
        composite.shape[:2], h_tile, w_tile, seam_width_px, soft_edge=False
    )

    try:
        out = fill_with_quilting(
            composite,
            mask,
            source_tile=tile,
            tile_h_px=h_tile,
            tile_w_px=w_tile,
            patch_px=patch_px,
            overlap_px=overlap_px,
            tolerance=tolerance,
            num_candidates=num_candidates,
            seed=seed,
            cancel_token=cancel_token,
        )
    except QuiltError:
        # Quilting-Vertragsbruch wandert unverändert nach oben; die API-
        # Schicht mappt QuiltError und OffsetError beide auf 400.
        raise

    return out


__all__ = [
    "MAX_COMPOSITE_PX",
    "compose_tiles_q",
]
