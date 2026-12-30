"""Quilting-basiertes Naht-Filler-Modul für den Kacheln-Q-Modus.

Pure-Function-Modul, das die inneren Naht-Linien eines Tile-Komposits per
Image-Quilting (Efros & Freeman 2001) überblendet — vollständig offline,
ohne ONNX-Modell.

Schwester zu :mod:`backend.core.lama_canvas`, aber algorithmisch fundamental anders:

* :func:`backend.core.lama_canvas.fill_canvas_with_lama` zerlegt das Canvas
  in 512x512-Sub-Tiles und ruft pro Sub-Tile ein LaMa-Inpainting auf, das
  die maskierten Pixel halluziniert.
* :func:`fill_with_quilting` (dieses Modul) iteriert über die einzelnen
  Naht-Streifen (vertikal an Tile-Spalten-Grenzen, horizontal an Reihen-
  Grenzen), wählt aus der Eingangs-Sample-Kachel passende Patches per
  L2-Match gegen den Streifen-Rand und blendet sie mit Min-Cut-Seam ein.

Algorithmus-Details Wichtige Bausteine kommen aus :mod:`backend.core.quilting` (privat, aber im
selben Paket bewusst referenziert, damit der Min-Cut-DP-Code nicht dupliziert wird):

* :class:`backend.core.quilting.PatchMatcher` — L2-Distance-Map per
  ``cv2.matchTemplate``.
* :func:`backend.core.quilting._select_patch` — Tolerance-Sampling.
* :func:`backend.core.quilting._min_cut_vertical` /
  :func:`backend.core.quilting._min_cut_horizontal` — DP-Min-Cut.
* :func:`backend.core.quilting.seed_for_tile` — plattformstabile Seed-
  Ableitung pro Streifen-Position.

Schicht-Vertrag:

* **Reine Core-Funktion.** Kein File-IO, kein FastAPI-/HTTP-Import, kein
  Logger-Setup.
* **Quelle wird als Parameter durchgereicht.** Dieses Modul lädt keine
  Bilder. Der Aufrufer (:mod:`backend.core.tile_compose_q`) gibt
  ``source_tile`` als ``np.ndarray`` mit (tile_h_px, tile_w_px, 3) durch.
* **Fehlertyp ist :class:`QuiltError`** (aus
  :mod:`backend.core.quilting`), damit der API-Layer alle Quilting-
  Fehlerquellen einheitlich auf ``400`` mappen kann — analog zur
  ``OffsetError``-Konvention im LaMa-Pfad.
"""

from __future__ import annotations

import logging
import threading

import numpy as np

from backend.core import OperationCancelledError
from backend.core.quilting import (
    PatchMatcher,
    QuiltError,
    _min_cut_horizontal,
    _min_cut_vertical,
    _select_patch,
    seed_for_tile,
)

logger = logging.getLogger(__name__)


DEFAULT_NUM_CANDIDATES: int = 50
"""Hard-Cap auf die Patch-Kandidaten pro L2-Match.

Spiegelt den Default in :func:`backend.core.quilting.quilt`. Determinismus-/ Speicher-Schutz; nicht
im API-Schema exponiert."""


DEFAULT_TOLERANCE: float = 0.1
"""Default-Toleranz für das Patch-Sampling.

Man kann im UI-Slider später feinjustieren, wenn das Resultat zu gleichförmig wirkt. Identisch zu
:func:`quilt`-Default."""


