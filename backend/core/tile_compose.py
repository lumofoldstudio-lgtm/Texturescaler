"""Kacheln-Modus: Grid-Komposition + Naht-LaMa-Orchestrator.

Pure-Function-Modul, das aus einer A x B-Eingangskachel und einer
Layout-Liste (:class:`CellSpec`) ein Komposit zusammensetzt und die
inneren Naht-Linien per Naht-zentriertem LaMa-Inpainting füllt.

Pipeline (Orchestrator :func:`compose_tiles`):

1. Komposit aus per-Zellen-Transformen der Eingangskachel zusammensetzen
   (:func:`compose_grid`). Reine Pixel-Kopier-Operation, kein Resampling.
2. Innere Naht-Maske ableiten (:func:`derive_inner_seam_mask`). Vertikale
   und horizontale Streifen an den Zellen-Grenzen, Breite ``seam_width_px``.
3. Reflection-Padding um :data:`PAD_PX` (= ``BOX_SIZE // 2`` = 256 px)
   ringsum, damit jede naht-zentrierte 512x512-Box auch direkt am
   Komposit-Rand vollständig im Canvas liegt. Maske wird Zero-gepadded.
4. Naht-zentrierte Box-Plazierung
   (:func:`backend.core.seam_overlap.plan_boxes`): pro Kreuzungspunkt
   eine Box, pro Naht-Segment mehrere Boxen im Abstand 384 px
   (25% Überlapp). LaMa sieht die Naht-Linie in der Box-Mitte mit
   maximalem beidseitigem Kontext.
5. :func:`backend.core.seam_overlap.fill_via_seam_overlap` iteriert
   über die Boxen, akkumuliert LaMa-Outputs mit Tukey-Fenster-
   Gewichtung — keine harten Sub-Tile-Grenzen im gefüllten Komposit.
6. Zurück-Crop auf Original-Komposit-Maß (Padding wird entfernt).
7. Bei ``soft_edge=True``: Alpha-Blend mit weichgezeichneter Maske (cv2.GaussianBlur), damit die
   Naht-Ränder weich auslaufen statt mit hartem Schwellwert in die LaMa-Pixel umzuschalten.

Schicht-Vertrag:

* **Pure Core-Funktionen.** Kein File-IO, kein FastAPI-Import, kein
  Logger-Setup (nur :func:`logging.getLogger`).
* **Pipeline-Handle kommt von außen** (:class:`LamaSession`-Protocol).
  Dieses Modul lädt keine Modelle.
* **Fehlertyp ist :class:`OffsetError`** (aus :mod:`backend.core.seamless_offset`),
  damit der API-Layer alle Core-Fehlerquellen einheitlich auf
  ``400 /errors/invalid-request`` mappen kann — analog zu
  :mod:`backend.core.lama_canvas`.

Bis hierher ging der LaMa-Lauf über :func:`backend.core.lama_canvas.fill_canvas_with_lama` (starre
512-Sub-Tile-Zerlegung) mit einem ``SEAM_SHIFT_PX=256``-Pad-Hack, der innere Nähte von den
Sub-Tile-Grenzen schob. Bei ``tile_w_px=512`` rettete der Shift die vertikale Naht, die horizontale
Naht zeigte aber weiter diskontinuierliche Sprünge an Sub-Tile-Grenzen (Diag-Ratio 5-43x lokales
Median). Lösung: kein Sub-Tile-Schema mehr —
naht-zentrierte Boxen + Tukey-Overlap-Blending.
"""

from __future__ import annotations

import logging
import math
import threading
from typing import NamedTuple

import cv2
import numpy as np

from backend.core.lama_canvas import TILE_PX
from backend.core.lama_filler import LamaSession
from backend.core.quilting import seed_for_tile
from backend.core.rotation_fill import _quilt_fill_canonical, _quilt_patch_params
from backend.core.seam_overlap import BOX_SIZE, BoxPlan, fill_via_seam_overlap, plan_boxes
from backend.core.seamless_offset import OffsetError

logger = logging.getLogger(__name__)


MAX_COMPOSITE_PX: int = 8 * TILE_PX
"""Obergrenze für die Komposit-Achse vor dem LaMa-Lauf (= 4096 px).

Spiegelt die Frontend-Bound aus :data:`src/lib/tilesTypes.ts`
``TILES_MAX_COMPOSITE_PX``. Das gepaddete Canvas, das an
:func:`backend.core.seam_overlap.fill_via_seam_overlap` geht, ist um
:data:`PAD_PX` (256 px) auf jeder Seite größer — also bis zu
4608 px je Achse. Die Box-Plazierung hat keine Vielfaches-von-512-
Anforderung, deshalb gibt es keinen Round-up-Aufschlag mehr."""


PAD_PX: int = BOX_SIZE // 2
"""Reflection-Pad in Pixeln, das ringsum vor dem LaMa-Lauf eingefügt wird.

``BOX_SIZE // 2 = 256``. Garantiert, dass eine Naht-zentrierte 512x512-
Box auch dann vollständig im Canvas liegt, wenn die Naht direkt am
Komposit-Rand sitzt (Top/Left=0 oder Bottom/Right=composite_size). Im
Padding-Bereich liefert die Reflexion Kontext, damit LaMa nicht in
Konstant-Schwarz hineinmalen muss."""


