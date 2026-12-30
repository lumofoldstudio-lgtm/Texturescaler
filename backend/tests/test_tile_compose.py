"""Unit-Tests für :mod:`backend.core.tile_compose`.

Pure-Function-Tests gegen Mock-LaMa-Pipelines — keine echte ONNX-Session,
keine Disk-IO. Deckt die drei öffentlichen API-Funktionen ab:

* :func:`compose_grid` — alle 16 Per-Zellen-Transform-Kombinationen.
* :func:`derive_inner_seam_mask` — binäre + soft-edge-Varianten.
* :func:`compose_tiles` — Pad/Crop-Roundtrip, Soft-Edge-Blend, Limit-
  Prüfung, Cancel-Token-Reaktion.
"""

from __future__ import annotations

import threading

import numpy as np
import pytest

from backend.core import OperationCancelledError
from backend.core.seamless_offset import OffsetError
from backend.core.tile_compose import (
    CellSpec,
    compose_grid,
    compose_tiles,
    derive_inner_seam_mask,
    fill_seams,
    render_cell,
)

# --- Mock-Pipelines ----------------------------------------------------------


class _ConstantFillPipeline:
    """Mock-Pipeline: schreibt im Maskenbereich einen konstanten Marker.

    Erfüllt :class:`backend.core.lama_filler.LamaSession` per Duck-Typing.
    """

    def __init__(self, fill: int = 200) -> None:
        self.fill = fill
        self.calls: int = 0

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls += 1
        out = image.copy()
        out[mask == 255] = self.fill
        return out


class _CancellingPipeline:
    """Mock-Pipeline: setzt nach dem ersten Aufruf ein Cancel-Token.

    Damit triggert der zweite Iterations-Schritt in
    :func:`backend.core.seam_overlap.fill_via_seam_overlap` den Cancel-
    Check und wirft :class:`OperationCancelledError`.
    """

    def __init__(self, token: threading.Event, fill: int = 200) -> None:
        self.token = token
        self.fill = fill
        self.calls: int = 0

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls += 1
        self.token.set()
        out = image.copy()
        out[mask == 255] = self.fill
        return out


# --- Fixtures ----------------------------------------------------------------


def _corner_tile(size: int = 4) -> np.ndarray:
    """Liefert eine ``size x size``-Test-Kachel mit eindeutig gefärbten Ecken.

    TL=rot, TR=grün, BL=blau, BR=gelb. Mittelpixel bleiben schwarz.
    Erlaubt eindeutige Identifizierung der 16 Transform-Kombinationen.
    """
    tile = np.zeros((size, size, 3), dtype=np.uint8)
    tile[0, 0] = (255, 0, 0)
    tile[0, -1] = (0, 255, 0)
    tile[-1, 0] = (0, 0, 255)
    tile[-1, -1] = (255, 255, 0)
    return tile


def _reference_transform(tile: np.ndarray, rot90: int, flip_x: bool, flip_y: bool) -> np.ndarray:
    """NumPy-Referenz-Implementierung der ``rot90 -> flip_x -> flip_y``-Reihenfolge.

    Per :func:`numpy.rot90` mit ``k=-rot90`` (np.rot90 dreht
    counter-clockwise, ``compose_grid`` dreht clockwise — Vorzeichen
    invertieren).
    """
    out = np.rot90(tile, k=-rot90)
    if flip_x:
        out = np.flip(out, axis=1)
    if flip_y:
        out = np.flip(out, axis=0)
    return np.ascontiguousarray(out)


# --- compose_grid ------------------------------------------------------------


def test_compose_grid_all_16_transforms() -> None:
    """Alle 16 (rot90 x flip_x x flip_y)-Kombinationen liefern die
    numpy-Referenz-Pixel.
    """
    tile = _corner_tile()
    for rot90 in (0, 1, 2, 3):
        for flip_x in (False, True):
            for flip_y in (False, True):
                cell = CellSpec(row=0, col=0, rot90=rot90, flip_x=flip_x, flip_y=flip_y)
                actual = compose_grid(tile, [cell])
                expected = _reference_transform(tile, rot90, flip_x, flip_y)
                assert np.array_equal(actual, expected), (
                    f"compose_grid stimmt nicht mit Referenz überein: "
                    f"rot90={rot90}, flip_x={flip_x}, flip_y={flip_y}"
                )