def fill_with_quilting(
    canvas: np.ndarray,
    mask: np.ndarray,
    *,
    source_tile: np.ndarray,
    tile_h_px: int,
    tile_w_px: int,
    patch_px: int,
    overlap_px: int,
    tolerance: float = DEFAULT_TOLERANCE,
    num_candidates: int = DEFAULT_NUM_CANDIDATES,
    seed: int = 0,
    cancel_token: threading.Event | None = None,
) -> np.ndarray:
    """Füllt die maskierten Pixel im Tile-Komposit per Image-Quilting.

    Iteriert über vertikale Naht-Linien (an ``x = c * tile_w_px`` für
    ``c in [1, n_cols-1]``) und horizontale Naht-Linien (an
    ``y = r * tile_h_px`` für ``r in [1, n_rows-1]``). Pro Linie:

    1. **Streifen-Region:** ``patch_px``-breiter Streifen, zentriert auf
       der Linie. Bei vertikaler Naht reicht der Streifen ``patch_px // 2``
       in die linke und rechte Nachbar-Zelle hinein.
    2. **Patches Top-Down (vertikal) / Left-Right (horizontal):** pro
       Position wird per :class:`PatchMatcher` gegen den linken UND
       rechten Streifen-Rand (vertikale Naht) bzw. oberen UND unteren
       Rand (horizontale Naht) gematcht. Ein vorheriger Patch im selben
       Streifen liefert zusätzlich Top-Overlap (bzw. Left-Overlap).
    3. **Min-Cut auf allen aktiven Seiten:** :func:`_min_cut_vertical` /
       :func:`_min_cut_horizontal` auf jedem Overlap-Streifen, alle per
       logischem AND verknüpft (Eck-Konvention aus
       :func:`backend.core.quilting._apply_min_cut`).
    4. **Min-Cut-erhaltendes Clipping:** nach Quilting wird das Resultat per ``mask ODER
       Min-Cut-gewonnener Region`` an die alten ``canvas``-Pixel zurückgeblendet. Die gewonnene
       Region ``won`` umfasst **alle** Pixel, die der Min-Cut dem neuen Patch zugeschlagen hat —
       also auch die weiche Verzahnung an den Patch-Rändern (``patch_px // 2`` außerhalb der
       Naht-Linie). Früher clippte nur die schmale ``mask`` (``seam_width_px``); das warf die
       Min-Cut-Verzahnung weg und ersetzte **eine** Naht durch **zwei** harte Maskenkanten — die
       sichtbaren Kacheln-Kanten. Die Korrektur übernimmt die ``void ∪ won``-Logik des
       Per-Zellen-Void-Füllers (:func:`backend.core.tile_compose._fill_cell_voids`). Pixel
       außerhalb von ``mask ∪ won`` bleiben bit-identisch zum Input.

    **Reihenfolge:** erst alle vertikalen Streifen, dann alle horizontalen.
    Begründung: vertikale Patches platzieren Pixel in der Kreuzungs-
    Region, die der horizontale Lauf als Kontext für seinen L2-Match
    nutzt. Pin der Reihenfolge ihrer Determinismus wegen.

    :param canvas: ``uint8``-Array ``(H, W, 3)`` — das Tile-Komposit mit sichtbaren Naht-Linien.
        Wird NICHT in-place modifiziert; eine Kopie wird intern angelegt. :param mask:
        ``uint8``-Array ``(H, W)`` — Naht-Maske. Pixel mit Wert ``> 0`` bekommen den
        Quilting-Output, Pixel mit ``0`` behalten die ``canvas``-Werte. :param source_tile:
        ``uint8``-Array ``(tile_h_px, tile_w_px, 3)`` — die Eingangskachel, aus der Patches gezogen
        werden. Muss exakt die Maße ``(tile_h_px, tile_w_px)`` haben (Vertrag, nicht geprüfte
        Annahme). :param tile_h_px: Höhe einer Tile-Zelle in Pixeln. :param tile_w_px: Breite
        einer Tile-Zelle in Pixeln. :param patch_px: Quilting-Patch-Kantenlänge. Muss ``2 *
        overlap_px < patch_px <= min(tile_h_px, tile_w_px) // 2`` erfüllen. :param overlap_px:
        Patch-Überlappungsbreite. Muss ``> 0`` sein und ``< patch_px // 2`` (sonst kann der
        Min-Cut keinen sinnvollen Spielraum finden). :param tolerance: L2-Toleranz für
        ``_select_patch``. Identisch zu :func:`quilt`-Vertrag. :param num_candidates: Hard-Cap auf
        die akzeptable Patch-Menge. :param seed: Basis-Seed. Pro Naht-Linie wird per
        :func:`seed_for_tile(seed, c, r)` ein unabhängiger Sub-Seed gezogen (vertikal: ``r=0``;
        horizontal: ``c=0``). :param cancel_token: Optionales :class:`threading.Event`. Wird vor
        jedem Patch-Set geprüft. :returns: ``uint8``-Array gleicher Shape wie ``canvas``. :raises
        QuiltError: bei Vertragsbruch (Shape/dtype, Constraint). :raises OperationCancelledError:
        bei gesetztem ``cancel_token``.
    """
    _validate_inputs(canvas, mask, source_tile, tile_h_px, tile_w_px, patch_px, overlap_px)

    h, w = canvas.shape[:2]
    n_rows = h // tile_h_px
    n_cols = w // tile_w_px

    out = canvas.copy()
    # Min-Cut-gewonnene Region über alle Patches akkumuliert. True wo ein Patch-Pixel den Min-Cut
    # gewann — steuert das Clipping, damit die weiche Verzahnung nicht von der schmalen Naht-Maske
    # weggeschnitten wird. Analog ``won`` in :func:`backend.core.tile_compose._fill_cell_voids`.
    won = np.zeros((h, w), dtype=bool)

    matcher = PatchMatcher(source_tile)

    # --- Vertikale Naht-Streifen ---------------------------------------------
    half_patch = patch_px // 2
    for c in range(1, n_cols):
        if cancel_token is not None and cancel_token.is_set():
            raise OperationCancelledError(f"Quilting-Filler abgebrochen vor vertikaler Naht c={c}.")

        x_seam = c * tile_w_px
        strip_x0 = x_seam - half_patch
        cy_positions = _strip_positions(h, patch_px, overlap_px)
        rng = np.random.default_rng(seed_for_tile(seed, c, 0))

        for j, cy in enumerate(cy_positions):
            if cancel_token is not None and cancel_token.is_set():
                raise OperationCancelledError(
                    f"Quilting-Filler abgebrochen vor Patch (vertical c={c}, j={j})."
                )
            _place_quilt_patch(
                out=out,
                won=won,
                source_tile=source_tile,
                matcher=matcher,
                cy=cy,
                cx=strip_x0,
                patch_px=patch_px,
                overlap_px=overlap_px,
                has_left=True,
                has_right=True,
                has_top=j > 0,
                has_bottom=False,
                tolerance=tolerance,
                num_candidates=num_candidates,
                rng=rng,
            )

    # --- Horizontale Naht-Streifen -------------------------------------------
    for r in range(1, n_rows):
        if cancel_token is not None and cancel_token.is_set():
            raise OperationCancelledError(
                f"Quilting-Filler abgebrochen vor horizontaler Naht r={r}."
            )

        y_seam = r * tile_h_px
        strip_y0 = y_seam - half_patch
        cx_positions = _strip_positions(w, patch_px, overlap_px)
        rng = np.random.default_rng(seed_for_tile(seed, 0, r))

        for i, cx in enumerate(cx_positions):
            if cancel_token is not None and cancel_token.is_set():
                raise OperationCancelledError(
                    f"Quilting-Filler abgebrochen vor Patch (horizontal r={r}, i={i})."
                )
            _place_quilt_patch(
                out=out,
                won=won,
                source_tile=source_tile,
                matcher=matcher,
                cy=strip_y0,
                cx=cx,
                patch_px=patch_px,
                overlap_px=overlap_px,
                has_left=i > 0,
                has_right=False,
                has_top=True,
                has_bottom=True,
                tolerance=tolerance,
                num_candidates=num_candidates,
                rng=rng,
            )

    # Min-Cut-erhaltendes Clipping ------------ Quilting-Output gewinnt in der Naht-Maske UND in
    # jeder Min-Cut-gewonnenen Region. Letztere trägt die weiche Patch-Rand-Verzahnung, die die
    # schmale Naht-Maske sonst wegschneiden würde (zwei harte Maskenkanten statt einer weichen
    # Naht). Außen bleibt canvas bit-identisch.
    keep_new = (mask > 0) | won
    result = np.where(keep_new[..., None], out, canvas)
    return result.astype(np.uint8)