_CELL_SEAM_DILATE_PX: int = 2
"""Saum-Dilatation (px) der Per-Zellen-Void-Maske in die Inhaltsseite.

Der ``INTER_LANCZOS4``-Warp in :func:`_apply_cell_transform` dunkelt am
Void-Rand 1-2 px ab (Anti-Aliasing in den schwarzen ``BORDER_CONSTANT``-Void
hinein); die ``INTER_NEAREST``-Void-Maske markiert diese Pixel nicht. Eine
kleine Dilatation lässt die Quilting-Füllung den dunklen Saum mitüberdecken,
statt ihn als Linie stehen zu lassen (analog ``prep._MIRROR_SEAM_DILATE_PX``)."""


_CELL_FILL_MARGIN_RESERVE_PX: int = 4
"""Reserve-Rand (px) auf den analytisch nötigen Spiegel-Pad-Margin.

Fängt ``INTER_NEAREST``-Rundung + die Saum-Dilatation ab, damit alle
zurückgedrehten Void-Pixel im gepaddeten kanonischen Frame liegen (sonst
samplet der Vorwärts-Warp dort ``BORDER_CONSTANT=0`` → schwarzer Rest-Void)."""


_CELL_IDENTITY_EPS: float = 1e-6
"""Toleranz für die Identitäts-Erkennung von ``zoom``/``fine_angle_deg``.

``zoom``/``fine_angle_deg`` reisen als Float durch JSON und Frontend-Mathe (z. B.
Prozent-Division). Ein „unveränderter" Wert kommt dadurch als ``0.9999999998`` statt ``1.0`` an.
Ein exakter ``!= 1.0``-Vergleich würde so eine optisch unberührte Zelle fälschlich durch den
``warpAffine``-Resampling-Pfad schicken → nicht mehr bit-identisch, bricht
Golden-Hashes/Determinismus. Differenzen unter dieser Toleranz sind sub-pixel-unsichtbar und gelten
daher als Identität (reiner Kopier-Pfad)."""


def _cell_is_identity(cell: CellSpec) -> bool:
    """True, wenn ``zoom``/``fine_angle_deg`` innerhalb der Toleranz Identität sind.

    Toleranz-basiert statt exaktem ``== 1.0``/``== 0.0``, siehe
    :data:`_CELL_IDENTITY_EPS`."""
    return (
        abs(cell.zoom - 1.0) <= _CELL_IDENTITY_EPS
        and abs(cell.fine_angle_deg) <= _CELL_IDENTITY_EPS
    )


class CellSpec(NamedTuple):
    """Per-Zellen-Transform im Grid (Core-Variante von ``CellTransform``).

    NamedTuple statt Pydantic, weil Core-Schicht keine Pydantic-Modelle enthält. Die API-Schicht
    spiegelt diesen Vertrag in :class:`backend.api.schemas.tiles.CellTransform`.

    Transformations-Reihenfolge: **rot90 -> flip_x -> flip_y -> (fine_angle_deg + zoom)**. ``zoom``
    skaliert den Zell-Inhalt **zentriert** im festen Slot; ``fine_angle_deg`` dreht ihn fein (+-10
    Grad) um dieselbe Zellmitte. Beide werden in **einer** Affin-Matrix
    ``cv2.getRotationMatrix2D(center, fine_angle_deg, zoom)`` zusammengefasst. Identität (``zoom
    ~= 1.0 AND fine_angle_deg ~= 0.0``, Default — toleranzbasiert, siehe :func:`_cell_is_identity`)
    nimmt den bit-identischen Kopier-Pfad ohne Resampling.
    """

    row: int
    col: int
    rot90: int = 0
    flip_x: bool = False
    flip_y: bool = False
    zoom: float = 1.0
    fine_angle_deg: float = 0.0


