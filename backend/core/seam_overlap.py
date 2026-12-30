"""Naht-zentrierte Box-Planung + Overlap-Blending für LaMa-Inferenz (Hotfix).

Löst das Sub-Tile-Boundary-Problem aus :mod:`backend.core.lama_canvas.fill_canvas_with_lama`: dort
wird das Canvas in starre, nicht-ueberlappende 512x512-Sub-Tiles zerlegt; jeder Sub-Tile läuft
unabhängig durch LaMa. Wo eine Naht-Linie eine Sub-Tile-Grenze überquert, springt die Helligkeit
um 5-43x über dem lokalen Naht-Median.

Diese Modul-Strategie:

1. **Naht-zentrierte Plazierung.** Eine 512x512-Box wird so plaziert,
   dass die Naht-Linie *in der Box-Mitte* liegt — LaMa sieht maximalen
   beidseitigen Kontext.
2. **Crossings zuerst.** An jedem inneren Grid-Knoten (wo H- und V-Naht
   sich kreuzen) sitzt eine Box zentriert auf dem Kreuz. Damit ist das
   Plus-Muster komplett in einer einzigen Inferenz und NICHT an einer
   Box-Grenze.
3. **Naht-Segmente füllen.** Pro Naht-Segment zwischen Kreuzungen
   (oder Kreuzung↔Composite-Rand) werden Boxen mit Stride 384 platziert
   (25% Überlapp, 128 px). Im Überlapp werden die LaMa-Outputs per
   Tukey-Fenster gemischt — kein harter Boundary-Sprung mehr.

Was hier NICHT lebt: die Maske selbst, das Padding-Schema, der Crop-zu-
Tile-Pixel-Pipeline. Das alles bleibt bei :mod:`backend.core.tile_compose`.
Dieses Modul ist die Inferenz-Schicht "wo LaMa hingucken soll".

Schicht-Vertrag:

* **Pure Core.** Keine FastAPI-, HTTP-, File-IO-Imports. Pipeline kommt
  als :class:`LamaSession`-Protocol von außen.
* **Fehlertyp ist :class:`OffsetError`** — dieselbe API-Mapping-Konvention
  wie der Rest von ``backend.core``.

Algorithmus-Diskussion: Crossings + Naht-Streifen mit Stride 384. Bisheriges
``fill_canvas_with_lama`` bleibt im Repo (andere Aufrufer möglich), wird aber von
``compose_tiles`` nicht mehr gerufen.
"""

from __future__ import annotations

import logging
import math
import threading
from typing import Literal, NamedTuple

import numpy as np

from backend.core import OperationCancelledError
from backend.core.lama_filler import LamaSession
from backend.core.seamless_offset import OffsetError

logger = logging.getLogger(__name__)

BOX_SIZE: int = 512
"""Kantenlänge der LaMa-Boxen — Modell-Limit (Carve/LaMa-ONNX, fix).

Siehe :data:`backend.core.lama_canvas.TILE_PX` — selbe Quelle, selber Grund."""

DEFAULT_STRIDE: int = 384
"""Default-Abstand zwischen benachbarten Naht-Box-Mitten in Pixeln.

384 = BOX_SIZE * 0.75, also 25% Überlapp (128 px) zwischen Nachbar-Boxen. Im Überlapp summieren
sich die Tukey-Fenster zu ~konstantem Gesamtgewicht — die Output-Akkumulation wird per
Normalisierung in :func:`fill_via_seam_overlap` exakt entkoppelt."""

DEFAULT_FADE_PX: int = 64
"""Tukey-Fade-Breite in Pixeln (12.5% der Box-Breite).

Genauso gewählt, dass zwei Boxen mit Stride 384 sich exakt im 128-px-
Überlapp-Bereich treffen, wobei jede Box dort ihren Fade-out (64 px)
hat — sodass am inneren Plateau (384 px flat=1.0) das LaMa-Output mit
vollem Gewicht eingeht. Erlaubter Bereich: ``(0, BOX_SIZE // 2]``."""