# --- Hilfsfunktionen --------------------------------------------------------


def _validate_inputs(
    canvas: np.ndarray,
    mask: np.ndarray,
    source_tile: np.ndarray,
    tile_h_px: int,
    tile_w_px: int,
    patch_px: int,
    overlap_px: int,
) -> None:
    """Shape-/dtype-/Constraint-Prüfung. Wirft :class:`QuiltError` bei Verstoss."""
    if not isinstance(canvas, np.ndarray) or canvas.dtype != np.uint8:
        raise QuiltError(
            f"canvas muss uint8-ndarray sein, war {type(canvas).__name__} dtype="
            f"{getattr(canvas, 'dtype', '?')}."
        )
    if canvas.ndim != 3 or canvas.shape[2] != 3:
        raise QuiltError(f"canvas muss Shape (H, W, 3) haben, war {canvas.shape}.")
    if not isinstance(mask, np.ndarray) or mask.dtype != np.uint8:
        raise QuiltError(
            f"mask muss uint8-ndarray sein, war {type(mask).__name__} dtype="
            f"{getattr(mask, 'dtype', '?')}."
        )
    if mask.shape != canvas.shape[:2]:
        raise QuiltError(f"mask-Shape {mask.shape} passt nicht zu canvas-Shape {canvas.shape[:2]}.")
    if not isinstance(source_tile, np.ndarray) or source_tile.dtype != np.uint8:
        raise QuiltError(
            f"source_tile muss uint8-ndarray sein, war {type(source_tile).__name__} dtype="
            f"{getattr(source_tile, 'dtype', '?')}."
        )
    if source_tile.shape != (tile_h_px, tile_w_px, 3):
        raise QuiltError(
            f"source_tile-Shape {source_tile.shape} passt nicht zu ({tile_h_px}, {tile_w_px}, 3)."
        )

    h, w = canvas.shape[:2]
    if h % tile_h_px != 0 or w % tile_w_px != 0:
        raise QuiltError(
            f"canvas-Shape ({h}, {w}) muss Vielfaches von ({tile_h_px}, {tile_w_px}) sein."
        )

    if overlap_px <= 0:
        raise QuiltError(f"overlap_px muss > 0 sein, war {overlap_px}.")
    if patch_px <= 2 * overlap_px:
        raise QuiltError(
            f"patch_px ({patch_px}) muss > 2 * overlap_px ({2 * overlap_px}) sein, "
            f"sonst können linker und rechter Min-Cut-Streifen kollidieren."
        )
    half_tile = min(tile_h_px, tile_w_px) // 2
    if patch_px > half_tile:
        raise QuiltError(
            f"patch_px ({patch_px}) überschreitet min(tile_h_px, tile_w_px) // 2 "
            f"({half_tile}); Naht-Streifen würde in übernächste Zelle ragen."
        )


