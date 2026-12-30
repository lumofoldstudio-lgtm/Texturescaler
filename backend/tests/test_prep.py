"""Tests für :mod:`backend.core.prep`.

Identitäts-Pfad wird bit-identisch geprüft. Rotations-Pfad mit ``np.allclose(atol=1)`` —
``cv2.INTER_LANCZOS4`` ist auch bei integer-aligned 90°-Rotationen nicht garantiert bit-stabil
über cv2-Versionen.

Zusätzliche Tests für ``fill_mode='lama'``, Void-Maske und Eck-Tile-Strategie (mit Mock-Pipeline,
kein echter LaMa-Aufruf).
"""

from __future__ import annotations

import numpy as np
import pytest

from backend.core.prep import (
    apply_prep,
    compute_mirror_void_mask,
    compute_rotation_void_mask,
    fill_rotation_voids,
)


def _gradient_rgb(h: int, w: int) -> np.ndarray:
    """Deterministisches uint8-RGB-Array (Gradient über alle drei Kanäle)."""
    y = np.linspace(0, 255, h, dtype=np.float32)
    x = np.linspace(0, 255, w, dtype=np.float32)
    r = np.tile(x, (h, 1))
    g = np.tile(y[:, None], (1, w))
    b = (r + g) / 2.0
    return np.stack([r, g, b], axis=-1).astype(np.uint8)


# --- apply_prep -------------------------------------------------------------


def test_apply_prep_identity_bit_identical() -> None:
    """rotate_deg=0.0 -> Original bit-identisch."""
    img = _gradient_rgb(200, 300)
    out = apply_prep(img, rotate_deg=0.0)
    assert out is img  # No-Op-Pfad gibt das Original ohne Kopie zurück.
    assert np.array_equal(out, img)


def test_apply_prep_rotate_90_pixel_perfect() -> None:
    """90°-Rotation auf 4x4-Testbild matched np.rot90(image, k=-1) (cv2 dreht clockwise)."""
    img = _gradient_rgb(4, 4)
    out = apply_prep(img, rotate_deg=90.0)
    expected = np.rot90(img, k=-1)
    assert out.shape == expected.shape
    # cv2.INTER_LANCZOS4 bei integer-aligned 90°-Rotation kann minimale
    # Rundungs-Differenzen erzeugen (max. 1 Grauwert) — atol=1 statt
    # np.array_equal, konsistent mit der Sanity-Test-Konvention.
    assert np.allclose(out, expected, atol=1)


# --- Verlustfreie Ausricht-Ops (rotate_quarter/flip_h/flip_v) ------


def test_apply_prep_quarter_clockwise_pixel_perfect() -> None:
    """``rotate_quarter=1`` (90° im Uhrzeigersinn) == ``np.rot90(k=-1)``,
    bit-genau (verlustfrei, **kein** Resampling — anders als rotate_deg=90).
    """
    img = _gradient_rgb(5, 7)
    out = apply_prep(img, rotate_deg=0.0, rotate_quarter=1)
    expected = np.rot90(img, k=-1)
    assert out.shape == expected.shape  # H/W getauscht: (5,7) -> (7,5)
    assert np.array_equal(out, expected), "90°-Quarter muss verlustfrei sein"


def test_apply_prep_quarter_three_is_counterclockwise() -> None:
    """``rotate_quarter=3`` == drei 90°-Schritte im Uhrzeigersinn == ``k=-3``
    == ``np.rot90(k=1)`` (eine Vierteldrehung gegen den Uhrzeigersinn)."""
    img = _gradient_rgb(6, 4)
    out = apply_prep(img, rotate_deg=0.0, rotate_quarter=3)
    assert np.array_equal(out, np.rot90(img, k=1))


def test_apply_prep_flip_h_pixel_perfect() -> None:
    """``flip_h`` spiegelt links↔rechts (``np.flip`` axis=1), bit-genau."""
    img = _gradient_rgb(5, 7)
    out = apply_prep(img, rotate_deg=0.0, flip_h=True)
    assert np.array_equal(out, np.flip(img, axis=1))


def test_apply_prep_flip_v_pixel_perfect() -> None:
    """``flip_v`` spiegelt oben↔unten (``np.flip`` axis=0), bit-genau."""
    img = _gradient_rgb(5, 7)
    out = apply_prep(img, rotate_deg=0.0, flip_v=True)
    assert np.array_equal(out, np.flip(img, axis=0))


def test_apply_prep_quarter_then_flip_order() -> None:
    """``rotate_quarter=1, flip_h=True, rotate_deg=0`` ==
    ``np.flip(np.rot90(img, k=-1), axis=1)`` bit-genau und contiguous.
    """
    img = _gradient_rgb(5, 7)
    out = apply_prep(img, rotate_deg=0.0, rotate_quarter=1, flip_h=True)
    expected = np.flip(np.rot90(img, k=-1), axis=1)
    assert np.array_equal(out, expected)
    assert out.flags["C_CONTIGUOUS"], "Output muss contiguous sein (cv2/Encoder)"


def test_apply_prep_neutral_orient_is_identity() -> None:
    """``rotate_quarter=0`` + keine Flips + ``rotate_deg=0`` bleibt der
    No-Op-Pfad (Original ohne Kopie — Bit-Identität)."""
    img = _gradient_rgb(64, 48)
    out = apply_prep(img, rotate_deg=0.0, rotate_quarter=0, flip_h=False, flip_v=False)
    assert out is img


def test_apply_prep_quarter_before_fine_rotation_swaps_dims() -> None:
    """Mit ``rotate_quarter=1`` läuft die Fein-Rotation auf dem bereits
    gedrehten Frame: die reflect-Output-Shape ist die des **gedrehten**
    (H/W getauschten) Bildes, nicht des Originals."""
    img = _gradient_rgb(40, 80)  # H=40, W=80
    out = apply_prep(img, rotate_deg=4.0, rotate_quarter=1, fill_mode="reflect")
    # reflect = in-place auf dem orientierten Frame (80x40 -> H=80, W=40).
    assert out.shape[:2] == (80, 40)