def compose_grid(
    tile: np.ndarray,
    layout: list[CellSpec],
    *,
    base_seed: int = 0,
    fill_voids: bool = True,
    baked: dict[tuple[int, int], np.ndarray] | None = None,
) -> np.ndarray:
    """Setzt das Komposit aus per-Zellen-Transformen der Eingangskachel zusammen.

    Cell-Transform per :func:`cv2.rotate` + :func:`cv2.flip` in der Reihenfolge **rot90 -> flip_x
    -> flip_y**, gefolgt von der gemeinsamen Zoom-/Fein-Winkel-Affin-Matrix. Identitäts-Zellen
    (``zoom == 1.0 AND fine_angle_deg == 0.0``) bleiben reine Pixel-Kopie ohne Resampling.

    Per-Zellen-Void-Behandlung (drei Fälle):

    * Zelle hat ein vorab gebackenes Raster in ``baked`` → das Raster wird
      direkt platziert (kein Transform, keine Füllung). So konsumiert der
      Compose-Pfad die Ausgabe des expliziten „Ecken füllen"-Schritts
      (:func:`render_cell` / ``POST /tiles-cell-fill``).
    * Identitäts-Zelle: reine Kopie, kein Void.

    :param tile: ``uint8``-Array ``(H_tile, W_tile, 3)`` RGB.
    :param layout: Nicht-leere Liste von :class:`CellSpec`. ``(row, col)``-
        Indizes müssen eindeutig sein. Das Komposit hat Maße
        ``(N_rows * H_tile, N_cols * W_tile)`` mit
        ``N_rows = max(row) + 1`` und ``N_cols = max(col) + 1``.
    :param base_seed: Basis-Seed für den Per-Zellen-Quilting-Void-Füller. Der Seed pro Zelle wird
        über :func:`backend.core.quilting.seed_for_tile` ``(base_seed, col, row)`` abgeleitet —
        gleiches Grid + gleicher Seed = bit-identisches Komposit. Bei ``fill_voids=False``
        ungenutzt. Wenn ``False``, bleiben deren Voids schwarz (das Backen ist expliziter
        Per-Zellen-Schritt). :param baked: Optionales Mapping ``(row, col) -> Raster`` vorab
        gebackener Zell-Raster (``uint8``-Array Slot-Shape). Für enthaltene Zellen wird das Raster
        platziert statt neu transformiert/gefuellt. ``None`` = keine gebackenen Zellen. :returns:
        ``uint8``-Array ``(N_rows * H_tile, N_cols * W_tile, 3)``. Slots ohne zugewiesene Zelle
        bleiben schwarz (Zero-Init). :raises OffsetError: bei leerer Layout-Liste, doppelten
        ``(row, col)``, Shape-/dtype-Verstoss, einem gebackenen Raster mit falscher Slot-Shape,
        oder wenn eine ``rot90 in {1, 3}``-Zelle bei nicht-quadratischer Kachel den Slot sprengt.
    """
    _validate_tile(tile)
    if not layout:
        raise OffsetError("layout darf nicht leer sein.")

    seen: set[tuple[int, int]] = set()
    for cell in layout:
        key = (cell.row, cell.col)
        if key in seen:
            raise OffsetError(f"layout enthält doppelte Zelle (row={cell.row}, col={cell.col}).")
        seen.add(key)
        if not 0 <= cell.rot90 <= 3:
            raise OffsetError(
                f"cell.rot90={cell.rot90} außerhalb [0, 3] (row={cell.row}, col={cell.col})."
            )

    h_tile, w_tile = tile.shape[:2]
    n_rows = max(c.row for c in layout) + 1
    n_cols = max(c.col for c in layout) + 1
    out = np.zeros((n_rows * h_tile, n_cols * w_tile, 3), dtype=np.uint8)

    for cell in layout:
        key = (cell.row, cell.col)
        if baked is not None and key in baked:
            transformed = baked[key]
            if transformed.shape != (h_tile, w_tile, 3) or transformed.dtype != np.uint8:
                raise OffsetError(
                    f"Gebackenes Raster (row={cell.row}, col={cell.col}) hat Shape "
                    f"{transformed.shape}/{transformed.dtype}, erwartet "
                    f"({h_tile}, {w_tile}, 3)/uint8."
                )
        else:
            transformed = _apply_cell_transform(
                tile, cell, base_seed=base_seed, fill_voids=fill_voids
            )
            if transformed.shape[:2] != (h_tile, w_tile):
                raise OffsetError(
                    f"Zell-Transform (row={cell.row}, col={cell.col}, rot90={cell.rot90}) "
                    f"erzeugt Shape {transformed.shape[:2]}, aber Slot-Maß ist "
                    f"({h_tile}, {w_tile}). Bei nicht-quadratischen Kacheln sind nur "
                    f"rot90 in (0, 2) zulässig."
                )
        r0 = cell.row * h_tile
        c0 = cell.col * w_tile
        out[r0 : r0 + h_tile, c0 : c0 + w_tile] = transformed

    return out