def _strip_positions(axis_len: int, patch_px: int, overlap_px: int) -> list[int]:
    """Liefert die Patch-Startpositionen entlang einer Streifen-Achse.

    Regel: gleichmäßige Schritte ``patch_px - overlap_px``, der letzte
    Patch ist bottom/right-aligned auf ``axis_len - patch_px``. Wenn der
    letzte Schritt deutlich kürzer als ``step`` ausfällt, überlappt
    der letzte Patch mehr als ``overlap_px`` mit dem vorletzten — der
    Min-Cut funktioniert trotzdem, die L2-Match-Maske operiert auf den
    deklarierten ``overlap_px`` Pixeln (die obersten Patch-Zeilen).

    :param axis_len: Achsen-Länge (``h`` für vertikalen Streifen,
        ``w`` für horizontalen).
    :param patch_px: Patch-Kantenlänge.
    :param overlap_px: Patch-Überlappung.
    :returns: Liste von Startpositionen ``cy`` bzw. ``cx``. Mindestens
        ein Element. Aufsteigend sortiert. Letzter Eintrag ist immer
        ``axis_len - patch_px``.
    """
    if axis_len < patch_px:
        # Würde patch_px > axis_len bedeuten — vom Aufrufer ausgeschlossen (patch_px <=
        # min(tile_*)//2 und axis_len >= tile_*). Defensiv: einzelner Patch an Position 0, ragt
        # heraus wäre ein Code-Bug oben.
        return [0]

    step = patch_px - overlap_px
    positions: list[int] = []
    cy = 0
    end = axis_len - patch_px
    while cy < end:
        positions.append(cy)
        cy += step
    if not positions or positions[-1] != end:
        positions.append(end)
    return positions