BoxAxis = Literal["x", "y", "2d"]


EdgeSides = tuple[bool, bool, bool, bool]
"""(no_fade_left, no_fade_right, no_fade_top, no_fade_bottom).

Pro Box-Seite ein Flag: ``True`` heißt „Tukey-Fade auf dieser Seite weglassen,
Plateau bis ganz zum Box-Rand". Wird bei Boxen am Composit-Aussenrand benutzt,
damit die Naht-Pixel ganz am Rand mit voller Gewichtung gefüllt werden
(sonst fällt Tukey auf 0 und der Pixel wird ``accum / eps → 0`` → schwarz)."""


class BoxPlan(NamedTuple):
    """Eine einzelne 512x512-Box-Position in Komposit-Koordinaten.

    :param yc: Box-Mittelpunkt-y im Komposit-Frame (vor Padding).
    :param xc: Box-Mittelpunkt-x im Komposit-Frame (vor Padding).
    :param blend_axis: in welcher Achse das Tukey-Fenster fadet.
        ``"x"`` = nur in x faden (H-Naht-Boxen, Maske ist horizontaler Streifen);
        ``"y"`` = nur in y faden (V-Naht-Boxen);
        ``"2d"`` = in beiden Achsen faden (Kreuzungs-Boxen, überlappen
        potentiell mit 4 Naht-Boxen).
    :param edge_sides: pro Seite ein Flag ``no_fade`` — siehe :data:`EdgeSides`.
    """

    yc: int
    xc: int
    blend_axis: BoxAxis
    edge_sides: EdgeSides = (False, False, False, False)


# ---------------------------------------------------------------------------
# Phase 1+2+3: Box-Plan-Erzeugung (pure Geometrie)
# ---------------------------------------------------------------------------