def test_compose_grid_places_cells_at_correct_offsets() -> None:
    """2x3-Grid mit identischer Tile in jeder Zelle: das Komposit besteht
    aus 6 nebeneinander/untereinander gelegten Tiles.
    """
    tile = _corner_tile()
    layout = [CellSpec(row=r, col=c) for r in range(2) for c in range(3)]
    out = compose_grid(tile, layout)
    assert out.shape == (8, 12, 3)
    for r in range(2):
        for c in range(3):
            sub = out[r * 4 : (r + 1) * 4, c * 4 : (c + 1) * 4]
            assert np.array_equal(sub, tile)


def test_compose_grid_empty_layout_raises() -> None:
    tile = _corner_tile()
    with pytest.raises(OffsetError, match="layout darf nicht leer sein"):
        compose_grid(tile, [])


def test_compose_grid_duplicate_cell_raises() -> None:
    tile = _corner_tile()
    layout = [CellSpec(row=0, col=0), CellSpec(row=0, col=0, rot90=2)]
    with pytest.raises(OffsetError, match="doppelte Zelle"):
        compose_grid(tile, layout)


def test_compose_grid_non_square_rot90_raises() -> None:
    """Bei rechteckiger Tile + rot90 in {1, 3} sprengt die transformierte
    Kachel den Slot — ``OffsetError``.
    """
    tile = np.zeros((4, 8, 3), dtype=np.uint8)
    layout = [CellSpec(row=0, col=0, rot90=1)]
    with pytest.raises(OffsetError, match="rot90"):
        compose_grid(tile, layout)


# --- derive_inner_seam_mask --------------------------------------------------


def test_derive_inner_seam_mask_binary() -> None:
    """2x3-Grid mit 100x100-Tiles: 1 horizontaler + 2 vertikale Streifen,
    jeweils ``seam_width_px`` breit.
    """
    tile_h_px = 100
    tile_w_px = 100
    seam_width_px = 24
    mask = derive_inner_seam_mask(
        (2 * tile_h_px, 3 * tile_w_px),
        tile_h_px,
        tile_w_px,
        seam_width_px,
        soft_edge=False,
    )
    assert mask.shape == (200, 300)
    assert mask.dtype == np.uint8
    assert set(np.unique(mask).tolist()).issubset({0, 255})

    half = seam_width_px // 2
    other = seam_width_px - half

    # Horizontaler Streifen an y=100: [100-12, 100+12) = [88, 112)
    assert (mask[100 - half : 100 + other, :] == 255).all()
    # Vertikaler Streifen an x=100
    assert (mask[:, 100 - half : 100 + other] == 255).all()
    # Vertikaler Streifen an x=200
    assert (mask[:, 200 - half : 200 + other] == 255).all()

    # Äußere Ränder dürfen nicht maskiert sein.
    assert mask[0, 0] == 0
    assert mask[-1, -1] == 0

    # Sanity: erwartete Pixel-Anzahl überprüfen (kleiner Stripe-Overlap an Kreuz-Pixel)
    horiz_count = seam_width_px * mask.shape[1]
    vert_count = 2 * seam_width_px * mask.shape[0]
    overlap = 2 * (seam_width_px**2)  # 2 Kreuzungen, je seam_width**2
    expected_total = horiz_count + vert_count - overlap
    assert int((mask == 255).sum()) == expected_total


def test_derive_inner_seam_mask_soft_edge_corridor() -> None:
    """Soft-Edge: keine Werte > 0 außerhalb des
    ``seam_width_px + 3*sigma``-Korridors um die Naht-Linien.
    """
    tile_h_px = 100
    tile_w_px = 100
    seam_width_px = 24

    mask = derive_inner_seam_mask(
        (2 * tile_h_px, 3 * tile_w_px),
        tile_h_px,
        tile_w_px,
        seam_width_px,
        soft_edge=True,
    )
    assert mask.dtype == np.uint8
    # Mehr als die binäre Variante: zumindest > 2 Werte vorhanden.
    assert len(np.unique(mask)) > 2

    # Korridor-Halbe = half + 3*sigma = 12 + 18 = 30 px um jede Naht-Linie.
    # Pixel (y=50, x=50) liegt 50 px von der nächsten horizontalen Naht (y=100)
    # und 50 px von der nächsten vertikalen Naht (x=100) — beides außerhalb
    # des Korridors. Erwartung: Maske dort exakt 0.
    assert mask[50, 50] == 0
    # Symmetrische Sanity-Punkte an den vier weiten Ecken.
    assert mask[50, 250] == 0
    assert mask[150, 50] == 0
    assert mask[150, 250] == 0

    # Pixel direkt an der Naht-Linien-Kreuzung muss > 0 sein (Soft-Maske
    # reicht über die binäre Streifen-Geometrie hinaus).
    assert mask[100, 100] > 0
    assert mask[100, 200] > 0


# --- compose_tiles -----------------------------------------------------------