def test_apply_prep_rejects_wrong_shape() -> None:
    with pytest.raises(ValueError, match="Shape"):
        apply_prep(np.zeros((100, 100), dtype=np.uint8), rotate_deg=0.0)


def test_apply_prep_rejects_wrong_dtype() -> None:
    with pytest.raises(ValueError, match="uint8"):
        apply_prep(
            np.zeros((100, 100, 3), dtype=np.float32),
            rotate_deg=0.0,
        )


def test_apply_prep_rejects_non_finite_rotate() -> None:
    img = _gradient_rgb(50, 50)
    with pytest.raises(ValueError, match="rotate_deg"):
        apply_prep(img, rotate_deg=float("nan"))
    with pytest.raises(ValueError, match="rotate_deg"):
        apply_prep(img, rotate_deg=float("inf"))


# --- Crop (letzter Schritt, Fraktionen 0..1 der Leinwand) ---------


def test_apply_prep_crop_none_bit_identical() -> None:
    from backend.core.prep import CropRect  # noqa: F401  (Import-Smoke)

    img = _gradient_rgb(200, 300)
    out_default = apply_prep(img, rotate_deg=0.0)
    out_crop_none = apply_prep(img, rotate_deg=0.0, crop=None)
    assert out_default is img
    assert out_crop_none is img
    # Mit Rotation: crop=None muss exakt den Nicht-Crop-Pfad reproduzieren.
    rot = apply_prep(img, rotate_deg=5.0)
    rot_none = apply_prep(img, rotate_deg=5.0, crop=None)
    assert np.array_equal(rot, rot_none)


def test_apply_prep_crop_roundtrip_expected_slice() -> None:
    """Crop-Fraktionen treffen den erwarteten Ausschnitt der Leinwand.

    Ohne Rotation ist die Leinwand das Original (H×W); ``crop`` schneidet
    daraus die rechte untere Quadrant-Hälfte — Pixel-genau gegen das
    manuelle NumPy-Slice."""
    from backend.core.prep import CropRect

    img = _gradient_rgb(100, 200)  # H=100, W=200
    out = apply_prep(img, rotate_deg=0.0, crop=CropRect(x=0.5, y=0.5, w=0.5, h=0.5))
    assert out.shape[:2] == (50, 100)  # halbe Höhe, halbe Breite
    assert np.array_equal(out, img[50:100, 100:200])


def test_apply_prep_crop_after_lossless_orient() -> None:
    """Reihenfolge: Crop liegt **nach** Quarter/Flip — die Fraktionen beziehen sich auf den bereits
    orientierten Frame."""
    from backend.core.prep import CropRect

    img = _gradient_rgb(40, 80)  # H=40, W=80
    # 90° rechts → orientierter Frame H=80, W=40. Crop obere Hälfte daraus.
    out = apply_prep(
        img,
        rotate_deg=0.0,
        rotate_quarter=1,
        crop=CropRect(x=0.0, y=0.0, w=1.0, h=0.5),
    )
    oriented = np.rot90(img, k=-1)  # (80, 40)
    assert out.shape[:2] == (40, 40)
    assert np.array_equal(out, oriented[0:40, 0:40])


def test_apply_prep_crop_clamps_and_min_one_px() -> None:
    """Degenerierte/ueberhaengende Fraktionen liefern einen gültigen, nicht-leeren Slice: ``w=0`` →
    mind. 1 px; ``x+w>1`` → bis an die Leinwandkante."""
    from backend.core.prep import CropRect

    img = _gradient_rgb(60, 60)
    # w=0 → degeneriert, muss mind. 1 px Breite liefern.
    out_zero = apply_prep(img, rotate_deg=0.0, crop=CropRect(x=0.5, y=0.5, w=0.0, h=0.5))
    assert out_zero.shape[0] >= 1 and out_zero.shape[1] >= 1
    # x+w deutlich > 1 → bis an die rechte Kante geklemmt (kein Index-Fehler).
    out_over = apply_prep(img, rotate_deg=0.0, crop=CropRect(x=0.8, y=0.0, w=0.9, h=1.0))
    assert out_over.shape[1] == 60 - int(round(0.8 * 60))  # 60 - 48 = 12
    assert out_over.shape[0] == 60


def test_apply_prep_crop_on_rotated_canvas_shrinks() -> None:
    """Crop auf dem ``lama``-expandierten Frame: Output ist kleiner als die
    expandierte Bounding-Box (Crop greift WYSIWYG auf der gewachsenen
    Leinwand)."""
    from backend.core.prep import CropRect, _rotation_transform

    img = _gradient_rgb(120, 160)
    _m, exp_w, exp_h = _rotation_transform(120, 160, 8.0, expand=True)
    out = apply_prep(
        img,
        rotate_deg=8.0,
        fill_mode="quilting",  # expandiert, braucht keine Pipeline
        crop=CropRect(x=0.25, y=0.25, w=0.5, h=0.5),
    )
    assert out.shape[1] < exp_w and out.shape[0] < exp_h
    assert out.shape[1] == int(round(0.75 * exp_w)) - int(round(0.25 * exp_w))
    assert out.shape[0] == int(round(0.75 * exp_h)) - int(round(0.25 * exp_h))


# --- Fill_mode='lama' + Void-Maske + Eck-Tile ---------------------


class _MockLama:
    """Mock-Pipeline für ``fill_rotation_voids``-Tests.

    Liefert per Default ein Magenta-Tile (255,0,255) gleicher Form wie der
    Input — eindeutig vom Eingabe-Bild unterscheidbar (kein Grau-Wert,
    kein Schwarz-Wert), sodass der Hard-Copy-Pfad strukturell prüfbar ist:
    Pixel mit ``mask==0`` müssen die Original-Pixel zeigen, Pixel mit
    ``mask==255`` müssen die Magenta-Markierung tragen.
    """

    def __init__(self, fill_rgb: tuple[int, int, int] = (255, 0, 255)) -> None:
        self.fill_rgb = fill_rgb
        self.call_count = 0
        self.last_input_shape: tuple[int, int, int] | None = None
        self.last_mask_shape: tuple[int, int] | None = None

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.call_count += 1
        self.last_input_shape = image.shape
        self.last_mask_shape = mask.shape
        out = np.empty_like(image)
        out[:, :] = self.fill_rgb
        return out