def plan_boxes(
    composite_h: int,
    composite_w: int,
    tile_h: int,
    tile_w: int,
    rows: int,
    cols: int,
    *,
    box_size: int = BOX_SIZE,
    stride: int = DEFAULT_STRIDE,
) -> list[BoxPlan]:
    """Plant alle Box-Positionen über das gesamte Komposit.

    Algorithmus in drei Phasen:

    1. **Crossings.** Für jeden inneren Grid-Knoten
       ``(r * tile_h, c * tile_w)`` mit ``r in [1, rows)``, ``c in [1, cols)``
       eine Box zentriert. Bei 1xN-/Mx1-/1x1-Grids keine Crossings.
    2. **H-Naht-Segmente.** Pro horizontaler Naht-Linie ``r * tile_h``:
       die Linie wird durch Crossings (und die zwei Composite-Ränder)
       in Sub-Segmente unterteilt; pro Sub-Segment wird der Bereich
       berechnet, der **nicht** schon durch eine Crossing-Box abgedeckt
       ist, und mit Boxen im Abstand ``stride`` aufgefüllt.
    3. **V-Naht-Segmente.** Analog zu Phase 2, mit vertauschten Achsen.

    Pure Geometrie: kein Bild-Input, kein numpy-Array, nur ganzzahlige
    Pixel-Koordinaten. Damit isoliert testbar gegen Tabellenwerte.

    :param composite_h: Höhe des Komposits in Pixeln (= ``rows * tile_h``).
    :param composite_w: Breite des Komposits in Pixeln (= ``cols * tile_w``).
    :param tile_h: Höhe einer Eingangskachel in Pixeln.
    :param tile_w: Breite einer Eingangskachel in Pixeln.
    :param rows: Anzahl der Grid-Reihen.
    :param cols: Anzahl der Grid-Spalten.
    :param box_size: Box-Kantenlänge (Default :data:`BOX_SIZE` = 512).
    :param stride: Abstand zwischen Naht-Box-Mitten (Default
        :data:`DEFAULT_STRIDE` = 384, also 25% Überlapp).
    :returns: Liste von :class:`BoxPlan` in Reihenfolge Crossings →
        H-Nähte → V-Nähte. Reihenfolge ist deterministisch.
    :raises OffsetError: bei unsinnigen Eingaben (Negativ-Werte,
        Composite-Maß passt nicht zu ``rows * tile_h`` / ``cols * tile_w``,
        ``stride >= box_size``).
    """
    if rows < 1 or cols < 1:
        raise OffsetError(f"rows={rows}, cols={cols} müssen >= 1 sein.")
    if tile_h <= 0 or tile_w <= 0:
        raise OffsetError(f"tile_h={tile_h}, tile_w={tile_w} müssen positiv sein.")
    if composite_h != rows * tile_h or composite_w != cols * tile_w:
        raise OffsetError(
            f"composite_shape=({composite_h}, {composite_w}) passt nicht zu "
            f"rows*tile_h={rows * tile_h}, cols*tile_w={cols * tile_w}."
        )
    if box_size <= 0 or stride <= 0:
        raise OffsetError(f"box_size={box_size}, stride={stride} müssen positiv sein.")
    if stride >= box_size:
        raise OffsetError(f"stride={stride} muss < box_size={box_size} sein (sonst kein Überlapp).")

    half = box_size // 2
    boxes: list[BoxPlan] = []

    # --- Phase 1: Crossings --------------------------------------------------
    for r in range(1, rows):
        for c in range(1, cols):
            boxes.append(BoxPlan(r * tile_h, c * tile_w, "2d"))

    # Tukey-Plateau-Breite: zwei benachbarte Boxen mit Mittelpunkts-Abstand
    # <= ``plateau_width`` decken die Naht-Linie zwischen sich mit weight>0
    # ab. Bei größerem Abstand (typischer Fall: ``tile_w == box_size``,
    # Crossings berühren sich nur am einen Pixel) fadet Tukey auf 0 am
    # Berührungspunkt — die weight-Akkumulation liefert dort ~0, sodass
    # ``out = accum / max(weight, eps)`` auf 0 fällt → schwarze Pixel auf
    # der Naht. Wird zur Loch-Erkennung zwischen Crossings genutzt.
    plateau_width = box_size - 2 * DEFAULT_FADE_PX

    # --- Phase 2: H-Naht-Segmente --------------------------------------------
    for r in range(1, rows):
        y_naht = r * tile_h
        x_anchors = [0] + [c * tile_w for c in range(1, cols)] + [composite_w]
        is_crossing = [False] + [True] * (cols - 1) + [False]
        n_segments = len(x_anchors) - 1

        for i in range(n_segments):
            x_lo = x_anchors[i]
            x_hi = x_anchors[i + 1]
            is_left_edge_seg = i == 0
            is_right_edge_seg = i == n_segments - 1
            cover_lo = x_lo + (half if is_crossing[i] else 0)
            cover_hi = x_hi - (half if is_crossing[i + 1] else 0)
            if cover_hi <= cover_lo:
                # Inneres Sub-Segment zwischen zwei Crossings: pixel-mass-
                # mäßig decken die Crossings den Bereich, ABER Tukey fällt
                # am Berührungspunkt auf 0. Bei ``tile_w == box_size``
                # (Default 512) entsteht eine schmale, ``seam_width_px``-
                # lange schwarze Lücke auf der Naht. Midpoint-Box ergänzt.
                inter_dist = x_hi - x_lo
                if is_crossing[i] and is_crossing[i + 1] and inter_dist > plateau_width:
                    xc = (x_lo + x_hi) // 2
                    boxes.append(BoxPlan(y_naht, xc, "x"))
                continue
            cover_len = cover_hi - cover_lo
            n = max(1, math.ceil(cover_len / stride))
            for k in range(n):
                xc = cover_lo + int((k + 0.5) * cover_len / n)
                # Edge-Anpassung: linkeste/rechteste Box am Composit-
                # Aussenrand ins Composit ziehen + Tukey-Fade auf der
                # Aussenseite weglassen, damit Naht-Pixel an composite_x=0
                # bzw. composite_w-1 mit weight=1 statt weight=0 gefüllt
                # werden. Sonst landet das Naht-Pixel am Composit-Rand im
                # Tukey-Fade von Box bei ``cover_lo + cover_len/(2n)``, das
                # bei kleinen ``cover_len`` < ``box_size`` zu schwacher
                # Coverage führt.
                edge_left = k == 0 and is_left_edge_seg
                edge_right = k == n - 1 and is_right_edge_seg
                if edge_left and edge_right:
                    # Sonderfall cols=1: einzige H-Naht-Linie hat beide Edges
                    # → Box-Mitte in Composit-Mitte, beide Seiten ohne Fade.
                    xc = composite_w // 2
                elif edge_left:
                    xc = half
                elif edge_right:
                    xc = composite_w - half
                edge_sides: EdgeSides = (edge_left, edge_right, False, False)
                boxes.append(BoxPlan(y_naht, xc, "x", edge_sides))

    # --- Phase 3: V-Naht-Segmente (analog) -----------------------------------
    for c in range(1, cols):
        x_naht = c * tile_w
        y_anchors = [0] + [r * tile_h for r in range(1, rows)] + [composite_h]
        is_crossing = [False] + [True] * (rows - 1) + [False]
        n_segments = len(y_anchors) - 1

        for i in range(n_segments):
            y_lo = y_anchors[i]
            y_hi = y_anchors[i + 1]
            is_top_edge_seg = i == 0
            is_bottom_edge_seg = i == n_segments - 1
            cover_lo = y_lo + (half if is_crossing[i] else 0)
            cover_hi = y_hi - (half if is_crossing[i + 1] else 0)
            if cover_hi <= cover_lo:
                # Symmetrisch zu Phase 2: Midpoint-Box gegen Tukey-Loch
                # zwischen zwei Crossings entlang der V-Naht.
                inter_dist = y_hi - y_lo
                if is_crossing[i] and is_crossing[i + 1] and inter_dist > plateau_width:
                    yc = (y_lo + y_hi) // 2
                    boxes.append(BoxPlan(yc, x_naht, "y"))
                continue
            cover_len = cover_hi - cover_lo
            n = max(1, math.ceil(cover_len / stride))
            for k in range(n):
                yc = cover_lo + int((k + 0.5) * cover_len / n)
                edge_top = k == 0 and is_top_edge_seg
                edge_bottom = k == n - 1 and is_bottom_edge_seg
                if edge_top and edge_bottom:
                    yc = composite_h // 2
                elif edge_top:
                    yc = half
                elif edge_bottom:
                    yc = composite_h - half
                edge_sides = (False, False, edge_top, edge_bottom)
                boxes.append(BoxPlan(yc, x_naht, "y", edge_sides))

    return boxes