def test_compose_tiles_mock_pipeline_pads_and_crops_back() -> None:
    """1x1-Tile-Grid mit 300x300-Komposit (3x100): Padding auf 512x512,
    Output zurück auf 300x300, kein Padding-Leak.
    """
    tile = np.full((100, 100, 3), 50, dtype=np.uint8)
    layout = [CellSpec(row=r, col=c) for r in range(3) for c in range(3)]
    pipeline = _ConstantFillPipeline(fill=200)
    out = compose_tiles(
        tile,
        layout,
        seam_width_px=24,
        soft_edge=False,
        pipeline=pipeline,
    )
    assert out.shape == (300, 300, 3)
    assert out.dtype == np.uint8
    # Pixel weit weg von der Naht-Linie sollten den Tile-Wert behalten.
    assert (out[5:5, 5:5] == 50).all()  # Ecke
    assert (out[50, 50] == 50).all()  # Mitte der ersten Zelle (nicht naht)
    # Pixel auf der Naht (x=100, y=100) sollte gefüllt sein (200).
    assert (out[100, 100] == 200).all()


def test_compose_tiles_no_seam_when_grid_is_1x1() -> None:
    """1x1-Grid hat keine inneren Nähte — Output == Original-Tile."""
    tile = np.full((128, 128, 3), 42, dtype=np.uint8)
    tile[10, 10] = (1, 2, 3)
    pipeline = _ConstantFillPipeline(fill=200)
    out = compose_tiles(
        tile,
        [CellSpec(row=0, col=0)],
        seam_width_px=24,
        soft_edge=False,
        pipeline=pipeline,
    )
    assert out.shape == (128, 128, 3)
    assert np.array_equal(out, tile)
    # 1x1-Grid hat keine inneren Nähte — compose_tiles kurzschließt und
    # ruft die Pipeline gar nicht. Mock-Pipeline darf nicht angefasst werden.
    assert pipeline.calls == 0


def test_compose_tiles_soft_edge_blends_at_seam() -> None:
    """Soft-Edge: an den Naht-Linien-Pixeln läuft das Komposit von
    Original-Pixeln zu LaMa-Pixeln per Alpha-Blend.
    """
    tile = np.full((100, 100, 3), 50, dtype=np.uint8)
    layout = [CellSpec(row=0, col=0), CellSpec(row=0, col=1)]  # 1x2-Grid
    pipeline = _ConstantFillPipeline(fill=200)
    out = compose_tiles(
        tile,
        layout,
        seam_width_px=24,
        soft_edge=True,
        pipeline=pipeline,
    )
    assert out.shape == (100, 200, 3)

    # An der Naht-Linien-Mitte (x=100) ist die Soft-Maske maximal —
    # nicht ganz 255, weil seam_width=24 und sigma=6 schmaler ist als der
    # Gauss-Vollkonvergenz-Korridor. Output entsprechend nahe an 200 (Marker).
    center_value = int(out[50, 100, 0])
    assert center_value >= 180, (
        f"erwartet Center-Pixel deutlich näher an Marker (200) als an Original (50), "
        f"war {center_value}"
    )

    # Weit weg von der Naht: Output == Original.
    assert (out[50, 5] == 50).all()
    assert (out[50, 195] == 50).all()

    # Am Rand der harten LaMa-Maske (x=88 = Seam-Center 100 - half 12):
    # Soft-Edge weicht den Übergang innerhalb der Maske auf — die Soft-
    # Maske ist dort schon < 255, deshalb mischt der Blend Marker mit
    # Original. Erwartung: strikt zwischen 50 (Original) und 200 (Marker).
    boundary = int(out[50, 88, 0])
    assert 50 < boundary < 200, f"erwartet Blend-Wert zwischen 50 und 200, war {boundary}"


def test_compose_tiles_exceeds_canvas_limit() -> None:
    """Komposit 5000x400 (5 Zellen in einer Reihe mit 1000x400-Tile) reißt
    das 4096-px-Limit.
    """
    tile = np.zeros((400, 1000, 3), dtype=np.uint8)
    layout = [CellSpec(row=0, col=c) for c in range(5)]
    pipeline = _ConstantFillPipeline()
    with pytest.raises(OffsetError, match="4096"):
        compose_tiles(
            tile,
            layout,
            seam_width_px=24,
            soft_edge=False,
            pipeline=pipeline,
        )