def derive_inner_seam_mask(
    composite_shape: tuple[int, int],
    tile_h_px: int,
    tile_w_px: int,
    seam_width_px: int,
    *,
    soft_edge: bool = False,
) -> np.ndarray:
    """Erzeugt eine ``uint8``-Maske über den inneren Naht-Linien.

    Vertikale Streifen an Spalten ``x = c * tile_w_px`` für
    ``c in [1, N-1]``, horizontale Streifen an Reihen
    ``y = r * tile_h_px`` für ``r in [1, M-1]``. Streifenbreite =
    ``seam_width_px``, zentriert um die Naht-Linie.

    Äußere Komposit-Ränder bekommen **keine** Maske — das Komposit
    hat keine Aussenkanten, die genäht werden müssten (CSS-
    ``background-repeat`` im Frontend übernimmt das Außen-Tiling).

    :param composite_shape: ``(H, W)`` des Komposits.
    :param tile_h_px: Höhe der Eingangskachel in Pixeln.
    :param tile_w_px: Breite der Eingangskachel in Pixeln.
    :param seam_width_px: Streifenbreite.
    :param soft_edge: Wenn ``True``, ``cv2.GaussianBlur`` mit
        ``sigma = seam_width_px / 4`` auf die binäre Maske —
        Output ist ``uint8`` mit Werten 0..255. Wenn ``False``, ist
        der Output strikt 0 oder 255.
    :returns: ``uint8``-Array ``(H, W)``.
    :raises OffsetError: wenn ``composite_shape`` keine Vielfachen von
        ``tile_h_px`` bzw. ``tile_w_px`` ist, oder Maß-Werte unsinnig.
    """
    h, w = composite_shape
    if h <= 0 or w <= 0:
        raise OffsetError(f"composite_shape={composite_shape} muss positiv sein.")
    if tile_h_px <= 0 or tile_w_px <= 0:
        raise OffsetError(f"tile_h_px={tile_h_px} und tile_w_px={tile_w_px} müssen positiv sein.")
    if seam_width_px <= 0:
        raise OffsetError(f"seam_width_px={seam_width_px} muss positiv sein.")
    if h % tile_h_px != 0 or w % tile_w_px != 0:
        raise OffsetError(
            f"composite_shape={composite_shape} muss Vielfaches von "
            f"({tile_h_px}, {tile_w_px}) sein."
        )

    n_rows = h // tile_h_px
    n_cols = w // tile_w_px
    mask = np.zeros((h, w), dtype=np.uint8)

    half = seam_width_px // 2
    other_half = seam_width_px - half

    for c in range(1, n_cols):
        x = c * tile_w_px
        x0 = max(0, x - half)
        x1 = min(w, x + other_half)
        mask[:, x0:x1] = 255

    for r in range(1, n_rows):
        y = r * tile_h_px
        y0 = max(0, y - half)
        y1 = min(h, y + other_half)
        mask[y0:y1, :] = 255

    if soft_edge:
        sigma = seam_width_px / 4.0
        # Kernel-Größe: ungerade, ca. 6*sigma. cv2.GaussianBlur akzeptiert
        # ksize=0,0 mit aus sigma abgeleitetem Kernel — robuster als
        # selbst zu rechnen.
        mask = cv2.GaussianBlur(mask, (0, 0), sigmaX=sigma, sigmaY=sigma)

    return mask


def compose_tiles(
    tile: np.ndarray,
    layout: list[CellSpec],
    *,
    seam_width_px: int,
    soft_edge: bool,
    pipeline: LamaSession,
    base_seed: int = 0,
    cancel_token: threading.Event | None = None,
    fill_voids: bool = True,
    baked: dict[tuple[int, int], np.ndarray] | None = None,
) -> np.ndarray:
    """Orchestrator für die Kacheln-Pipeline.

    Schritte: :func:`compose_grid` -> :func:`fill_seams` (= Naht-Maske,
    Padding, Box-Plan, LaMa-Overlap-Fill, Crop, optional Soft-Edge-Blend).

    :param tile: ``uint8``-Array ``(H_tile, W_tile, 3)``.
    :param layout: Liste von :class:`CellSpec`, siehe :func:`compose_grid`.
    :param seam_width_px: Streifenbreite der Naht-Maske.
    :param soft_edge: Wenn ``True``, Alpha-Blend mit gausstisch
        weichgezeichneter Maske nach dem LaMa-Lauf.
    :param pipeline: :class:`LamaSession`-Handle, vom Aufrufer injiziert.
    :param base_seed: Basis-Seed für den Per-Zellen-Quilting-Void-Füller
        An :func:`compose_grid` durchgereicht. Identitäts-Grids nutzen ihn nicht.
    :param cancel_token: Optionaler :class:`threading.Event`. Wird an :func:`fill_via_seam_overlap`
        durchgereicht (Reaktionszeit ein Box-Inferenz-Call). :param fill_voids: An
        :func:`compose_grid` durchgereicht. Der Compose-Pfad nutzt ``False`` — ungebackene
        Nicht-Identitäts-Zellen behalten ihre schwarzen Voids, die Füllung ist ein expliziter
        Per-Zellen-Schritt. :param baked: An :func:`compose_grid` durchgereichtes Mapping vorab
        gebackener Zell-Raster. :returns: ``uint8``-Array ``(N_rows * H_tile, N_cols * W_tile, 3)``
        — das gefüllte Komposit. :raises OffsetError: bei Vertragsbruch (auch wenn das Komposit
        :data:`MAX_COMPOSITE_PX` überschreiten würde). :raises OperationCancelledError: bei
        gesetztem ``cancel_token``.
    """
    _validate_tile(tile)
    if not layout:
        raise OffsetError("layout darf nicht leer sein.")

    h_tile, w_tile = tile.shape[:2]
    n_rows = max(c.row for c in layout) + 1
    n_cols = max(c.col for c in layout) + 1
    h_comp = n_rows * h_tile
    w_comp = n_cols * w_tile

    if h_comp > MAX_COMPOSITE_PX or w_comp > MAX_COMPOSITE_PX:
        # Frontend sperrt Add-Pfeile, aber direkter API-Aufruf oder Race-Condition könnten das
        # Limit erreichen.
        raise OffsetError(
            f"Komposit-Shape ({h_comp}, {w_comp}) überschreitet {MAX_COMPOSITE_PX}-px-Limit."
        )

    composite = compose_grid(tile, layout, base_seed=base_seed, fill_voids=fill_voids, baked=baked)

    return fill_seams(
        composite,
        tile_h_px=h_tile,
        tile_w_px=w_tile,
        seam_width_px=seam_width_px,
        soft_edge=soft_edge,
        pipeline=pipeline,
        cancel_token=cancel_token,
    )