# ---------------------------------------------------------------------------
# Tukey-Fenster für Overlap-Blending
# ---------------------------------------------------------------------------


def _make_tukey_profile(
    box_size: int,
    fade_px: int,
    *,
    no_fade_lo: bool = False,
    no_fade_hi: bool = False,
) -> np.ndarray:
    """1D-Tukey-Profil: cosinus-Fade an beiden Enden, Plateau dazwischen.

    profile[0..fade_px) rampt von 0 nach 1 über Cosinus.
    profile[fade_px..box_size-fade_px) = 1.0 (flat top).
    profile[box_size-fade_px..box_size) rampt von 1 nach 0.

    Tukey statt reines Hann: der Plateau-Bereich verhindert, dass die
    LaMa-Naht-Pixel (in der Box-Mitte) im Output abgeschwächt werden —
    Hann würde sie linear mit dem Naht-Streifen-Position skalieren.

    :param no_fade_lo: wenn ``True``, ``profile[:fade_px] = 1.0`` statt der
        Cosinus-Rampe — Plateau bis ganz zum unteren Rand. Für Boxen, die
        auf der unteren Seite (Composit-Aussenrand) keinen weichen Übergang
        brauchen, weil dort eh kein Nachbar-Box-Overlap stattfindet.
    :param no_fade_hi: analog für die obere Seite.
    """
    if fade_px <= 0 or fade_px > box_size // 2:
        raise OffsetError(f"fade_px={fade_px} muss in (0, {box_size // 2}] liegen.")
    profile = np.ones(box_size, dtype=np.float32)
    # ramp[k] = (1 - cos(pi * k / (fade_px - 1))) / 2
    # ramp[0] = 0, ramp[fade_px - 1] = 1
    if fade_px == 1:
        ramp = np.array([1.0], dtype=np.float32)
    else:
        ramp = (1.0 - np.cos(np.linspace(0.0, np.pi, fade_px, dtype=np.float32))) / 2.0
    if not no_fade_lo:
        profile[:fade_px] = ramp
    if not no_fade_hi:
        profile[box_size - fade_px : box_size] = ramp[::-1]
    return profile