def test_compose_tiles_box_plan_centers_on_seams() -> None:
    """Dadurch sieht LaMa die Naht in der Box-Mitte mit maximalem beidseitigem Kontext — kein
    Sub-Tile-Boundary-Sprung mehr (Diag-Ratio 5-43x → < 2x).

    Property statt End-to-End-Lauf: deckt die geometrische Invariante ab,
    ohne LaMa rufen zu müssen.
    """
    from backend.core.lama_canvas import TILE_PX
    from backend.core.seam_overlap import plan_boxes

    rows = 2
    cols = 2
    tile_h = TILE_PX
    tile_w = TILE_PX
    boxes = plan_boxes(
        composite_h=rows * tile_h,
        composite_w=cols * tile_w,
        tile_h=tile_h,
        tile_w=tile_w,
        rows=rows,
        cols=cols,
    )

    seam_ys = {r * tile_h for r in range(1, rows)}
    seam_xs = {c * tile_w for c in range(1, cols)}

    # Jede Box muss entweder auf einer H-Naht ODER einer V-Naht ODER
    # einem Kreuzungspunkt zentriert sein.
    for box in boxes:
        on_h_seam = box.yc in seam_ys
        on_v_seam = box.xc in seam_xs
        assert on_h_seam or on_v_seam, (
            f"BoxPlan(yc={box.yc}, xc={box.xc}) liegt weder auf H-Naht "
            f"({seam_ys}) noch auf V-Naht ({seam_xs}) — Box-Plan-Bug."
        )

    # Jede Naht muss mindestens eine Box bekommen.
    for y in seam_ys:
        assert any(b.yc == y for b in boxes), f"H-Naht bei y={y} hat keine Box."
    for x in seam_xs:
        assert any(b.xc == x for b in boxes), f"V-Naht bei x={x} hat keine Box."


def test_compose_tiles_full_seam_strip_filled_with_tile_size_512() -> None:
    """Test mit konstanter Mock-Pipeline: jeder Masken-Pixel wird auf 200 gesetzt; wir prüfen, dass
    der ganze 24-px-Streifen um die Naht den Wert 200 hat.
    """
    tile = np.full((512, 512, 3), 50, dtype=np.uint8)
    layout = [CellSpec(row=r, col=c) for r in range(2) for c in range(2)]
    pipeline = _ConstantFillPipeline(fill=200)
    out = compose_tiles(
        tile,
        layout,
        seam_width_px=24,
        soft_edge=False,
        pipeline=pipeline,
    )
    assert out.shape == (1024, 1024, 3)

    # Vertikale Naht bei x=512, Strip cols 500-523 (seam_width 24, half 12).
    vertical_strip = out[:, 500:524]
    assert (vertical_strip == 200).all(), (
        "Vertikale Naht-Strip wurde nicht vollständig gefüllt — Box-Plan-Coverage-Bug schlägt zu."
    )

    # Horizontale Naht bei y=512, Strip rows 500-523.
    horizontal_strip = out[500:524, :]
    assert (horizontal_strip == 200).all(), (
        "Horizontale Naht-Strip wurde nicht vollständig gefüllt."
    )

    # Pixel weit weg von der Naht behalten den Tile-Wert.
    assert (out[50, 50] == 50).all()
    assert (out[50, 250] == 50).all()
    assert (out[250, 250] == 50).all()