def _place_quilt_patch(
    *,
    out: np.ndarray,
    won: np.ndarray,
    source_tile: np.ndarray,
    matcher: PatchMatcher,
    cy: int,
    cx: int,
    patch_px: int,
    overlap_px: int,
    has_left: bool,
    has_right: bool,
    has_top: bool,
    has_bottom: bool,
    tolerance: float,
    num_candidates: int,
    rng: np.random.Generator,
) -> None:
    """Wählt einen Patch aus ``source_tile`` und blendet ihn an ``(cy, cx)`` ein.

    ``has_*``-Flags geben an, welche Seiten Overlap-Match + Min-Cut
    bekommen. Wenn keine Seite Overlap hat, wird der Patch hart kopiert.

    ``won`` ist der Min-Cut-Akkumulator (Canvas-Shape, bool); die in diesem Patch gewonnenen Pixel
    werden per OR eingetragen.
    """
    # Region im Canvas, die als L2-Referenz dient (= vorhandene Pixel).
    ref = out[cy : cy + patch_px, cx : cx + patch_px].copy()

    # L2-Match-Maske: nur die deklarierten Overlap-Streifen tragen bei.
    if has_left or has_right or has_top or has_bottom:
        match_mask = np.zeros((patch_px, patch_px), dtype=np.uint8)
        if has_left:
            match_mask[:, :overlap_px] = 1
        if has_right:
            match_mask[:, -overlap_px:] = 1
        if has_top:
            match_mask[:overlap_px, :] = 1
        if has_bottom:
            match_mask[-overlap_px:, :] = 1
        distances = matcher.distances(ref, match_mask)
        sy, sx = _select_patch(distances, num_candidates, tolerance, rng)
    else:
        # Reine Zufalls-Wahl — kommt im Naht-Streifen-Use-Case nicht vor,
        # ist aber defensiv definiert.
        h_src, w_src = source_tile.shape[:2]
        sy = int(rng.integers(0, h_src - patch_px + 1))
        sx = int(rng.integers(0, w_src - patch_px + 1))

    patch = source_tile[sy : sy + patch_px, sx : sx + patch_px]
    _apply_strip_patch(
        out,
        patch,
        cy,
        cx,
        overlap_px,
        has_left=has_left,
        has_right=has_right,
        has_top=has_top,
        has_bottom=has_bottom,
        won=won,
    )