def _make_blend_window(
    box_size: int,
    blend_axis: BoxAxis,
    edge_sides: EdgeSides = (False, False, False, False),
    fade_px: int = DEFAULT_FADE_PX,
) -> np.ndarray:
    """2D-Tukey-Fenster für eine Box, Achsen- und Edge-abhaengig.

    :param blend_axis: ``"x"`` → faden nur in x (Spalten-Richtung), y
        bekommt 1.0 überall; ``"y"`` analog; ``"2d"`` → faden in beiden,
        Produkt der 1D-Profile.
    :param edge_sides: ``(no_fade_left, no_fade_right, no_fade_top,
        no_fade_bottom)`` — pro Seite ein Flag, das den Tukey-Fade dort
        weglässt (Plateau bis zum Box-Rand). Default = symmetrisch.
    :returns: ``float32``-Array Shape ``(box_size, box_size)``.
    """
    no_fade_left, no_fade_right, no_fade_top, no_fade_bottom = edge_sides
    profile_x = _make_tukey_profile(
        box_size, fade_px, no_fade_lo=no_fade_left, no_fade_hi=no_fade_right
    )
    profile_y = _make_tukey_profile(
        box_size, fade_px, no_fade_lo=no_fade_top, no_fade_hi=no_fade_bottom
    )
    if blend_axis == "x":
        return np.broadcast_to(profile_x[None, :], (box_size, box_size)).copy()
    if blend_axis == "y":
        return np.broadcast_to(profile_y[:, None], (box_size, box_size)).copy()
    if blend_axis == "2d":
        return profile_y[:, None] * profile_x[None, :]
    raise OffsetError(f"blend_axis={blend_axis!r} unbekannt.")


# ---------------------------------------------------------------------------
# Inferenz-Loop mit Akkumulator-Buffer
# ---------------------------------------------------------------------------