def test_plan_boxes_edge_boxes_fully_inside_composite() -> None:
    """Regression: Edge-Boxen (linkeste/rechteste auf jeder H-Naht,
    oberste/unterste auf jeder V-Naht) müssen vollständig im Composit
    liegen UND ihr Tukey-Window darf auf der Aussenseite nicht faden.

    Vor Fix 2: linkeste Box auf H-Naht sass bei xc=128 (extents [-128,
    +384]) → 128 px ragten über den Composit-Rand hinaus. LaMa sah dort
    nur reflektierten Pad, und der Tukey-Fade machte den Naht-Pixel an
    composite_x=0 visuell unbehandelt.
    """
    from backend.core.lama_canvas import TILE_PX
    from backend.core.seam_overlap import BOX_SIZE, plan_boxes

    rows = 4
    cols = 4
    tile_h = TILE_PX
    tile_w = TILE_PX
    composite_h = rows * tile_h
    composite_w = cols * tile_w
    half = BOX_SIZE // 2

    boxes = plan_boxes(
        composite_h=composite_h,
        composite_w=composite_w,
        tile_h=tile_h,
        tile_w=tile_w,
        rows=rows,
        cols=cols,
    )

    # Alle Boxen liegen vollständig im Composit (yc-half >= 0, etc.).
    for box in boxes:
        assert box.yc - half >= 0 and box.yc + half <= composite_h, (
            f"BoxPlan(yc={box.yc}) ragt vertikal aus dem Composit ({composite_h}px) heraus."
        )
        assert box.xc - half >= 0 and box.xc + half <= composite_w, (
            f"BoxPlan(xc={box.xc}) ragt horizontal aus dem Composit ({composite_w}px) heraus."
        )

    # Pro H-Naht: genau eine linkeste Box (xc=half) und eine rechteste
    # (xc=composite_w-half), beide mit edge_sides auf der Aussenseite.
    h_seam_ys = {r * tile_h for r in range(1, rows)}
    for y_naht in h_seam_ys:
        h_naht_boxes = [b for b in boxes if b.yc == y_naht and b.blend_axis == "x"]
        left_boxes = [b for b in h_naht_boxes if b.xc == half]
        right_boxes = [b for b in h_naht_boxes if b.xc == composite_w - half]
        assert len(left_boxes) == 1, f"H-Naht y={y_naht}: erwarte 1 linkeste Edge-Box."
        assert len(right_boxes) == 1, f"H-Naht y={y_naht}: erwarte 1 rechteste Edge-Box."
        assert left_boxes[0].edge_sides == (True, False, False, False)
        assert right_boxes[0].edge_sides == (False, True, False, False)

    # Pro V-Naht analog: oberste yc=half, unterste yc=composite_h-half.
    v_seam_xs = {c * tile_w for c in range(1, cols)}
    for x_naht in v_seam_xs:
        v_naht_boxes = [b for b in boxes if b.xc == x_naht and b.blend_axis == "y"]
        top_boxes = [b for b in v_naht_boxes if b.yc == half]
        bottom_boxes = [b for b in v_naht_boxes if b.yc == composite_h - half]
        assert len(top_boxes) == 1, f"V-Naht x={x_naht}: erwarte 1 oberste Edge-Box."
        assert len(bottom_boxes) == 1, f"V-Naht x={x_naht}: erwarte 1 unterste Edge-Box."
        assert top_boxes[0].edge_sides == (False, False, True, False)
        assert bottom_boxes[0].edge_sides == (False, False, False, True)


def test_compose_tiles_4x4_no_black_hole_between_crossings() -> None:
    """Regression: bei 4x4-Grid mit ``tile_w_px == box_size`` liegen zwei
    benachbarte Crossings auf einer Naht genau ``box_size`` Pixel
    auseinander. Pixel-mass-maessig decken sich ihre Boxen, ABER Tukey
    fällt am Berührungspunkt auf 0 — ``out = accum / max(weight, eps)``
    fiel dort auf 0 (schwarze Pixel auf der Naht). Mit der Midpoint-Box
    aus :func:`plan_boxes` Phase 2/3 wird die Lücke geschlossen.
    """
    tile = np.full((512, 512, 3), 50, dtype=np.uint8)
    layout = [CellSpec(row=r, col=c) for r in range(4) for c in range(4)]
    pipeline = _ConstantFillPipeline(fill=200)
    out = compose_tiles(
        tile,
        layout,
        seam_width_px=24,
        soft_edge=False,
        pipeline=pipeline,
    )
    assert out.shape == (2048, 2048, 3)

    # Alle drei vertikalen Nahtlinien (x = 512, 1024, 1536) müssen
    # vollständig auf 200 gefüllt sein — keine schwarzen Pixel an den
    # Crossing-Berührungspunkten (y = 512, 1024, 1536).
    for x_naht in (512, 1024, 1536):
        strip = out[:, x_naht - 12 : x_naht + 12]
        assert (strip == 200).all(), (
            f"V-Naht bei x={x_naht} hat schwarze Pixel zwischen Crossings — "
            f"Midpoint-Box-Fix wirkt nicht."
        )

    # Analog horizontale Nahtlinien.
    for y_naht in (512, 1024, 1536):
        strip = out[y_naht - 12 : y_naht + 12, :]
        assert (strip == 200).all(), f"H-Naht bei y={y_naht} hat schwarze Pixel zwischen Crossings."


def test_compose_tiles_cancel() -> None:
    """Cancel-Token nach der ersten Box setzen: zweite Iteration in
    ``fill_via_seam_overlap`` wirft ``OperationCancelledError``.
    """
    tile = np.full((512, 512, 3), 50, dtype=np.uint8)
    layout = [CellSpec(row=r, col=c) for r in range(2) for c in range(2)]
    token = threading.Event()
    pipeline = _CancellingPipeline(token)
    with pytest.raises(OperationCancelledError):
        compose_tiles(
            tile,
            layout,
            seam_width_px=24,
            soft_edge=False,
            pipeline=pipeline,
            cancel_token=token,
        )
    # Genau ein infer-Aufruf vor Cancel-Wurf.
    assert pipeline.calls == 1