def fill_seams(
    composite: np.ndarray,
    *,
    tile_h_px: int,
    tile_w_px: int,
    seam_width_px: int,
    soft_edge: bool,
    pipeline: LamaSession,
    cancel_token: threading.Event | None = None,
) -> np.ndarray:
    """Naht-Stufe der Kacheln-Pipeline: füllt die inneren Naht-Linien per LaMa.

    Aus :func:`compose_tiles` herausgelöst, damit Komposition und Naht-Inpainting unabhängig
    aufrufbar sind — die 3-Stufen-Pipeline *drehen/zoomen -> Ecken füllen -> Nähte komponieren*
    trennt das Backen der Per-Zellen-Voids (eigener Endpoint) vom Nähen. Diese Funktion **füllt
    keine Zell-Voids**; sie näht nur die Grenzen zwischen den Slots. Das Verhalten ist
    bit-identisch zur fruheren Inline-Variante in :func:`compose_tiles` (Tests bleiben grün).

    Schritte: :func:`derive_inner_seam_mask` -> :data:`PAD_PX`-Reflection-
    Padding ringsum -> Naht-Box-Plan (:func:`backend.core.seam_overlap.plan_boxes`)
    -> :func:`backend.core.seam_overlap.fill_via_seam_overlap` -> Zurück-Crop
    -> optional Alpha-Blend mit Soft-Edge-Maske.

    :param composite: ``uint8``-Array ``(M*tile_h_px, N*tile_w_px, 3)`` —
        das zusammengesetzte (ggf. schon gebackene) Komposit aus
        :func:`compose_grid`. Die Achsen müssen Vielfache der Tile-Maße sein.
    :param tile_h_px: Höhe der Eingangskachel in Pixeln.
    :param tile_w_px: Breite der Eingangskachel in Pixeln.
    :param seam_width_px: Streifenbreite der Naht-Maske.
    :param soft_edge: Wenn ``True``, Alpha-Blend mit gausstisch
        weichgezeichneter Maske nach dem LaMa-Lauf.
    :param pipeline: :class:`LamaSession`-Handle, vom Aufrufer injiziert.
    :param cancel_token: Optionaler :class:`threading.Event`, an
        :func:`fill_via_seam_overlap` durchgereicht.
    :returns: ``uint8``-Array gleicher Shape wie ``composite`` — das
        naht-gefuellte Komposit. Bei 1x1-Grid (keine inneren Nähte) wird
        ``composite`` unverändert zurückgegeben.
    :raises OffsetError: wenn ``composite`` kein Vielfaches der Tile-Maße ist.
    """
    h_comp, w_comp = composite.shape[:2]
    if h_comp % tile_h_px != 0 or w_comp % tile_w_px != 0:
        raise OffsetError(
            f"composite-Shape ({h_comp}, {w_comp}) muss Vielfaches von "
            f"({tile_h_px}, {tile_w_px}) sein."
        )
    n_rows = h_comp // tile_h_px
    n_cols = w_comp // tile_w_px

    hard_mask = derive_inner_seam_mask(
        composite.shape[:2], tile_h_px, tile_w_px, seam_width_px, soft_edge=False
    )
    soft_mask = (
        derive_inner_seam_mask(
            composite.shape[:2], tile_h_px, tile_w_px, seam_width_px, soft_edge=True
        )
        if soft_edge
        else None
    )

    # Bei 1x1-Grid gibt es keine inneren Nähte — plan_boxes liefert eine
    # leere Liste, und fill_via_seam_overlap hätte keine Iteration. Wir
    # kurzschließen, damit wir das Canvas-min-Size-Constraint von
    # fill_via_seam_overlap (>= BOX_SIZE) bei kleinen 1x1-Kacheln
    # nicht verletzen.
    if n_rows == 1 and n_cols == 1:
        return composite

    canvas = cv2.copyMakeBorder(composite, PAD_PX, PAD_PX, PAD_PX, PAD_PX, cv2.BORDER_REFLECT_101)
    canvas_mask = cv2.copyMakeBorder(
        hard_mask, PAD_PX, PAD_PX, PAD_PX, PAD_PX, cv2.BORDER_CONSTANT, value=0
    )

    composite_boxes = plan_boxes(h_comp, w_comp, tile_h_px, tile_w_px, n_rows, n_cols)
    canvas_boxes = [
        BoxPlan(box.yc + PAD_PX, box.xc + PAD_PX, box.blend_axis, box.edge_sides)
        for box in composite_boxes
    ]

    filled_canvas = fill_via_seam_overlap(
        canvas,
        canvas_mask,
        canvas_boxes,
        pipeline=pipeline,
        cancel_token=cancel_token,
    )

    filled = filled_canvas[PAD_PX : PAD_PX + h_comp, PAD_PX : PAD_PX + w_comp]

    if soft_edge and soft_mask is not None:
        out = _alpha_blend(filled, composite, soft_mask)
    else:
        out = filled

    return out