def _apply_strip_patch(
    canvas: np.ndarray,
    patch: np.ndarray,
    y: int,
    x: int,
    overlap_px: int,
    *,
    has_left: bool,
    has_right: bool,
    has_top: bool,
    has_bottom: bool,
    won: np.ndarray | None = None,
) -> None:
    """Platziert ``patch`` per Min-Cut in ``canvas``, mit bis zu vier Overlap-Seiten.

    Schwester zu :func:`backend.core.quilting._apply_min_cut`, aber
    erweitert um die rechte und untere Overlap-Seite. Alle aktiven Cuts
    werden per logischem AND verknüpft (Eck-Konvention wie im Original).

    :param canvas: Mutable Ziel-Array, ``uint8`` ``(H, W, 3)``.
    :param patch: ``uint8`` ``(patch_px, patch_px, 3)``.
    :param y: Ziel-Zeile (oben).
    :param x: Ziel-Spalte (links).
    :param overlap_px: Overlap-Breite pro Seite.
    :param has_left: Cut auf den ersten ``overlap_px`` Spalten.
    :param has_right: Cut auf den letzten ``overlap_px`` Spalten.
    :param has_top: Cut auf den ersten ``overlap_px`` Zeilen.
    :param has_bottom: Cut auf den letzten ``overlap_px`` Zeilen.
    :param won: Optionaler Min-Cut-Akkumulator (Canvas-Shape, bool). Wo der
        neue Patch gewinnt (bzw. bei Hard-Copy der volle Patch-Bereich), wird per OR ``True``
        eingetragen.
    """
    patch_px = patch.shape[0]
    if not (has_left or has_right or has_top or has_bottom):
        canvas[y : y + patch_px, x : x + patch_px] = patch
        if won is not None:
            won[y : y + patch_px, x : x + patch_px] = True
        return

    region = canvas[y : y + patch_px, x : x + patch_px]
    diff = region.astype(np.float32) - patch.astype(np.float32)
    err = np.einsum("ijk,ijk->ij", diff, diff)

    wins_new = np.ones((patch_px, patch_px), dtype=bool)

    if has_left:
        wins_new[:, :overlap_px] &= _min_cut_vertical(err[:, :overlap_px])
    if has_right:
        # Rechter Overlap: neuer Patch ist LINKS vom Cut. Wir spiegeln das
        # Error-Array horizontal, lassen den Standard-Vertical-Cut laufen
        # (der "neuer Patch rechts vom Cut" findet), und spiegeln zurück.
        right_err = err[:, -overlap_px:][:, ::-1]
        right_mask = _min_cut_vertical(right_err)[:, ::-1]
        wins_new[:, -overlap_px:] &= right_mask
    if has_top:
        wins_new[:overlap_px, :] &= _min_cut_horizontal(err[:overlap_px, :])
    if has_bottom:
        # Unterer Overlap: spiegele vertikal, Standard-Horizontal-Cut,
        # zurück spiegeln. Gleiche Logik wie rechter Overlap, andere Achse.
        bot_err = err[-overlap_px:, :][::-1, :]
        bot_mask = _min_cut_horizontal(bot_err)[::-1, :]
        wins_new[-overlap_px:, :] &= bot_mask

    np.copyto(
        canvas[y : y + patch_px, x : x + patch_px],
        patch,
        where=wins_new[..., None],
    )
    if won is not None:
        won[y : y + patch_px, x : x + patch_px] |= wins_new


def compute_n_patches_per_strip(axis_len: int, patch_px: int, overlap_px: int) -> int:
    """Anzahl Patches in einem Naht-Streifen entlang einer Achse.

    Public-Helfer, damit Tests und Diagnose-Scripts die Patch-Anzahl
    konsistent vorhersagen können ohne :func:`_strip_positions` zu
    referenzieren (Privat-Marker).
    """
    return len(_strip_positions(axis_len, patch_px, overlap_px))


# Compute n_rows als Re-Export wäre nützlich aber nicht zwingend —
# die Strip-Logik unterscheidet sich von der quilt()-Logik (kein
# step-aufgerundeter Canvas, sondern bottom-aligned letzter Patch).


__all__ = [
    "DEFAULT_NUM_CANDIDATES",
    "DEFAULT_TOLERANCE",
    "QuiltError",
    "compute_n_patches_per_strip",
    "fill_with_quilting",
]