def fill_via_seam_overlap(
    canvas: np.ndarray,
    canvas_mask: np.ndarray,
    boxes_in_canvas: list[BoxPlan],
    *,
    pipeline: LamaSession,
    cancel_token: threading.Event | None = None,
    box_size: int = BOX_SIZE,
    fade_px: int = DEFAULT_FADE_PX,
) -> np.ndarray:
    """Iteriert über den Box-Plan und akkumuliert LaMa-Outputs mit Tukey-Blending.

    Algorithmus:

    1. Pro Box: 512x512-Crop aus ``canvas`` + ``canvas_mask`` extrahieren.
    2. Wenn Crop-Maske leer ist (kein 255-Pixel), Box überspringen.
    3. Sonst :meth:`LamaSession.infer` rufen, Pixel-Identitäts-Korrektur
       innerhalb der Box anwenden (Pixel mit Maske=0 → Original).
    4. Output mit dem zur ``blend_axis`` passenden Tukey-Fenster wichten,
       in ``accum`` und ``weight`` aufsummieren.
    5. Am Ende ``out = accum / max(weight, eps)``, dann globaler Pixel-
       Identitäts-Schutz: Canvas-Maske=0 → Original-Pixel hart zurück.

    Die ``boxes_in_canvas``-Koordinaten sind im **Canvas-Frame** (also
    bereits um die Padding-Offsets verschoben). Der Aufrufer
    (:func:`backend.core.tile_compose.compose_tiles`) macht diese
    Verschiebung von Composite- nach Canvas-Coords.

    Cancel-Hook: Vor jeder Box-Iteration wird ``cancel_token.is_set()``
    geprüft (maximale Reaktionszeit = ein LaMa-Inferenz-Call, ~1-2 s).

    :param canvas: ``uint8``-Array ``(H, W, 3)`` RGB, bereits Reflection-
        gepadded mit mind. ``box_size // 2`` Pixeln in alle 4 Richtungen.
    :param canvas_mask: ``uint8``-Array ``(H, W)``, gleiche Padding-
        Strategie (Konstant 0 außen).
    :param boxes_in_canvas: Liste von :class:`BoxPlan` in Canvas-Frame.
    :param pipeline: :class:`LamaSession`-konformer Handle.
    :param cancel_token: optionaler :class:`threading.Event`.
    :param box_size: muss zu Pipeline-Achsen passen (Default 512).
    :param fade_px: Tukey-Fade-Breite (Default 64).
    :returns: ``uint8``-Array gleiche Shape wie ``canvas``, mit gefüllten
        Maskenbereichen.
    :raises OffsetError: bei Shape-/dtype-Verstoss oder Box außerhalb
        Canvas.
    :raises OperationCancelledError: bei gesetztem ``cancel_token``.
    """
    _validate_canvas_and_mask(canvas, canvas_mask, box_size)

    h, w = canvas.shape[:2]
    accum = np.zeros((h, w, 3), dtype=np.float32)
    weight = np.zeros((h, w, 1), dtype=np.float32)

    # Fenster werden lazy gecacht — Schlüssel ist (blend_axis, edge_sides).
    window_cache: dict[tuple[BoxAxis, EdgeSides], np.ndarray] = {}

    def _window_for(axis: BoxAxis, sides: EdgeSides) -> np.ndarray:
        key = (axis, sides)
        cached = window_cache.get(key)
        if cached is None:
            cached = _make_blend_window(box_size, axis, sides, fade_px)[..., None]
            window_cache[key] = cached
        return cached

    n_active = 0
    n_skipped = 0
    half = box_size // 2

    for box in boxes_in_canvas:
        if cancel_token is not None and cancel_token.is_set():
            raise OperationCancelledError(
                f"fill_via_seam_overlap abgebrochen nach {n_active} Boxen"
            )

        y0 = box.yc - half
        x0 = box.xc - half
        if y0 < 0 or x0 < 0 or y0 + box_size > h or x0 + box_size > w:
            raise OffsetError(
                f"BoxPlan(yc={box.yc}, xc={box.xc}) ragt aus Canvas {(h, w)} "
                f"heraus. Aufrufer muss Canvas mit mind. {half} px Reflection-"
                f"Pad versehen und Box-Coords entsprechend verschieben."
            )

        crop_canvas = canvas[y0 : y0 + box_size, x0 : x0 + box_size]
        crop_mask = canvas_mask[y0 : y0 + box_size, x0 : x0 + box_size]
        if not crop_mask.any():
            n_skipped += 1
            continue

        filled = pipeline.infer(crop_canvas, crop_mask)
        # Box-lokale Pixel-Identitäts-Korrektur (analog fill_with_lama):
        # LaMa darf Pixel außerhalb der Maske geringfügig drehen
        # (Quantisierungs-Rundung), wir setzen sie hart zurück.
        inactive = crop_mask == 0
        filled = filled.copy()
        filled[inactive] = crop_canvas[inactive]

        window = _window_for(box.blend_axis, box.edge_sides)
        accum[y0 : y0 + box_size, x0 : x0 + box_size] += filled.astype(np.float32) * window
        weight[y0 : y0 + box_size, x0 : x0 + box_size] += window
        n_active += 1

    logger.debug(
        "fill_via_seam_overlap: %d Boxen aktiv, %d übersprungen (leere Maske)",
        n_active,
        n_skipped,
    )

    # Normalisieren. Pixel ohne Box-Coverage (weight=0) liegen außerhalb
    # aller Naht-Boxen und werden gleich durch den globalen Pixel-Identitäts-
    # Schutz mit Original überschrieben — der ε-Schutz hier verhindert nur
    # eine NaN-Falle in der Division. np.rint() statt Truncation: zwei
    # float32-Boxen mit Wert v summieren auf 2*v, was nach Division wieder
    # exakt v ergeben sollte — mit Truncation rutscht uint8(199.9999) auf
    # 199 (Quantisierungs-Bug, sichtbar in Konstant-Fill-Mock-Tests).
    safe_weight = np.maximum(weight, 1e-6)
    out = np.clip(np.rint(accum / safe_weight), 0, 255).astype(np.uint8)

    # Globaler Pixel-Identitäts-Schutz: Canvas-Maske=0 → Original-Pixel.
    inactive_global = canvas_mask == 0
    out[inactive_global] = canvas[inactive_global]
    return out