def render_cell(tile: np.ndarray, cell: CellSpec, *, base_seed: int = 0) -> np.ndarray:
    """Rendert **eine** Zelle inkl. Quilting-Void-Füllung.

    Identitäts-Zellen (``zoom == 1.0 AND fine_angle_deg == 0.0``) nehmen den bit-identischen
    Kopier-Pfad ohne Resampling — das gebackene Raster ist dann die reine rot90/flip-Kopie.

    Das gerenderte Raster hat die Slot-Maße der (transformierten)
    Eingangskachel. Bei nicht-quadratischer Kachel sind nur ``rot90 in {0, 2}``
    sinnvoll; ``rot90 in {1, 3}`` tauscht die Achsen (Aufrufer-Verantwortung,
    analog :func:`compose_grid`).

    :param tile: ``uint8``-Array ``(H_tile, W_tile, 3)`` RGB.
    :param cell: :class:`CellSpec` der zu rendernden Zelle (``row``/``col``
        bestimmen die Seed-Ableitung).
    :param base_seed: Basis-Seed. Gleicher Seed + gleiche Zelle = bit-identisches Raster wie der
        entsprechende Slot in :func:`compose_grid`. :returns: ``uint8``-Array (contiguous) der
        gerenderten Zelle. :raises OffsetError: bei Shape-/dtype-Verstoss der Eingangskachel oder
        ``rot90`` außerhalb ``[0, 3]``.
    """
    _validate_tile(tile)
    if not 0 <= cell.rot90 <= 3:
        raise OffsetError(f"cell.rot90={cell.rot90} außerhalb [0, 3].")
    return _apply_cell_transform(tile, cell, base_seed=base_seed)


# --- Hilfsfunktionen --------------------------------------------------------


def _validate_tile(tile: np.ndarray) -> None:
    """Shape-/dtype-Validierung für die Eingangskachel."""
    if not isinstance(tile, np.ndarray):
        raise OffsetError(f"tile muss numpy.ndarray sein, war {type(tile).__name__}.")
    if tile.ndim != 3 or tile.shape[2] != 3:
        raise OffsetError(f"tile muss Shape (H, W, 3) haben, war {tile.shape}.")
    if tile.dtype != np.uint8:
        raise OffsetError(f"tile muss dtype uint8 haben, war {tile.dtype}.")


def _apply_cell_transform(
    tile: np.ndarray, cell: CellSpec, *, base_seed: int, fill_voids: bool = True
) -> np.ndarray:
    """Wendet ``rot90 -> flip_x -> flip_y -> (fine_angle_deg + zoom)`` an.

    Ruft der Compose-Pfad mit ``fill_voids=False`` — dann bleibt der Roh-Warp mit schwarzem
    ``BORDER_CONSTANT``-Void stehen (das „Ecken füllen"-Backen ist ein expliziter
    Per-Zellen-Schritt geworden, siehe :func:`render_cell`/``POST /tiles-cell-fill``).
    """
    t = tile
    if cell.rot90 == 1:
        t = cv2.rotate(t, cv2.ROTATE_90_CLOCKWISE)
    elif cell.rot90 == 2:
        t = cv2.rotate(t, cv2.ROTATE_180)
    elif cell.rot90 == 3:
        t = cv2.rotate(t, cv2.ROTATE_90_COUNTERCLOCKWISE)
    if cell.flip_x:
        t = cv2.flip(t, 1)
    if cell.flip_y:
        t = cv2.flip(t, 0)
    if not _cell_is_identity(cell):
        if cell.zoom <= 0.0:
            raise OffsetError(
                f"cell.zoom={cell.zoom} muss > 0 sein (row={cell.row}, col={cell.col})."
            )
        h, w = t.shape[:2]
        center = ((w - 1) / 2.0, (h - 1) / 2.0)
        matrix = cv2.getRotationMatrix2D(center, cell.fine_angle_deg, cell.zoom)
        source = np.ascontiguousarray(t)
        warped = cv2.warpAffine(
            source,
            matrix,
            (w, h),
            flags=cv2.INTER_LANCZOS4,
            borderMode=cv2.BORDER_CONSTANT,
            borderValue=(0, 0, 0),
        )
        if fill_voids:
            cell_seed = seed_for_tile(base_seed, cell.col, cell.row)
            t = _fill_cell_voids(warped, source, matrix, seed=cell_seed)
        else:
            t = warped
    return np.ascontiguousarray(t)