def test_apply_prep_reflect_default_unchanged() -> None:
    """``fill_mode='reflect'`` ist Default und bit-identisch zum Pfad.

    Regress-Schutz: ein Aufrufer ohne ``fill_mode``-Argument bekommt exakt das gleiche Ergebnis
    wie. Wir vergleichen mit einem explizit-default-Aufruf (kein Hash gegen Disk, weil
    cv2-Versions-Drift). Bit-Identität zwischen den beiden Aufrufen prüfen wir direkt.
    """
    img = _gradient_rgb(120, 120)
    out_no_arg = apply_prep(img, rotate_deg=3.0)
    out_explicit_reflect = apply_prep(img, rotate_deg=3.0, fill_mode="reflect")
    assert np.array_equal(out_no_arg, out_explicit_reflect)


def test_apply_prep_lama_without_pipeline_raises() -> None:
    """``fill_mode='lama'`` mit ``rotate_deg != 0`` und None-Pipeline → ValueError."""
    img = _gradient_rgb(100, 100)
    with pytest.raises(ValueError, match="lama_pipeline"):
        apply_prep(
            img,
            rotate_deg=5.0,
            fill_mode="lama",
            lama_pipeline=None,
        )


def test_apply_prep_lama_rotate_zero_skips_pipeline() -> None:
    """``fill_mode='lama'`` mit ``rotate_deg == 0`` braucht keine Pipeline.

    Bei rotate=0 gibt es keine Voids — die Funktion muss den Identity-Pfad nehmen und darf bei
    fehlender Pipeline nicht crashen. Schoner-Vertrag für die Route, die ``fill_voids='lama'`` mit
    ``rotate_deg=0`` ohne Modell-Load durchreichen darf.
    """
    img = _gradient_rgb(100, 100)
    out = apply_prep(
        img,
        rotate_deg=0.0,
        fill_mode="lama",
        lama_pipeline=None,
    )
    assert out is img


def test_compute_rotation_void_mask_zero_deg_is_empty() -> None:
    """``rotate_deg == 0`` → Maske komplett ``0`` (keine Voids)."""
    mask = compute_rotation_void_mask((100, 200), rotate_deg=0.0)
    assert mask.shape == (100, 200)
    assert mask.dtype == np.uint8
    assert int(mask.sum()) == 0


def _warped_white_plane(shape: tuple[int, int], rotate_deg: float) -> np.ndarray:
    """Spiegelt den Masken-Warp: weisses Plane via ``_rotation_matrix``,
    ``BORDER_CONSTANT=0``, ``INTER_NEAREST``. Ground-Truth für den Void.
    """
    import cv2

    from backend.core.prep import _rotation_matrix

    h, w = shape
    plane = np.full((h, w), 255, dtype=np.uint8)
    matrix = _rotation_matrix(h, w, rotate_deg)
    return cv2.warpAffine(
        plane,
        matrix,
        (w, h),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )


def test_void_mask_matches_warp() -> None:
    """Maske ist ``255`` exakt dort, wo das gewarpte weiße Plane ``0`` ist (Toleranz 1 px für
    etwaige Saum-Effekte).
    """
    for deg in (1.0, 5.0, 10.0, -7.0):
        shape = (400, 600)  # nicht-quadratisch
        mask = compute_rotation_void_mask(shape, rotate_deg=deg)
        warped = _warped_white_plane(shape, deg)
        assert mask.shape == shape
        assert mask.dtype == np.uint8

        expected = np.where(warped == 0, 255, 0).astype(np.uint8)
        # Pixelgenaue Deckung; INTER_NEAREST ist binär, daher == exakt.
        # Toleranz 1 px über eine 3x3-Dilatation beider Seiten, falls eine
        # cv2-Version am Rand minimal anders quantisiert.
        import cv2

        kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (3, 3))
        mask_grown = cv2.dilate(mask, kernel, iterations=1)
        exp_grown = cv2.dilate(expected, kernel, iterations=1)
        assert (mask <= exp_grown).all(), (
            f"Maske markiert Pixel außerhalb des Voids (rotate_deg={deg})"
        )
        assert (expected <= mask_grown).all(), f"Maske verfehlt Void-Pixel (rotate_deg={deg})"


def test_void_mask_marks_no_valid_pixel() -> None:
    """``mask == 255`` ist strikte Teilmenge von ``{gewarptes Plane == 0}``: kein gültiger
    (nicht-schwarzer) Pixel wird markiert. KEINE Dilatation.
    """
    for deg in (1.0, 5.0, 12.0, -8.0):
        shape = (500, 700)
        mask = compute_rotation_void_mask(shape, rotate_deg=deg)
        warped = _warped_white_plane(shape, deg)
        active = mask == 255
        assert (warped[active] == 0).all(), (
            f"Maske markiert einen gültigen Pixel (rotate_deg={deg})"
        )


def test_compute_rotation_void_mask_rejects_invalid_input() -> None:
    with pytest.raises(ValueError, match="image_shape"):
        compute_rotation_void_mask((0, 100), rotate_deg=5.0)
    with pytest.raises(ValueError, match="rotate_deg"):
        compute_rotation_void_mask((100, 100), rotate_deg=float("nan"))


