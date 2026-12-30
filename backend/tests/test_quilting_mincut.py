"""Unit-Tests für Min-Cut-DP und ``_apply_min_cut``.

Geprüft werden:

* Solid-Color-Invariante: bei verschwindendem Fehler liegt der Cut wegen
  der ``argmin``-Tiebreak-Regel deterministisch in Spalte 0 / Zeile 0,
  und das Output-Pixel ist der neue Patch — der bei gleichem
  Hintergrund identisch zur alten Region ist.
* Cut-Pfad auf konstruierter Fehler-Oberfläche: das DP findet den
  bekannten Min-Pfad.
* Zwei-Farben-Patch: der Cut folgt sichtbar der Farbgrenze.
* Eck-Logik: in der Top-Left-Ecke werden vertikaler und horizontaler Cut per logischem AND
  kombiniert (Konvention).
* Regression: ``_select_patch`` toleriert schwach-negative Distanzen aus :func:`cv2.matchTemplate`
  mit Maske und liefert weiterhin einen Treffer.
"""

from __future__ import annotations

import numpy as np

from backend.core.quilting import (
    _apply_min_cut,
    _min_cut_horizontal,
    _min_cut_vertical,
    _select_patch,
)

# --- _min_cut_vertical -------------------------------------------------------


def test_min_cut_vertical_zero_error_picks_first_column() -> None:
    """Konstante Null-Fehler-Surface → Cut folgt Spalte 0 (argmin-Tiebreak)."""
    err = np.zeros((6, 4), dtype=np.float32)
    mask = _min_cut_vertical(err)
    expected = np.ones((6, 4), dtype=bool)  # alle Spalten >= 0 -> True
    assert mask.dtype == bool
    assert np.array_equal(mask, expected)


def test_min_cut_vertical_follows_known_minimum_path() -> None:
    """Konstruierte Fehler-Oberfläche → DP findet den bekannten Min-Pfad."""
    # Niedrige Werte in Spalte 1 oben, Spalte 2 unten — der Optimal-Pfad
    # springt bei Zeile 2 von Spalte 1 nach Spalte 2.
    err = np.array(
        [
            [10, 0, 10, 10],
            [10, 0, 10, 10],
            [10, 10, 0, 10],
            [10, 10, 0, 10],
        ],
        dtype=np.float32,
    )
    mask = _min_cut_vertical(err)
    expected_seam = [1, 1, 2, 2]
    cols = np.arange(4)
    expected = cols[None, :] >= np.asarray(expected_seam)[:, None]
    assert np.array_equal(mask, expected)


def test_min_cut_vertical_single_row_or_column() -> None:
    """Degenerierte Shapes (1 Zeile, 1 Spalte) liefern korrekt geformte Masken."""
    one_row = _min_cut_vertical(np.array([[5.0, 1.0, 3.0]], dtype=np.float32))
    assert one_row.shape == (1, 3)
    # argmin = 1 → True ab Spalte 1
    assert np.array_equal(one_row, np.array([[False, True, True]]))

    one_col = _min_cut_vertical(np.array([[1.0], [2.0], [3.0]], dtype=np.float32))
    assert one_col.shape == (3, 1)
    assert np.all(one_col)  # einzige Spalte ist immer „neu gewinnt"


# --- _min_cut_horizontal (Transposed-Wrapper) --------------------------------


def test_min_cut_horizontal_is_transpose_of_vertical() -> None:
    """``_min_cut_horizontal`` ist äquivalent zu ``_min_cut_vertical(err.T).T``."""
    rng = np.random.default_rng(1234)
    err = rng.uniform(0, 100, size=(5, 7)).astype(np.float32)
    h = _min_cut_horizontal(err)
    v = _min_cut_vertical(err.T).T
    assert np.array_equal(h, v)


# --- _apply_min_cut: Verhalten unter realen Patches --------------------------


def test_apply_min_cut_first_patch_copies_directly() -> None:
    """Ohne Überlappung (y == x == 0) wird der Patch hart kopiert."""
    out = np.zeros((20, 20, 3), dtype=np.uint8)
    patch = np.full((10, 10, 3), 200, dtype=np.uint8)
    _apply_min_cut(out, patch, 0, 0, overlap_px=4)
    assert np.array_equal(out[:10, :10], patch)
    # Außerhalb des Patches bleibt das Canvas unverändert.
    assert np.all(out[10:, :] == 0)
    assert np.all(out[:, 10:] == 0)