# ---------------------------------------------------------------------------
# Validierung
# ---------------------------------------------------------------------------


def _validate_canvas_and_mask(canvas: np.ndarray, mask: np.ndarray, box_size: int) -> None:
    """Shape-/dtype-Validierung. Wirft :class:`OffsetError` bei Verstoss.

    Im Gegensatz zu :func:`backend.core.lama_canvas._validate_canvas_and_mask`
    verlangen wir hier **keinen** Vielfache-von-``box_size``-Check — die
    Canvas-Achsen können beliebig sein, solange die Aufrufer-Padding-
    Vereinbarung eingehalten ist (``box_size // 2`` ringsum).
    """
    if not isinstance(canvas, np.ndarray):
        raise OffsetError(f"canvas muss numpy.ndarray sein, war {type(canvas).__name__}.")
    if canvas.ndim != 3 or canvas.shape[2] != 3:
        raise OffsetError(f"canvas muss Shape (H, W, 3) haben, war {canvas.shape}.")
    if canvas.dtype != np.uint8:
        raise OffsetError(f"canvas muss dtype uint8 haben, war {canvas.dtype}.")

    if not isinstance(mask, np.ndarray):
        raise OffsetError(f"mask muss numpy.ndarray sein, war {type(mask).__name__}.")
    if mask.ndim != 2:
        raise OffsetError(f"mask muss Shape (H, W) haben, war {mask.shape}.")
    if mask.dtype != np.uint8:
        raise OffsetError(f"mask muss dtype uint8 haben, war {mask.dtype}.")

    if canvas.shape[:2] != mask.shape:
        raise OffsetError(
            f"canvas.shape[:2]={canvas.shape[:2]} stimmt nicht mit mask.shape={mask.shape} überein."
        )

    h, w = mask.shape
    if h < box_size or w < box_size:
        raise OffsetError(
            f"Canvas-Shape ({h}, {w}) ist kleiner als box_size={box_size}. "
            f"Aufrufer muss mind. {box_size // 2} px Reflection-Padding "
            f"ringsum hinzufügen."
        )