# --- Per-Zellen-Quilting-Void-Füller ------------------------------


def _gradient_tile(h: int, w: int) -> np.ndarray:
    """Deterministische ``h x w``-Kachel mit Struktur (Adern-Surrogat).

    Gradient in R/G plus eine Diagonal-Komponente in B — genug Struktur,
    damit der L2-Patch-Match nicht degeneriert (anders als eine Konstantfläche).
    """
    yy, xx = np.mgrid[0:h, 0:w]
    t = np.zeros((h, w, 3), dtype=np.uint8)
    t[:, :, 0] = ((xx * 255) // max(1, w - 1)).astype(np.uint8)
    t[:, :, 1] = ((yy * 255) // max(1, h - 1)).astype(np.uint8)
    t[:, :, 2] = (((xx + yy) * 127) // max(1, h + w - 2)).astype(np.uint8)
    return t


def test_compose_grid_rotated_zoomed_void_filled_no_black() -> None:
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8)]
    out = compose_grid(tile, layout, base_seed=0)
    black = int(np.all(out == 0, axis=2).sum())
    assert black == 0, f"erwartet keinen schwarzen Void, fand {black} Pixel"


def test_compose_grid_fine_angle_only_void_filled_no_black() -> None:
    """Reine Fein-Drehung (kein Zoom) füllt die Eck-Dreiecke ebenfalls."""
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, fine_angle_deg=7.0)]
    out = compose_grid(tile, layout, base_seed=0)
    assert int(np.all(out == 0, axis=2).sum()) == 0


def test_compose_grid_zoom_out_void_filled_no_black() -> None:
    """Reines Rauszoomen (kein Winkel) füllt den Rand-Ring-Void."""
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, zoom=0.6)]
    out = compose_grid(tile, layout, base_seed=0)
    assert int(np.all(out == 0, axis=2).sum()) == 0


def test_compose_grid_quilting_deterministic() -> None:
    """Determinismus: gleiches Grid + gleicher Seed = bit-identisches Komposit."""
    tile = _gradient_tile(80, 100)
    layout = [
        CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8),
        CellSpec(row=0, col=1, fine_angle_deg=-5.0, zoom=1.5),
    ]
    out_a = compose_grid(tile, layout, base_seed=3)
    out_b = compose_grid(tile, layout, base_seed=3)
    assert np.array_equal(out_a, out_b)


def test_compose_grid_quilting_seed_changes_output() -> None:
    """Verschiedener Seed → verschiedene Füllung (sonst wäre der Seed wirkungslos)."""
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8)]
    out_0 = compose_grid(tile, layout, base_seed=0)
    out_7 = compose_grid(tile, layout, base_seed=7)
    assert not np.array_equal(out_0, out_7)


def test_compose_grid_per_cell_seed_distinct() -> None:
    """Zwei gleich transformierte Zellen im selben Grid bekommen über
    ``seed_for_tile(base, col, row)`` verschiedene Zell-Seeds → ihre
    Füllungen unterscheiden sich (kein sichtbares Wiederholungsmuster).
    """
    tile = _gradient_tile(80, 80)
    layout = [
        CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8),
        CellSpec(row=0, col=1, fine_angle_deg=8.0, zoom=0.8),
    ]
    out = compose_grid(tile, layout, base_seed=0)
    left = out[:, :80]
    right = out[:, 80:]
    assert not np.array_equal(left, right)


def test_compose_grid_identity_bit_identical_regardless_of_seed() -> None:
    tile = _gradient_tile(64, 64)
    layout = [CellSpec(row=0, col=0)]
    out_seed0 = compose_grid(tile, layout, base_seed=0)
    out_seed9 = compose_grid(tile, layout, base_seed=9)
    assert np.array_equal(out_seed0, tile)
    assert np.array_equal(out_seed0, out_seed9)


def test_compose_grid_near_identity_takes_copy_path_bit_identical() -> None:
    """Determinismus-Schutz: ``zoom``/``fine_angle_deg`` knapp neben dem Default
    (JSON-/Frontend-Float-Drift wie ``0.9999999998``) müssen als Identität gelten und den reinen
    Kopier-Pfad nehmen — bit-identisch zur Kachel, nicht durch ``warpAffine``-Resampling.
    """
    tile = _gradient_tile(64, 64)
    layout = [CellSpec(row=0, col=0, zoom=0.9999999998, fine_angle_deg=1e-9)]
    out = compose_grid(tile, layout, base_seed=0)
    assert np.array_equal(out, tile)