def test_fill_rotation_voids_outside_mask_bit_identical() -> None:
    """Pixel außerhalb der Maske bleiben bit-identisch zum ``rotated``-Frame.

    Sanity-Property analog ``test_lama_filler.py``: Mock-Pipeline
    überschreibt alle Pixel mit Magenta; die Hard-Copy in
    :func:`fill_rotation_voids` muss die ``mask==0``-Pixel zurück-
    setzen, sodass der Output dort bit-identisch zum Eingabe-``rotated``
    ist.
    """
    img = _gradient_rgb(300, 300)
    mask = compute_rotation_void_mask(img.shape[:2], rotate_deg=5.0)
    pipeline = _MockLama()
    out = fill_rotation_voids(img, mask, pipeline=pipeline)

    assert out.shape == img.shape
    assert out.dtype == np.uint8
    # ``mask == 0``-Pixel sind bit-identisch zum Input.
    inactive = mask == 0
    assert np.array_equal(out[inactive], img[inactive])
    # ``mask == 255``-Pixel tragen die Magenta-Markierung der Mock-Pipeline.
    active = mask == 255
    assert (out[active] == np.array([255, 0, 255], dtype=np.uint8)).all()


def test_plan_void_tiles_covers_and_overlaps() -> None:
    """Das Raster deckt jeden Pixel ab, überlappt ~10 %, und die letzte Box je Achse sitzt bündig an
    der Aussenkante.
    """
    from backend.core.prep import _LAMA_OVERLAP, _LAMA_TILE_PX, _plan_void_tiles

    h, w = 1500, 2000
    tile = _LAMA_TILE_PX
    tiles = _plan_void_tiles(h, w, tile, _LAMA_OVERLAP)

    # Union der Boxen deckt [0,W) x [0,H) vollständig.
    cov = np.zeros((h, w), dtype=bool)
    for x0, y0 in tiles:
        cov[y0 : y0 + tile, x0 : x0 + tile] = True
    assert cov.all(), "Raster lässt Pixel unbedeckt"

    xs = sorted({x for x, _ in tiles})
    ys = sorted({y for _, y in tiles})
    # Erste Box am Ursprung, letzte bündig an der Aussenkante.
    assert xs[0] == 0 and ys[0] == 0
    assert xs[-1] == w - tile
    assert ys[-1] == h - tile
    # Schritt zwischen den ersten beiden Ankern == round(tile*(1-overlap)).
    expected_step = round(tile * (1.0 - _LAMA_OVERLAP))
    assert xs[1] - xs[0] == expected_step
    # Überlappung ~ 10 %.
    overlap_frac = (tile - expected_step) / tile
    assert abs(overlap_frac - _LAMA_OVERLAP) < 0.01


def test_plan_void_tiles_single_anchor_when_small() -> None:
    """Bei span <= tile_px genau ein Anker (0) je Achse."""
    from backend.core.prep import _plan_void_tiles

    assert _plan_void_tiles(300, 400, 512, 0.10) == [(0, 0)]


def test_fill_rotation_voids_no_black_remains() -> None:
    """Nach dem Füllen ist kein ``mask==255``-Pixel mehr reines Schwarz, auch für ein > 1024-px-Bild
    (lückenlose Abdeckung).
    """
    shape = (1200, 1500)  # H x W, beide > 1024 in mind. einer Achse
    img = _gradient_rgb(*shape)
    mask = compute_rotation_void_mask(shape, rotate_deg=8.0)
    # Void-Region schwarz setzen (so wie der BORDER_CONSTANT=0-Warp es tut).
    rotated = img.copy()
    rotated[mask == 255] = 0

    pipeline = _MockLama()  # füllt mit Magenta (255,0,255) — nicht schwarz
    out = fill_rotation_voids(rotated, mask, pipeline=pipeline)

    assert out.shape == img.shape
    active = mask == 255
    assert active.any(), "Test braucht eine nicht-leere Void-Region"
    # Kein einziger Void-Pixel ist nach dem Füllen noch (0,0,0).
    still_black = np.all(out[active] == 0, axis=-1)
    assert not still_black.any(), f"{int(still_black.sum())} Void-Pixel blieben schwarz"


def test_apply_prep_lama_large_image() -> None:
    """2048x2048 @ 8°: läuft, Output-Shape == **expandierte** Bounding-Box (Eck-Erhalt), kein
    schwarzer Rest in der Void-Region.
    """
    from backend.core.prep import _rotation_transform

    img = _gradient_rgb(2048, 2048)
    pipeline = _MockLama()
    out = apply_prep(
        img,
        rotate_deg=8.0,
        fill_mode="lama",
        lama_pipeline=pipeline,
    )
    _matrix, out_w, out_h = _rotation_transform(2048, 2048, 8.0, expand=True)
    assert out.shape == (out_h, out_w, 3)
    assert out.dtype == np.uint8
    # Expansion vergrößert die Leinwand gegenüber dem Input.
    assert out_w > 2048 and out_h > 2048
    mask = compute_rotation_void_mask(img.shape[:2], rotate_deg=8.0, expand=True)
    active = mask == 255
    still_black = np.all(out[active] == 0, axis=-1)
    assert not still_black.any(), "Void-Region enthält nach LaMa noch Schwarz"


def test_apply_prep_lama_preserves_corners_no_clip() -> None:
    """Kernaussage des Eck-Erhalts: im expandierten LaMa-Frame bleibt das **gesamte**
    Original-Rechteck erhalten — es gibt strikt mehr gültige (nicht-Void-) Pixel als im alten
    in-place-Frame, wo die Rechteck-Ecken über die ``W×H``-Leinwand hinaus abgeschnitten wurden.
    """
    img = _gradient_rgb(400, 600)  # nicht-quadratisch, deutlicher Winkel
    pipeline = _MockLama()
    out = apply_prep(
        img,
        rotate_deg=10.0,
        fill_mode="lama",
        lama_pipeline=pipeline,
    )

    mask_expand = compute_rotation_void_mask((400, 600), rotate_deg=10.0, expand=True)
    mask_inplace = compute_rotation_void_mask((400, 600), rotate_deg=10.0)
    assert out.shape == (*mask_expand.shape, 3)

    valid_expand = int((mask_expand == 0).sum())
    valid_inplace = int((mask_inplace == 0).sum())
    # Eck-Erhalt: mehr gültige Pixel als in-place; und praktisch die volle
    # Original-Fläche (W*H) bleibt erhalten (sub-pixel-Rundung am Rand).
    assert valid_expand > valid_inplace
    assert valid_expand >= int(400 * 600 * 0.99)