def _cell_fill_margin(h: int, w: int, matrix: np.ndarray) -> int:
    """Spiegel-Pad-Rand M (px) für den Per-Zellen-Quilting-Void-Füller.

    Die Zell-Voids liegen im Output-Frame dort, wo der Vorwärts-Warp ``matrix`` keinen gültigen
    Tile-Pixel abdeckt. In die **kanonische** (ungewarpte) Lage zurückgedreht (über
    ``matrix^-1``) landen diese Voids **außerhalb** des Tile-Rechtecks — wie weit, bestimmt M. Die
    vier Output-Eckpunkte (= Zell-Slot ``[0,w] x [0,h]``) werden per inverser Matrix
    zurückgemappt; M ist der maximale Überstand ihrer Bounding-Box über das Tile-Rechteck (plus
    Saum-Dilatation + Reserve). Weil ``matrix`` affin ist, liegen die Extrema an den Ecken — der
    Wert ist eine obere Schranke für **jeden** Void-Pixel (deckt Dreh-Dreiecke **und**
    Zoom-Rand-Ring gemeinsam ab).

    Geklemmt auf ``[0, min(h,w)-1]`` — ``BORDER_REFLECT_101`` spiegelt
    höchstens ``dim-1`` px (für den Zoom-Bereich [0.5, 4.0] x +-10 Grad bleibt
    der nötige Margin stets darunter: Rauszoomen auf 0.5 braucht ~ ``w/2``).
    """
    inv = cv2.invertAffineTransform(matrix)
    corners = np.array([[0.0, 0.0], [w, 0.0], [0.0, h], [w, h]], dtype=np.float64)
    mapped = corners @ inv[:, :2].T + inv[:, 2]
    xs, ys = mapped[:, 0], mapped[:, 1]
    over = max(-xs.min(), xs.max() - w, -ys.min(), ys.max() - h, 0.0)
    margin = int(math.ceil(over)) + _CELL_SEAM_DILATE_PX + _CELL_FILL_MARGIN_RESERVE_PX
    return max(0, min(margin, min(h, w) - 1))


def _cell_void_mask(matrix: np.ndarray, h: int, w: int) -> np.ndarray:
    """Generische Per-Zellen-Void-Maske im Output-Frame.

    Ein weisses Plane wird mit **derselben** ``matrix`` gewarpt wie der
    Zell-Inhalt (``INTER_NEAREST``, ``BORDER_CONSTANT=0``); wo das Ergebnis 0
    ist, liegt der Void → ``255``. Eine kleine ``_CELL_SEAM_DILATE_PX``-
    Dilatation in die Inhaltsseite frisst den ``INTER_LANCZOS4``-Anti-Aliasing-
    Saum mit. Deckt Dreh-Dreiecke **und** Zoom-Rand-Ring in **einer** Maske ab.

    Returns:
        ``uint8``-Array ``(h, w)`` in ``{0, 255}``.
    """
    plane = np.full((h, w), 255, dtype=np.uint8)
    warped_plane = cv2.warpAffine(
        plane,
        matrix,
        (w, h),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    void_out = np.zeros((h, w), dtype=np.uint8)
    void_out[warped_plane == 0] = 255
    ksize = 2 * _CELL_SEAM_DILATE_PX + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (ksize, ksize))
    return cv2.dilate(void_out, kernel, iterations=1)


def _cell_padded_matrix(matrix: np.ndarray, m: int) -> np.ndarray:
    """Matrix vom GEPADDETEN kanonischen Frame in den Output-Frame.

    Tile-Pixel ``(x, y)`` liegt bei ``(x+m, y+m)`` im gepaddeten Frame, soll
    aber weiterhin auf ``matrix*(x, y)`` abgebildet werden → die Translation
    wird um die Pad-Verschiebung korrigiert (linearer Teil unverändert).
    """
    matrix_pad = matrix.copy()
    matrix_pad[:, 2] = matrix[:, 2] - matrix[:, :2] @ np.array([m, m], dtype=np.float64)
    return matrix_pad