def test_compose_grid_zoom_in_no_void_keeps_warp() -> None:
    """Reines Reinzoomen (zoom>1, kein Winkel) erzeugt keinen Void → die
    Füllung ist ein No-Op, das Komposit bleibt der reine Warp (kein Schwarz).
    """
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, zoom=2.0)]
    out = compose_grid(tile, layout, base_seed=0)
    assert int(np.all(out == 0, axis=2).sum()) == 0


#: Echter Golden-Hash für das **cv2-stabile** kanonische Quilting-Komposit (vor dem
#: Lanczos-Vorwärts-Warp). Stabil über cv2-Versionen, weil nur ``matchTemplate`` + Min-Cut-DP +
#: Hard-Copy beteiligt sind (analog dem prep-Quilting-Golden ``_QUILT_VOID_GOLDEN_HASH``). Belegt
#: den Determinismus des Per-Zellen-Pfads. Bei **bewusster** Algorithmus-Änderung neu erzeugen.
_CELL_QUILT_GOLDEN_HASH = "c801b6df3b7e711951170a127ef547be82f126961f0156a14dd8b1c482b96465"


def test_cell_quilt_canonical_golden() -> None:
    """Echter Golden-Hash für den Per-Zellen-Quilting-Canonical-Pfad."""
    import hashlib

    import cv2

    from backend.core.quilting import seed_for_tile
    from backend.core.tile_compose import _cell_quilt_canonical, _cell_void_mask

    h, w = 80, 100
    src = _gradient_tile(h, w)
    center = ((w - 1) / 2.0, (h - 1) / 2.0)
    matrix = cv2.getRotationMatrix2D(center, 8.0, 0.8)
    void_out = _cell_void_mask(matrix, h, w)
    composite, _matrix_pad, _m, _won = _cell_quilt_canonical(
        src, matrix, void_out, seed=seed_for_tile(0, 0, 0)
    )
    actual = hashlib.sha256(composite.tobytes()).hexdigest()
    assert actual == _CELL_QUILT_GOLDEN_HASH, (
        f"Cell-Quilting-Golden-Mismatch\n  erwartet: {_CELL_QUILT_GOLDEN_HASH}\n"
        f"  tatsächlich: {actual}\n"
        "Bei bewusster Algorithmus-Änderung den Konstanten-Wert neu setzen."
    )


# --- Naht-Split (fill_seams) + Einzelzellen-Render (render_cell) ---


def test_fill_seams_equals_inline_compose_tiles_path() -> None:
    """Split-Äquivalenz: ``compose_tiles`` == ``compose_grid`` + ``fill_seams``.

    Der Refactor hat die Naht-Stufe aus ``compose_tiles`` herausgelöst. Beide Wege müssen
    bit-identisch sein (kein Verhaltenswechsel).
    """
    tile = np.full((100, 100, 3), 50, dtype=np.uint8)
    tile[10, 10] = (1, 2, 3)
    layout = [CellSpec(row=r, col=c) for r in range(2) for c in range(2)]

    via_compose_tiles = compose_tiles(
        tile,
        layout,
        seam_width_px=24,
        soft_edge=False,
        pipeline=_ConstantFillPipeline(fill=200),
    )
    composite = compose_grid(tile, layout, base_seed=0)
    via_split = fill_seams(
        composite,
        tile_h_px=100,
        tile_w_px=100,
        seam_width_px=24,
        soft_edge=False,
        pipeline=_ConstantFillPipeline(fill=200),
    )
    assert np.array_equal(via_compose_tiles, via_split)


def test_fill_seams_1x1_short_circuits_pipeline() -> None:
    """1x1-Komposit hat keine inneren Nähte — ``fill_seams`` ruft die
    Pipeline nicht und gibt das Komposit unverändert zurück.
    """
    composite = np.full((128, 128, 3), 42, dtype=np.uint8)
    pipeline = _ConstantFillPipeline(fill=200)
    out = fill_seams(
        composite,
        tile_h_px=128,
        tile_w_px=128,
        seam_width_px=24,
        soft_edge=False,
        pipeline=pipeline,
    )
    assert np.array_equal(out, composite)
    assert pipeline.calls == 0


def test_fill_seams_non_multiple_raises() -> None:
    """Komposit, das kein Vielfaches der Tile-Maße ist, ist ein Vertragsbruch."""
    composite = np.zeros((130, 128, 3), dtype=np.uint8)
    with pytest.raises(OffsetError, match="Vielfaches"):
        fill_seams(
            composite,
            tile_h_px=128,
            tile_w_px=128,
            seam_width_px=24,
            soft_edge=False,
            pipeline=_ConstantFillPipeline(),
        )