def test_apply_prep_lama_small_image_padded() -> None:
    """600x400-Eingang mit ``rotate_deg=5`` und Mock-Pipeline crasht nicht.

    Edge Case: H=400 < 512, also brauchen alle Tiles vertikales
    BORDER_REFLECT_101-Padding. Output-Shape == Input-Shape, dtype
    unverändert. Mock-Pipeline wird mindestens einmal aufgerufen.
    """
    from backend.core.prep import _rotation_transform

    img = _gradient_rgb(400, 600)
    pipeline = _MockLama()
    out = apply_prep(
        img,
        rotate_deg=5.0,
        fill_mode="lama",
        lama_pipeline=pipeline,
    )
    # Output ist der expandierte Frame (Eck-Erhalt), nicht (400,600).
    _matrix, out_w, out_h = _rotation_transform(400, 600, 5.0, expand=True)
    assert out.shape == (out_h, out_w, 3)
    assert out.dtype == np.uint8
    assert pipeline.call_count >= 1
    # H < 512 → alle Tiles brauchen vertikales Padding auf 512².
    assert pipeline.last_input_shape == (512, 512, 3)


def test_apply_prep_lama_hard_copies_content_outside_void() -> None:
    """Hard-Copy-Property im **expandierten** LaMa-Frame.

    In der ``mask == 0``-Region (gültiger gedrehter Inhalt) muss der
    ``lama``-Pfad bit-identisch zum ``BORDER_CONSTANT=0``-gewarpten Frame
    sein — die LaMa-Pipeline (hier Magenta-Mock) darf dort nichts
    verändern. Wir rekonstruieren den erwarteten Frame mit **derselben**
    :func:`_rotation_transform`-Geometrie (expand=True), die ``apply_prep``
    intern nutzt, sodass Mask und Frame deckungsgleich sind.
    """
    import cv2

    from backend.core.prep import _rotation_transform

    img = _gradient_rgb(800, 800)
    pipeline = _MockLama()
    out_lama = apply_prep(
        img,
        rotate_deg=4.0,
        fill_mode="lama",
        lama_pipeline=pipeline,
    )

    matrix, out_w, out_h = _rotation_transform(800, 800, 4.0, expand=True)
    rotated_const = cv2.warpAffine(
        img,
        matrix,
        (out_w, out_h),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    mask = compute_rotation_void_mask((800, 800), rotate_deg=4.0, expand=True)
    inside = mask == 0
    assert np.array_equal(out_lama[inside], rotated_const[inside]), (
        "Pixel außerhalb der Void-Maske dürfen vom LaMa-Pfad nicht "
        "verändert werden (Hard-Copy-Property)"
    )


# --- Fill_mode='mirror' (Spiegel-Kontext) -------------------------


def test_mirror_pad_margin_diagnose_anchor() -> None:
    """Beispielwerte: 4° / 1200 px -> Tiefe 84, Margin 180 px."""
    from backend.core.prep import _mirror_pad_margin, _triangle_depth_px

    depth = _triangle_depth_px(1200, 1200, 4.0)
    assert round(depth) == 84  # 1200*sin(4°)*cos(4°)
    assert _mirror_pad_margin(1200, 1200, 4.0) == 84 + 96  # Tiefe + Reserve


def test_mirror_pad_margin_adaptive_grows_with_angle() -> None:
    """Größerer Winkel (bis 45°) -> größerer Margin (mehr Eck-Tiefe)."""
    from backend.core.prep import _mirror_pad_margin

    m_small = _mirror_pad_margin(2000, 2000, 2.0)
    m_large = _mirror_pad_margin(2000, 2000, 30.0)
    assert m_large > m_small


def test_mirror_pad_margin_clamped_to_dim_minus_one() -> None:
    """Bei kleinem Bild + grossem Winkel wird auf ``min(H,W)-1`` geklemmt
    (BORDER_REFLECT_101 kann höchstens dim-1 px spiegeln).
    """
    from backend.core.prep import _mirror_pad_margin

    # 40x40 @ 30°: Tiefe ~17, +96 = 113 >> 39 -> geklemmt auf 39.
    assert _mirror_pad_margin(40, 40, 30.0) == 39


def test_compute_mirror_void_mask_zero_deg_is_empty() -> None:
    """``rotate_deg == 0`` -> Maske komplett ``0``, Shape ``(H, W)``."""
    mask = compute_mirror_void_mask((120, 200), rotate_deg=0.0)
    assert mask.shape == (120, 200)
    assert mask.dtype == np.uint8
    assert int(mask.sum()) == 0


def test_compute_mirror_void_mask_marks_corners_not_center() -> None:
    """Die Maske markiert die Fenster-Ecken (Eck-Dreiecke) und lässt die
    Fenster-Mitte (S0-Inneres) frei — strukturelle Kernaussage.
    """
    from backend.core.prep import _plan_mirror_fill

    h, w = 600, 800
    deg = 6.0
    mask = compute_mirror_void_mask((h, w), rotate_deg=deg)
    plan = _plan_mirror_fill(h, w, deg)
    assert mask.shape == (plan.padded_h, plan.padded_w)
    assert (mask == 255).any(), "Maske muss Eck-Dreiecke markieren"

    cx = plan.crop_x + plan.out_w // 2
    cy = plan.crop_y + plan.out_h // 2
    # Fenster-Zentrum (tief im Original) ist nie Void.
    assert mask[cy, cx] == 0

    # Jede der vier Fenster-Ecken liegt in einem Eck-Dreieck -> markiert.
    for ey, ex in (
        (plan.crop_y + 1, plan.crop_x + 1),
        (plan.crop_y + 1, plan.crop_x + plan.out_w - 2),
        (plan.crop_y + plan.out_h - 2, plan.crop_x + 1),
        (plan.crop_y + plan.out_h - 2, plan.crop_x + plan.out_w - 2),
    ):
        assert mask[ey, ex] == 255, f"Fenster-Ecke ({ey},{ex}) nicht markiert"


def test_compute_mirror_void_mask_void_within_window() -> None:
    """Kein markiertes Pixel liegt außerhalb des Rück-Crop-Fensters
    (Füllung aufs Crop-Fenster begrenzt).
    """
    from backend.core.prep import _plan_mirror_fill

    h, w = 500, 700
    deg = 7.0
    mask = compute_mirror_void_mask((h, w), rotate_deg=deg)
    plan = _plan_mirror_fill(h, w, deg)

    window = np.zeros_like(mask, dtype=bool)
    window[
        plan.crop_y : plan.crop_y + plan.out_h,
        plan.crop_x : plan.crop_x + plan.out_w,
    ] = True
    assert not (mask[~window] == 255).any(), "Void außerhalb des Fensters"


def test_compute_mirror_void_mask_rejects_invalid_input() -> None:
    with pytest.raises(ValueError, match="image_shape"):
        compute_mirror_void_mask((0, 100), rotate_deg=5.0)
    with pytest.raises(ValueError, match="rotate_deg"):
        compute_mirror_void_mask((100, 100), rotate_deg=float("nan"))


def test_apply_prep_mirror_without_pipeline_raises() -> None:
    """``fill_mode='mirror'`` mit ``rotate_deg != 0`` ohne Pipeline -> ValueError."""
    img = _gradient_rgb(100, 100)
    with pytest.raises(ValueError, match="lama_pipeline"):
        apply_prep(
            img,
            rotate_deg=5.0,
            fill_mode="mirror",
            lama_pipeline=None,
        )


def test_apply_prep_mirror_rotate_zero_skips_pipeline() -> None:
    """``mirror`` mit ``rotate_deg == 0`` braucht keine Pipeline (Identity)."""
    img = _gradient_rgb(100, 100)
    out = apply_prep(
        img,
        rotate_deg=0.0,
        fill_mode="mirror",
        lama_pipeline=None,
    )
    assert out is img


def test_apply_prep_mirror_shape_matches_lama() -> None:
    from backend.core.prep import _rotation_transform

    img = _gradient_rgb(600, 800)
    pipeline = _MockLama()
    out = apply_prep(
        img,
        rotate_deg=6.0,
        fill_mode="mirror",
        lama_pipeline=pipeline,
    )
    _m, out_w, out_h = _rotation_transform(600, 800, 6.0, expand=True)
    assert out.shape == (out_h, out_w, 3)
    assert out.dtype == np.uint8


def test_apply_prep_mirror_fills_corner_triangles() -> None:
    """Im Output sind die Eck-Dreiecke gefüllt (Mock-Magenta), nicht
    schwarz — der beidseitige Kontext + Füllung + Crop greifen.
    """
    from backend.core.prep import _plan_mirror_fill, _rotation_transform

    h, w, deg = 600, 800, 6.0
    img = _gradient_rgb(h, w)
    pipeline = _MockLama()
    out = apply_prep(
        img,
        rotate_deg=deg,
        fill_mode="mirror",
        lama_pipeline=pipeline,
    )
    _m, out_w, out_h = _rotation_transform(h, w, deg, expand=True)
    assert out.shape == (out_h, out_w, 3)

    # Void-Maske aufs Crop-Fenster zurückschneiden -> Active-Region im Output.
    full_mask = compute_mirror_void_mask((h, w), rotate_deg=deg)
    plan = _plan_mirror_fill(h, w, deg)
    win_mask = full_mask[
        plan.crop_y : plan.crop_y + out_h,
        plan.crop_x : plan.crop_x + out_w,
    ]
    active = win_mask == 255
    assert active.any(), "Test braucht eine nicht-leere Eck-Dreieck-Region"
    # Gefüllte Pixel tragen die Mock-Magenta-Markierung, keiner ist schwarz.
    assert (out[active] == np.array([255, 0, 255], dtype=np.uint8)).all()
    assert not np.all(out[active] == 0, axis=-1).any()


# --- Multi-Scale für tiefe Voids (groß×groß-Winkel) ------------


def test_multiscale_zoom_flat_void_is_identity() -> None:
    """Flacher Void (Tiefe <= Sweetspot) -> s = 1. Auch die degenerierte Tiefe 0 -> s = 1."""
    from backend.core.prep import (
        _LAMA_TILE_PX,
        _MULTISCALE_TARGET_VOID_FRAC,
        _multiscale_zoom,
    )

    target = _MULTISCALE_TARGET_VOID_FRAC * _LAMA_TILE_PX
    assert _multiscale_zoom(0.0) == 1.0
    assert _multiscale_zoom(target * 0.5) == 1.0
    assert _multiscale_zoom(target) == 1.0


def test_multiscale_zoom_deep_void_hits_sweetspot() -> None:
    """Tiefer Void -> s < 1, so gewählt dass die **grobe** Tiefe ~ target
    wird (``s * D == target``).
    """
    from backend.core.prep import (
        _LAMA_TILE_PX,
        _MULTISCALE_TARGET_VOID_FRAC,
        _multiscale_zoom,
    )

    target = _MULTISCALE_TARGET_VOID_FRAC * _LAMA_TILE_PX
    depth = 673.0  # realer 03_80x40-Apex
    s = _multiscale_zoom(depth)
    assert 0.0 < s < 1.0
    assert s * depth == pytest.approx(target)


def test_composite_void_pixels_hard_copy() -> None:
    """S0-Pixel (mask==0) bleiben bit-identisch zu ``sharp``; nur Void-Pixel
    (mask==255) kommen aus ``filled``. Input wird nicht mutiert, Output ist
    contiguous.
    """
    from backend.core.prep import _composite_void_pixels

    sharp = np.full((10, 12, 3), 30, dtype=np.uint8)
    filled = np.full((10, 12, 3), 200, dtype=np.uint8)
    void = np.zeros((10, 12), dtype=np.uint8)
    void[3:7, 4:9] = 255
    sharp_before = sharp.copy()

    out = _composite_void_pixels(sharp, filled, void)

    active = void == 255
    assert (out[active] == 200).all()
    assert (out[~active] == 30).all()
    assert np.array_equal(sharp, sharp_before)  # kein In-place auf Input
    assert out.flags["C_CONTIGUOUS"]


def test_apply_prep_mirror_deep_void_multiscale_fills_no_crash() -> None:
    """groß×groß-Winkel-Fall (Tiefe > Schwelle): Multi-Scale greift
    automatisch. Kein Crash, **keine**
    Warnung mehr, Shape deckungsgleich zur ``lama``-Box, Void gefüllt
    (kein toter schwarzer Block).
    """
    import warnings

    from backend.core.prep import (
        _MIRROR_MAX_TRIANGLE_DEPTH_PX,
        _plan_mirror_fill,
        _rotation_transform,
        _triangle_depth_px,
    )

    # 2000 px @ 30°: Tiefe = 2000*sin30*cos30 = 866 px >> 350.
    h = w = 2000
    deg = 30.0
    assert _triangle_depth_px(h, w, deg) > _MIRROR_MAX_TRIANGLE_DEPTH_PX
    img = _gradient_rgb(h, w)
    pipeline = _MockLama()

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # Kein warnings.warn mehr
        out = apply_prep(
            img,
            rotate_deg=deg,
            fill_mode="mirror",
            lama_pipeline=pipeline,
        )

    _m, out_w, out_h = _rotation_transform(h, w, deg, expand=True)
    assert out.shape == (out_h, out_w, 3)
    assert out.dtype == np.uint8

    # Void-Region im Output ist gefüllt — kein Pixel komplett schwarz.
    full_mask = compute_mirror_void_mask((h, w), rotate_deg=deg)
    plan = _plan_mirror_fill(h, w, deg)
    win_mask = full_mask[
        plan.crop_y : plan.crop_y + out_h,
        plan.crop_x : plan.crop_x + out_w,
    ]
    active = win_mask == 255
    assert active.any()
    assert not np.all(out[active] == 0, axis=-1).any()


def test_apply_prep_mirror_deep_void_multiscale_deterministic() -> None:
    """Determinismus: INTER_AREA/INTER_CUBIC sind deterministisch -> zwei Läufe bit-identisch."""
    h = w = 2000
    deg = 30.0
    img = _gradient_rgb(h, w)
    kwargs = dict(rotate_deg=deg, fill_mode="mirror")

    out_a = apply_prep(img, lama_pipeline=_MockLama(), **kwargs)
    out_b = apply_prep(img, lama_pipeline=_MockLama(), **kwargs)
    assert np.array_equal(out_a, out_b)


# --- Fill_mode='quilting' (Image-Quilting-Eckenfüller) ------------


def test_quilt_patch_params_strictly_below_source() -> None:
    """``patch_px < min(H, W)`` (matchTemplate-Constraint) und
    ``0 < overlap_px < patch_px`` — auch für kleine Bilder.
    """
    from backend.core.prep import _quilt_patch_params

    for h, w in ((2000, 640), (640, 2000), (200, 260), (40, 64), (20, 20)):
        patch_px, overlap_px = _quilt_patch_params(h, w)
        assert patch_px < min(h, w), f"patch_px {patch_px} >= source {(h, w)}"
        assert 0 < overlap_px < patch_px


def test_quilt_patch_params_tiny_image_raises() -> None:
    """Degenerierte Mini-Kanten (<= 2 px) → sprechende ``ValueError`` (API 400)
    statt eines rohen cv2-Crashs (500) im nachgelagerten Min-Cut.
    """
    import pytest

    from backend.core.prep import _quilt_patch_params

    for h, w in ((2, 2), (1, 1), (2, 64), (1, 500)):
        with pytest.raises(ValueError, match="zu klein"):
            _quilt_patch_params(h, w)


def test_quilt_patch_params_large_image_uses_target() -> None:
    """Auf realen (großen) Marmoren ist die Patchgröße die Ziel-Konstante."""
    from backend.core.prep import _QUILT_PATCH_PX, _quilt_patch_params

    patch_px, _ = _quilt_patch_params(1920, 640)
    assert patch_px == _QUILT_PATCH_PX  # min(H,W)=640 > 256 -> volle 256 px


def test_apply_prep_quilting_no_pipeline_needed() -> None:
    """``fill_mode='quilting'`` mit ``rotate_deg != 0`` braucht **keine**
    Pipeline (anders als lama/mirror) — kein ValueError, echtes Resultat.
    """
    img = _gradient_rgb(200, 260)
    out = apply_prep(img, rotate_deg=8.0, fill_mode="quilting")
    assert out.dtype == np.uint8
    assert out.ndim == 3 and out.shape[2] == 3


def test_apply_prep_quilting_rotate_zero_identity() -> None:
    """``quilting`` mit ``rotate_deg == 0`` -> Identity (Original, kein Quilting)."""
    img = _gradient_rgb(120, 120)
    out = apply_prep(img, rotate_deg=0.0, fill_mode="quilting")
    assert out is img


def test_apply_prep_quilting_shape_matches_lama() -> None:
    from backend.core.prep import _rotation_transform

    h, w, deg = 200, 260, 8.0
    img = _gradient_rgb(h, w)
    out = apply_prep(img, rotate_deg=deg, fill_mode="quilting")
    _m, out_w, out_h = _rotation_transform(h, w, deg, expand=True)
    assert out.shape == (out_h, out_w, 3)
    assert out.dtype == np.uint8


def test_apply_prep_quilting_fills_void_no_black() -> None:
    from backend.core.prep import _plan_mirror_fill, _rotation_transform

    h, w, deg = 200, 260, 8.0
    img = _gradient_rgb(h, w)
    out = apply_prep(img, rotate_deg=deg, fill_mode="quilting")

    full_mask = compute_mirror_void_mask((h, w), rotate_deg=deg)
    plan = _plan_mirror_fill(h, w, deg)
    _m, out_w, out_h = _rotation_transform(h, w, deg, expand=True)
    win_mask = full_mask[
        plan.crop_y : plan.crop_y + out_h,
        plan.crop_x : plan.crop_x + out_w,
    ]
    active = win_mask == 255
    assert active.any(), "Test braucht eine nicht-leere Eck-Dreieck-Region"
    still_black = np.all(out[active] == 0, axis=-1)
    assert not still_black.any(), f"{int(still_black.sum())} Void-Pixel blieben schwarz"


def test_apply_prep_quilting_deterministic() -> None:
    img = _gradient_rgb(200, 260)
    kwargs = dict(rotate_deg=8.0, fill_mode="quilting")
    out_a = apply_prep(img, quilting_seed=0, **kwargs)
    out_b = apply_prep(img, quilting_seed=0, **kwargs)
    assert np.array_equal(out_a, out_b)


def test_apply_prep_quilting_seed_changes_output() -> None:
    """Verschiedener Seed -> verschiedene Füllung (Tolerance-Sampling zieht
    andere Patches) — belegt, dass der Seed wirklich greift.
    """
    img = _gradient_rgb(200, 260)
    kwargs = dict(rotate_deg=8.0, fill_mode="quilting")
    out_0 = apply_prep(img, quilting_seed=0, **kwargs)
    out_7 = apply_prep(img, quilting_seed=7, **kwargs)
    assert not np.array_equal(out_0, out_7)


def test_apply_prep_quilting_progress_callback_monotonic() -> None:
    """Der ``progress_callback`` meldet ``(done, total)`` monoton: konstantes ``total > 0``, ``done``
    läuft 1..total, letzter Tick trifft ``(total, total)``. Beleg für einen echten
    Fortschrittsbalken.
    """
    img = _gradient_rgb(200, 260)
    calls: list[tuple[int, int]] = []
    apply_prep(
        img,
        rotate_deg=8.0,
        fill_mode="quilting",
        progress_callback=lambda done, total: calls.append((done, total)),
    )
    assert calls, "Callback wurde nie gerufen"
    totals = {t for _d, t in calls}
    assert totals == {len(calls)}, f"total inkonsistent / != Tick-Anzahl: {totals}"
    dones = [d for d, _t in calls]
    assert dones == list(range(1, len(calls) + 1)), "done nicht monoton 1..total"
    assert calls[-1] == (len(calls), len(calls)), "letzter Tick != (total, total)"


def test_apply_prep_quilting_progress_callback_no_pixel_effect() -> None:
    """Der Fortschritts-Callback ist rein beobachtend: das Resultat ist bit-identisch zum Lauf ohne
    Callback (Golden-Hash-Garantie bleibt).
    """
    img = _gradient_rgb(200, 260)
    out_with = apply_prep(
        img,
        rotate_deg=8.0,
        fill_mode="quilting",
        quilting_seed=3,
        progress_callback=lambda _d, _t: None,
    )
    out_without = apply_prep(img, rotate_deg=8.0, fill_mode="quilting", quilting_seed=3)
    assert np.array_equal(out_with, out_without)


def test_apply_prep_quilting_does_not_touch_reflect() -> None:
    img = _gradient_rgb(120, 120)
    out_default = apply_prep(img, rotate_deg=3.0)
    out_reflect = apply_prep(img, rotate_deg=3.0, fill_mode="reflect")
    assert np.array_equal(out_default, out_reflect)


#: Golden-Hash des **kanonischen Quilting-Komposits** (vor dem Vorwärts-Lanczos-Warp). Bewusst auf
#: das Komposit statt den finalen Output: das Komposit ist cv2-versions-stabil (nur matchTemplate +
#: Min-Cut + Hard-Copy, kein INTER_LANCZOS4), der finale Warp unterliegt der bekannten
#: Lanczos-Drift. Echter Determinismus-Beleg für den Quilting-Pfad, anders als der
#: LaMa-Pfad, der keinen Golden hat. Bei **bewusster** Algorithmus-Änderung neu erzeugen.
_QUILT_VOID_GOLDEN_HASH = "203b41a9f1f380f2a56399a591015b5ad715b8a98f9853e87869b701af242e5d"


def test_quilting_void_canonical_golden() -> None:
    import hashlib

    import cv2

    from backend.core.prep import (
        _plan_mirror_fill,
        _quilt_fill_canonical,
        _quilt_patch_params,
    )

    h, w, deg, seed = 200, 260, 8.0, 0
    img = _gradient_rgb(h, w)
    patch_px, overlap_px = _quilt_patch_params(h, w)
    plan = _plan_mirror_fill(h, w, deg)
    m = plan.margin
    padded = cv2.copyMakeBorder(img, m, m, m, m, borderType=cv2.BORDER_REFLECT_101)
    void_pad = compute_mirror_void_mask((h, w), rotate_deg=deg)
    inv = cv2.invertAffineTransform(plan.matrix)
    void_canonical = cv2.warpAffine(
        void_pad,
        inv,
        (w + 2 * m, h + 2 * m),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    composite = _quilt_fill_canonical(
        padded,
        void_canonical,
        np.ascontiguousarray(img),
        margin=m,
        orig_h=h,
        orig_w=w,
        patch_px=patch_px,
        overlap_px=overlap_px,
        seed=seed,
    )
    actual = hashlib.sha256(composite.tobytes()).hexdigest()
    assert actual == _QUILT_VOID_GOLDEN_HASH, (
        f"Quilting-Void-Golden-Mismatch\n  erwartet: {_QUILT_VOID_GOLDEN_HASH}\n"
        f"  tatsächlich: {actual}\n"
        "Bei bewusster Algorithmus-Änderung den Konstanten-Wert neu setzen."
    )