def _cell_quilt_canonical(
    source: np.ndarray,
    matrix: np.ndarray,
    void_out: np.ndarray,
    *,
    seed: int,
) -> tuple[np.ndarray, np.ndarray, int, np.ndarray]:
    """cv2-stabiles Quilting-Komposit im kanonischen (gepaddeten) Frame.

    Enthält **keinen** ``INTER_LANCZOS4``-Vorwaerts-Warp — nur ``matchTemplate``
    + Min-Cut-DP + Hard-Copy (via
    :func:`backend.core.rotation_fill._quilt_fill_canonical`). Damit ist dieses
    Komposit golden-hash-faehig (analog dem prep-Quilting-Golden), während der
    nachgelagerte Vorwärts-Warp in :func:`_fill_cell_voids` der bekannten
    Lanczos-Versions-Drift unterliegt.

    Schritte: ``source`` spiegel-padden (M = :func:`_cell_fill_margin`) → die
    Output-Void-Maske über die an die Pad-Verschiebung angepasste inverse
    Matrix in die kanonische Lage zurückdrehen (achsen-parallele Keil-Bänder
    entlang der vier S0-Kanten) → mit echten Patches aus dem scharfen Original
    füllen.

    Args:
        source: scharfer ungewarpter Tile-Inhalt ``(h, w, 3)`` uint8.
        matrix: ``2x3``-Vorwaerts-Warp-Matrix (``getRotationMatrix2D``).
        void_out: Output-Frame-Void-Maske aus :func:`_cell_void_mask`.
        seed: Zell-Seed (vom Aufrufer über ``seed_for_tile`` abgeleitet).

    Returns:
        ``(composite, matrix_pad, m, won)`` — gepaddetes Komposit
        ``(h+2M, w+2M, 3)`` (echtes S0 + Quilting, per Min-Cut verzahnt), die
        gepaddete Vorwärts-Matrix, der Margin M und die **Min-Cut-gewonnene**
        bool-Maske ``won`` ``(h+2M, w+2M)`` (Void + in S0 reichender
        Naht-Streifen). Letztere steuert das Kompositing in
        :func:`_fill_cell_voids`, damit die weiche Naht erhalten bleibt.
    """
    h, w = source.shape[:2]
    m = _cell_fill_margin(h, w, matrix)
    padded = cv2.copyMakeBorder(source, m, m, m, m, borderType=cv2.BORDER_REFLECT_101)
    matrix_pad = _cell_padded_matrix(matrix, m)
    inv_pad = cv2.invertAffineTransform(matrix_pad)
    void_canonical = cv2.warpAffine(
        void_out,
        inv_pad,
        (w + 2 * m, h + 2 * m),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    patch_px, overlap_px = _quilt_patch_params(h, w)
    won = np.zeros((h + 2 * m, w + 2 * m), dtype=bool)
    composite = _quilt_fill_canonical(
        padded,
        void_canonical,
        np.ascontiguousarray(source),
        margin=m,
        orig_h=h,
        orig_w=w,
        patch_px=patch_px,
        overlap_px=overlap_px,
        seed=seed,
        filled_out=won,
    )
    return composite, matrix_pad, m, won


def _fill_cell_voids(
    transformed: np.ndarray,
    source: np.ndarray,
    matrix: np.ndarray,
    *,
    seed: int,
) -> np.ndarray:
    """Füllt die Zoom-/Dreh-Voids einer Zelle per Image-Quilting.

    ``transformed`` ist das per ``matrix`` gewarpte ``source`` (Tile nach rot90/flip) mit schwarzen
    ``BORDER_CONSTANT=0``-Voids. ``source`` ist der scharfe ungewarpte Tile-Inhalt — Patch-Quelle
    **und** kanonischer Frame-Inhalt. Die Canonical-Fill-Maschinerie
    (:func:`backend.core.rotation_fill._quilt_fill_canonical`) wird unverändert wiederverwendet;
    nur die Maskenquelle ist neu (generischer Warp statt Rotations-Geometrie):

    1. Generische Void-Maske im Output-Frame (:func:`_cell_void_mask`).
    2. cv2-stabiles Quilting-Komposit im kanonischen Frame
       (:func:`_cell_quilt_canonical`), inkl. der Min-Cut-gewonnenen Maske.
    3. Komposit **und** die gewonnene Maske per gepaddeter Matrix vorwärts in
       den Output-Frame warpen (``INTER_LANCZOS4`` bzw. ``INTER_NEAREST``).
    4. In Void- **und** Naht-Pixeln (Void-Maske ∪ gewonnene Region) den gefüllten Inhalt setzen;
       nur die echten, vom Min-Cut nicht berührten S0-Warp-Pixel bleiben bit-identisch. Früher
       (vor diesem Fix) wurde nur die Void-Maske kopiert — das ersetzte die weiche Min-Cut-Naht
       durch eine harte Maskenkante und liess die innere Dreieckskante sichtbar werden.

    Args:
        transformed: gewarpter Tile ``(h, w, 3)`` uint8 mit schwarzen Voids.
        source: scharfer ungewarpter Tile-Inhalt ``(h, w, 3)`` uint8.
        matrix: ``2x3``-Vorwaerts-Warp-Matrix (``getRotationMatrix2D``).
        seed: Zell-Seed (vom Aufrufer über ``seed_for_tile`` abgeleitet).

    Returns:
        ``uint8``-Array ``(h, w, 3)`` (contiguous) mit gefüllten Voids.
    """
    h, w = source.shape[:2]
    void_out = _cell_void_mask(matrix, h, w)
    if not bool((void_out == 255).any()):
        # Reiner Reinzoom ohne Drehung deckt den Slot voll ab → kein Void.
        return np.ascontiguousarray(transformed)

    composite, matrix_pad, _m, won = _cell_quilt_canonical(source, matrix, void_out, seed=seed)
    filled_out = cv2.warpAffine(
        composite,
        matrix_pad,
        (w, h),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    # Die Min-Cut-gewonnene Maske mit DERSELBEN gepaddeten Matrix in den
    # Output-Frame warpen (INTER_NEAREST → binär). Sie deckt Void **und** den
    # in S0 reichenden Naht-Streifen ab.
    won_out = cv2.warpAffine(
        won.astype(np.uint8),
        matrix_pad,
        (w, h),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )

    # In Void-UND Naht-Pixeln den gefüllten Inhalt setzen, sodass die weiche Min-Cut-Naht erhalten
    # bleibt. Nur echte, unberührte S0-Warp-Pixel bleiben bit-identisch.
    out = transformed.copy()
    region = (void_out == 255) | (won_out != 0)
    out[region] = filled_out[region]
    return np.ascontiguousarray(out)


def _alpha_blend(filled: np.ndarray, composite: np.ndarray, soft_mask: np.ndarray) -> np.ndarray:
    """Alpha-Blend: ``soft_mask`` als per-Pixel-Alpha-Kanal.

    ``out = (filled * alpha + composite * (255 - alpha) + 127) // 255``. Integer-Mathematik mit
    Rundungs-Offset; kein float-Roundtrip nötig.
    """
    alpha = soft_mask.astype(np.uint16)[..., None]
    inv_alpha = np.uint16(255) - alpha
    blended = (
        filled.astype(np.uint16) * alpha + composite.astype(np.uint16) * inv_alpha + 127
    ) // 255
    return blended.astype(np.uint8)