def test_render_cell_matches_compose_grid_slot() -> None:
    """``render_cell`` rendert exakt den Slot, den ``compose_grid`` an
    derselben (row, col) mit demselben Seed erzeugt (gefüllte Voids inkl.).
    """
    tile = _gradient_tile(80, 80)
    cell = CellSpec(row=1, col=2, fine_angle_deg=8.0, zoom=0.8)
    raster = render_cell(tile, cell, base_seed=5)

    # Gleiches (row, col) im Grid → gleicher Seed → gleicher Slot.
    composite = compose_grid(tile, [cell], base_seed=5)
    # compose_grid platziert die Zelle bei (row*80, col*80); hier 1x1-Slot,
    # weil nur diese eine Zelle im Layout ist → Komposit-Slot (row=1,col=2).
    slot = composite[80 : 80 + 80, 160 : 160 + 80]
    assert np.array_equal(raster, slot)


def test_render_cell_identity_bit_identical() -> None:
    """Identitäts-Zelle nimmt den Kopier-Pfad — Raster == rot90/flip-Kopie."""
    tile = _gradient_tile(64, 64)
    raster = render_cell(tile, CellSpec(row=0, col=0), base_seed=9)
    assert np.array_equal(raster, tile)


def test_render_cell_invalid_tile_raises() -> None:
    """Shape-/dtype-Verstoss der Eingangskachel ist ein Vertragsbruch."""
    bad = np.zeros((10, 10), dtype=np.uint8)  # fehlt Kanal-Achse
    with pytest.raises(OffsetError):
        render_cell(bad, CellSpec(row=0, col=0))


# --- Fill_voids-Flag + Platzierung gebackener Zellen --------------


def test_compose_grid_fill_voids_false_keeps_black_void() -> None:
    """``fill_voids=False``: die Voids einer gedrehten Zelle bleiben schwarz — die Füllung ist ein
    expliziter Per-Zellen-Schritt.
    """
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8)]
    out = compose_grid(tile, layout, base_seed=0, fill_voids=False)
    black = int(np.all(out == 0, axis=2).sum())
    assert black > 0, "erwartet schwarzen Void bei fill_voids=False"


def test_compose_grid_fill_voids_true_is_default() -> None:
    tile = _gradient_tile(80, 80)
    layout = [CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8)]
    default = compose_grid(tile, layout, base_seed=0)
    explicit = compose_grid(tile, layout, base_seed=0, fill_voids=True)
    assert np.array_equal(default, explicit)
    assert int(np.all(default == 0, axis=2).sum()) == 0


def test_compose_grid_places_baked_cell() -> None:
    """Eine Zelle mit gebackenem Raster wird direkt platziert (kein Void,
    kein erneuter Transform) — auch bei ``fill_voids=False``.
    """
    tile = _gradient_tile(80, 80)
    cell = CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8)
    # Vorab gebackenes Raster = die explizit gerenderte (gefüllte) Zelle.
    raster = render_cell(tile, cell, base_seed=4)
    out = compose_grid(tile, [cell], base_seed=4, fill_voids=False, baked={(0, 0): raster})
    assert np.array_equal(out, raster)
    assert int(np.all(out == 0, axis=2).sum()) == 0


def test_compose_grid_baked_overrides_only_listed_cells() -> None:
    """Nur gebackene Slots nehmen das Raster; andere Nicht-Identitäts-Zellen
    behalten bei ``fill_voids=False`` ihren schwarzen Void.
    """
    tile = _gradient_tile(80, 80)
    baked_cell = CellSpec(row=0, col=0, fine_angle_deg=8.0, zoom=0.8)
    raw_cell = CellSpec(row=0, col=1, fine_angle_deg=8.0, zoom=0.8)
    raster = render_cell(tile, baked_cell, base_seed=0)
    out = compose_grid(
        tile, [baked_cell, raw_cell], base_seed=0, fill_voids=False, baked={(0, 0): raster}
    )
    left = out[:, :80]
    right = out[:, 80:]
    assert int(np.all(left == 0, axis=2).sum()) == 0  # gebacken → kein Void
    assert int(np.all(right == 0, axis=2).sum()) > 0  # roh → schwarzer Void


def test_compose_grid_baked_wrong_shape_raises() -> None:
    """Ein gebackenes Raster mit falscher Slot-Shape ist ein Vertragsbruch."""
    tile = _gradient_tile(80, 80)
    cell = CellSpec(row=0, col=0, zoom=0.8)
    bad = np.zeros((40, 40, 3), dtype=np.uint8)
    with pytest.raises(OffsetError, match="Gebackenes Raster"):
        compose_grid(tile, [cell], fill_voids=False, baked={(0, 0): bad})