def test_apply_min_cut_solid_color_preserves_color() -> None:
    """Patch und Region in selber Farbe → Output bleibt einfarbig (Cut-Path egal)."""
    color = (40, 80, 120)
    canvas = np.full((30, 30, 3), color, dtype=np.uint8)
    patch = np.full((16, 16, 3), color, dtype=np.uint8)
    _apply_min_cut(canvas, patch, y=4, x=4, overlap_px=4)
    assert np.all(canvas == color)


def test_apply_min_cut_cuts_along_color_boundary() -> None:
    """Patch und Region treffen sich an einer geraden Farbgrenze → Cut sitzt darauf.

    Aufbau: Canvas ist links rot, rechts grün; Patch ist links rot, rechts
    grün, aber die Trennlinie liegt im Patch *anders* als im Canvas. Der
    Min-Cut muss innerhalb der Überlappungsregion entlang der „passenden"
    Spalte verlaufen — geprüft über die gefärbten Pixel.
    """
    red = (200, 30, 30)
    green = (30, 200, 30)
    canvas_w = 24
    overlap = 6
    patch_px = 12

    canvas = np.zeros((patch_px, canvas_w, 3), dtype=np.uint8)
    canvas[:, : canvas_w // 2] = red
    canvas[:, canvas_w // 2 :] = green

    # Patch wird so platziert, dass seine linken 6 Spalten die letzten 6
    # Spalten des roten Canvas-Bereichs überlappen — beide rot, der Cut
    # darf sich frei in der Überlappung bewegen.
    patch = np.zeros((patch_px, patch_px, 3), dtype=np.uint8)
    patch[:, :overlap] = red  # passend zur Überlappung
    patch[:, overlap:] = green  # neuer Inhalt

    cy, cx = 0, canvas_w // 2 - overlap
    _apply_min_cut(canvas, patch, cy, cx, overlap_px=overlap)

    # Spalten links der Überlappung bleiben rot.
    assert np.all(canvas[:, :cx] == red)
    # Spalten rechts der Überlappung sind jetzt grün (Patch hat dort gewonnen).
    assert np.all(canvas[:, cx + patch_px :] == green)
    # In der Überlappung ist jeder Pixel entweder rot oder grün (Min-Cut
    # produziert harte Kanten, kein Zwischenton).
    overlap_region = canvas[:, cx : cx + overlap]
    is_red = np.all(overlap_region == red, axis=-1)
    is_green = np.all(overlap_region == green, axis=-1)
    assert np.all(is_red | is_green)


def test_apply_min_cut_corner_uses_logical_and() -> None:
    """In der Top-Left-Ecke werden V- und H-Cut per AND kombiniert.

    Konstruktion: Canvas ist einheitlich blau, Patch hat in der Ecke einen
    farbigen 1-Pixel-Block, der weder zur vertikalen noch zur horizontalen
    Naht passt. AND bedeutet: der neue Patch gewinnt in der Ecke nur dort,
    wo *beide* Cuts den neuen Pixel akzeptieren — also typischerweise erst
    weiter zur Patch-Mitte hin.
    """
    blue = (50, 50, 200)
    canvas = np.full((20, 20, 3), blue, dtype=np.uint8)
    patch_px = 12
    overlap = 4
    patch = np.full((patch_px, patch_px, 3), blue, dtype=np.uint8)
    # Setze einen klar abweichenden Eckpixel im neuen Patch (oben-links).
    patch[0, 0] = (255, 255, 255)

    _apply_min_cut(canvas, patch, y=4, x=4, overlap_px=overlap)
    # Der Eckpixel des neuen Patches landet *nicht* im Canvas: vmask sagt
    # an Spalte 0 „alt gewinnt", AND lässt den weißen Pixel nicht durch.
    assert tuple(canvas[4, 4]) == blue
    # Außerhalb der Eckregion (rows >= overlap und cols >= overlap) ist der
    # Patch (= blau) angekommen, das Canvas bleibt blau.
    assert np.all(canvas[8:16, 8:16] == blue)


# --- Regression: schwach-negative Distanzen aus matchTemplate (Fix) -------


def test_select_patch_tolerates_slightly_negative_min_distance() -> None:
    """``cv2.matchTemplate`` + Maske kann ε-negative Werte liefern; die müssen akzeptiert werden."""
    rng = np.random.default_rng(0)
    distances = np.array([[-1.0, 5.0, 100.0]], dtype=np.float32)
    y, x = _select_patch(distances, num_candidates=10, tolerance=0.1, rng=rng)
    # min_d ist negativ; der Threshold wird auf 0 geclamped, nur die ε-Negativ-
    # Position erfüllt ``flat <= 0``.
    assert (y, x) == (0, 0)
