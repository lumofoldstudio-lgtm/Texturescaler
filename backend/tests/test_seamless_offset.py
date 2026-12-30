"""Tests für :mod:`backend.core.seamless_offset`.

Konventionen:

* ``apply_offset ∘ apply_offset = id`` gilt nur für **gerade** Dimensionen
  — alle Tests dazu nutzen Größen, die durch 2 teilbar sind (siehe
  Docstring von :func:`backend.core.seamless_offset.undo_offset`).
* ``apply_offset ∘ undo_offset = id`` gilt für beliebige Dimensionen
  (np.roll ist exakt invertierbar).
* Maske-Pixelzahl folgt der Formel ``sw_y * W + H * sw_x - sw_y * sw_x``
  mit ``sw_y = round(H * pct)`` und ``sw_x = round(W * pct)``.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from backend.core import seamless_offset
from backend.core.seamless_offset import (
    DEFAULT_MASTER_PX,
    DEFAULT_SEAM_WIDTH_PCT,
    DEFAULT_SEAM_WIDTH_PX,
    MAX_ASPECT,
    MAX_SEAM_WIDTH_PCT,
    MAX_SEAM_WIDTH_PX,
    MAX_SIDE_PX,
    MIN_SEAM_WIDTH_PCT,
    MIN_SEAM_WIDTH_PX,
    MIN_SIDE_PX,
    MULTIPLE_OF,
    OffsetError,
    _clamp,
    _compute_target_size,
    _resize_to_target,
    _round_to_multiple,
    _validate_hyperparams,
    _validate_sample,
    _validate_source_cm,
    apply_offset,
    compute_offset_mask,
    generate_seamless_tile,
    undo_offset,
)

# --- apply_offset / undo_offset Inverse-Properties ---------------------------


@pytest.mark.parametrize("shape", [(64, 64), (128, 256), (1024, 1024), (256, 1024)])
def test_apply_then_undo_is_identity(shape: tuple[int, int]) -> None:
    rng = np.random.default_rng(42)
    img = rng.integers(0, 256, size=(*shape, 3), dtype=np.uint8)
    restored = undo_offset(apply_offset(img))
    assert np.array_equal(restored, img)


@pytest.mark.parametrize("shape", [(64, 64), (128, 256), (1024, 1024)])
def test_apply_twice_is_identity_for_even_dims(shape: tuple[int, int]) -> None:
    """Bei geraden H und W gilt apply ∘ apply = id (Roll um 2·H/2 = H ≡ 0)."""
    rng = np.random.default_rng(0)
    img = rng.integers(0, 256, size=(*shape, 3), dtype=np.uint8)
    twice = apply_offset(apply_offset(img))
    assert np.array_equal(twice, img)


def test_apply_offset_preserves_dtype_and_shape() -> None:
    img_uint8 = np.zeros((128, 256, 3), dtype=np.uint8)
    img_float32 = np.zeros((128, 256, 3), dtype=np.float32)
    img_gray = np.zeros((128, 256), dtype=np.uint8)
    assert apply_offset(img_uint8).dtype == np.uint8
    assert apply_offset(img_uint8).shape == img_uint8.shape
    assert apply_offset(img_float32).dtype == np.float32
    assert apply_offset(img_gray).shape == img_gray.shape


def test_apply_offset_shifts_corners_to_center() -> None:
    """Die linke obere Ecke des Originals landet nach Offset in der Bildmitte."""
    img = np.zeros((64, 64), dtype=np.uint8)
    img[0, 0] = 255  # einzelner heller Pixel in der Ecke
    shifted = apply_offset(img)
    assert shifted[32, 32] == 255
    # … und in der Ecke ist jetzt 0
    assert shifted[0, 0] == 0


def test_undo_offset_inverse_for_odd_dims() -> None:
    """apply ∘ undo = id auch bei ungeraden Dimensionen — np.roll invertierbar."""
    rng = np.random.default_rng(7)
    img = rng.integers(0, 256, size=(63, 65, 3), dtype=np.uint8)
    assert np.array_equal(undo_offset(apply_offset(img)), img)


# --- compute_offset_mask -----------------------------------------------------


def test_compute_offset_mask_default_returns_uint8_with_correct_shape() -> None:
    mask = compute_offset_mask((1024, 1024))
    assert mask.dtype == np.uint8
    assert mask.shape == (1024, 1024)


def test_compute_offset_mask_values_only_0_or_255() -> None:
    mask = compute_offset_mask((512, 768), seam_width_pct=0.10)
    uniq = np.unique(mask)
    assert set(uniq.tolist()).issubset({0, 255})


@pytest.mark.parametrize(
    ("shape", "pct", "expected_pixels"),
    [
        # 1024² @ 8%: sw=82 → 82*1024 + 1024*82 - 82*82 = 161212
        ((1024, 1024), 0.08, 161212),
        # 1024² @ 4% (min): sw=41 → 41*1024*2 - 41² = 82287
        ((1024, 1024), 0.04, 82287),
        # 1024² @ 15% (max): sw=154 → 154*1024*2 - 154² = 291676
        ((1024, 1024), 0.15, 291676),
        # 512x768 @ 8%: sw_y=41, sw_x=61 → 41*768 + 512*61 - 41*61 = 60219
        ((512, 768), 0.08, 60219),
    ],
)
def test_compute_offset_mask_pixel_count(
    shape: tuple[int, int], pct: float, expected_pixels: int
) -> None:
    mask = compute_offset_mask(shape, seam_width_pct=pct)
    assert int((mask == 255).sum()) == expected_pixels


def test_compute_offset_mask_cross_is_centered() -> None:
    """Bei 1024² @ 8% ist sw=82, der horizontale Balken läuft 512-41..512+41."""
    mask = compute_offset_mask((1024, 1024), seam_width_pct=0.08)
    # Horizontaler Balken: Reihen 471 (=512-41) bis 552 (=512+41) sind alle 255
    assert (mask[471:553, :] == 255).all()
    # Direkt darüber/darunter sollen Spalten außerhalb des vertikalen Balkens 0 sein
    assert mask[470, 0] == 0
    assert mask[553, 0] == 0
    # Vertikaler Balken: Spalten 471 bis 552 sind alle 255
    assert (mask[:, 471:553] == 255).all()


def test_compute_offset_mask_is_deterministic() -> None:
    """Pure Function — identische Eingaben liefern bit-identische Maske."""
    a = compute_offset_mask((256, 256), seam_width_pct=0.08)
    b = compute_offset_mask((256, 256), seam_width_pct=0.08)
    assert np.array_equal(a, b)


# --- compute_offset_mask Validierung -----------------------------------------


def test_compute_offset_mask_rejects_wrong_shape_arity() -> None:
    with pytest.raises(OffsetError, match="shape muss"):
        compute_offset_mask((1024,))  # type: ignore[arg-type]
    with pytest.raises(OffsetError, match="shape muss"):
        compute_offset_mask((1024, 1024, 3))  # type: ignore[arg-type]


@pytest.mark.parametrize("shape", [(15, 64), (64, 15), (8, 8)])
def test_compute_offset_mask_rejects_too_small_shape(
    shape: tuple[int, int],
) -> None:
    with pytest.raises(OffsetError, match=">= 16 px"):
        compute_offset_mask(shape)


@pytest.mark.parametrize(
    "pct",
    [
        MIN_SEAM_WIDTH_PCT - 0.001,
        MAX_SEAM_WIDTH_PCT + 0.001,
        0.0,
        1.0,
        -0.1,
    ],
)
def test_compute_offset_mask_rejects_pct_out_of_range(pct: float) -> None:
    with pytest.raises(OffsetError, match="seam_width_pct"):
        compute_offset_mask((1024, 1024), seam_width_pct=pct)


def test_compute_offset_mask_accepts_pct_boundaries() -> None:
    """Genau an MIN und MAX werden Werte akzeptiert (inklusive Grenzen)."""
    assert compute_offset_mask((1024, 1024), seam_width_pct=MIN_SEAM_WIDTH_PCT).any()
    assert compute_offset_mask((1024, 1024), seam_width_pct=MAX_SEAM_WIDTH_PCT).any()


def test_default_seam_width_pct_matches_pct_argument_default() -> None:
    """Wenn beide unverändert sind, kommt die gleiche Maske raus."""
    default_mask = compute_offset_mask((512, 512))
    explicit_mask = compute_offset_mask((512, 512), seam_width_pct=DEFAULT_SEAM_WIDTH_PCT)
    assert np.array_equal(default_mask, explicit_mask)


# --- compute_offset_mask: seam_width_px-Pfad (V2) -----------------------


def test_compute_offset_mask_px_override_uses_y_x_independently() -> None:
    """Pixel-Override platziert sw_y Zeilen × W + H × sw_x Spalten asymmetrisch."""
    mask = compute_offset_mask((512, 512), seam_width_px=(20, 60))
    horiz_row = mask[256, :]
    vert_col = mask[:, 256]
    # In der horizontalen Naht-Mitte sind 60 px breit, vertikal 20 px breit.
    assert int((horiz_row == 255).sum()) == 512  # ganze Reihe über den vertikalen Streifen
    # Anzahl voll-255-Reihen (horizontaler Streifen) = sw_y = 20
    assert int((mask == 255).all(axis=1).sum()) == 20
    # Anzahl voll-255-Spalten (vertikaler Streifen) = sw_x = 60
    assert int((mask == 255).all(axis=0).sum()) == 60
    _ = vert_col  # nur für die Lesbarkeit oben referenziert


def test_compute_offset_mask_px_overrides_pct_when_both_given() -> None:
    """Wenn ``seam_width_px`` gesetzt ist, hat ``seam_width_pct`` keinen Effekt."""
    mask_a = compute_offset_mask((512, 512), seam_width_pct=0.08, seam_width_px=(40, 40))
    mask_b = compute_offset_mask((512, 512), seam_width_pct=0.15, seam_width_px=(40, 40))
    assert np.array_equal(mask_a, mask_b)


@pytest.mark.parametrize("bad", [(0, 10), (10, 0), (-1, 10), (10, -1)])
def test_compute_offset_mask_px_rejects_nonpositive(bad: tuple[int, int]) -> None:
    with pytest.raises(OffsetError, match="seam_width_px-Komponenten"):
        compute_offset_mask((512, 512), seam_width_px=bad)


def test_compute_offset_mask_px_rejects_geq_axis() -> None:
    with pytest.raises(OffsetError, match="kleiner als shape"):
        compute_offset_mask((64, 64), seam_width_px=(64, 10))


def test_compute_offset_mask_px_rejects_wrong_arity() -> None:
    with pytest.raises(OffsetError, match="seam_width_px muss"):
        compute_offset_mask((512, 512), seam_width_px=(10,))  # type: ignore[arg-type]


def test_default_seam_width_px_matches_default_pct_at_master_size() -> None:
    """``DEFAULT_SEAM_WIDTH_PX = round(DEFAULT_SEAM_WIDTH_PCT * MIN_SIDE_PX)``."""
    assert round(DEFAULT_SEAM_WIDTH_PCT * MIN_SIDE_PX) == DEFAULT_SEAM_WIDTH_PX


def test_compute_offset_mask_px_equal_default_matches_pct_default_at_512() -> None:
    """Bei 512² ist (sw_y, sw_x) = (41, 41) bit-identisch zu pct=8 %."""
    pct_mask = compute_offset_mask((512, 512), seam_width_pct=DEFAULT_SEAM_WIDTH_PCT)
    px_mask = compute_offset_mask(
        (512, 512), seam_width_px=(DEFAULT_SEAM_WIDTH_PX, DEFAULT_SEAM_WIDTH_PX)
    )
    assert np.array_equal(pct_mask, px_mask)


# --- Konstanten-Vertrag --------------------------------------------------


def test_resampling_constants_match_b5() -> None:
    assert MIN_SIDE_PX == 512
    assert MAX_SIDE_PX == 512
    assert MAX_ASPECT == 6.0
    assert MULTIPLE_OF == 64
    assert DEFAULT_MASTER_PX == 512


# --- _validate_sample ----------------------------------------------------


def test_validate_sample_accepts_uint8_rgb() -> None:
    _validate_sample(np.zeros((64, 64, 3), dtype=np.uint8))


def test_validate_sample_rejects_non_ndarray() -> None:
    with pytest.raises(OffsetError, match="numpy.ndarray"):
        _validate_sample([[0, 0, 0]])  # type: ignore[arg-type]


def test_validate_sample_rejects_wrong_shape() -> None:
    with pytest.raises(OffsetError, match=r"Shape \(H, W, 3\)"):
        _validate_sample(np.zeros((64, 64), dtype=np.uint8))
    with pytest.raises(OffsetError, match=r"Shape \(H, W, 3\)"):
        _validate_sample(np.zeros((64, 64, 4), dtype=np.uint8))


def test_validate_sample_rejects_wrong_dtype() -> None:
    with pytest.raises(OffsetError, match="uint8"):
        _validate_sample(np.zeros((64, 64, 3), dtype=np.float32))


def test_validate_sample_rejects_empty() -> None:
    with pytest.raises(OffsetError, match=">= 1 px"):
        _validate_sample(np.zeros((0, 64, 3), dtype=np.uint8))


# --- _validate_source_cm -------------------------------------------------


def test_validate_source_cm_accepts_positive() -> None:
    _validate_source_cm((60.0, 60.0))


def test_validate_source_cm_rejects_zero_or_negative() -> None:
    with pytest.raises(OffsetError, match="> 0"):
        _validate_source_cm((0.0, 60.0))
    with pytest.raises(OffsetError, match="> 0"):
        _validate_source_cm((60.0, -1.0))


def test_validate_source_cm_rejects_wrong_arity() -> None:
    with pytest.raises(OffsetError, match="width_cm, height_cm"):
        _validate_source_cm((60.0,))  # type: ignore[arg-type]


# --- _validate_hyperparams ---------------------------------------


def test_validate_hyperparams_accepts_defaults() -> None:
    _validate_hyperparams(
        seam_width_pct=DEFAULT_SEAM_WIDTH_PCT,
        master_px=DEFAULT_MASTER_PX,
        seed=42,
    )


@pytest.mark.parametrize(
    "pct",
    [MIN_SEAM_WIDTH_PCT - 0.001, MAX_SEAM_WIDTH_PCT + 0.001, 0.0, 1.0, -0.1],
)
def test_validate_hyperparams_rejects_seam_pct_out_of_range(pct: float) -> None:
    with pytest.raises(OffsetError, match="seam_width_pct"):
        _validate_hyperparams(seam_width_pct=pct, master_px=DEFAULT_MASTER_PX, seed=0)


@pytest.mark.parametrize(
    "master_px",
    [MIN_SIDE_PX - 1, MAX_SIDE_PX + 1, 0, 64, 1024, 2048],
)
def test_validate_hyperparams_rejects_master_px_out_of_range(
    master_px: int,
) -> None:
    with pytest.raises(OffsetError, match="master_px"):
        _validate_hyperparams(seam_width_pct=0.08, master_px=master_px, seed=0)


def test_validate_hyperparams_rejects_non_int_seed() -> None:
    with pytest.raises(OffsetError, match="seed muss int"):
        _validate_hyperparams(seam_width_pct=0.08, master_px=DEFAULT_MASTER_PX, seed="42")  # type: ignore[arg-type]
    with pytest.raises(OffsetError, match="seed muss int"):
        _validate_hyperparams(seam_width_pct=0.08, master_px=DEFAULT_MASTER_PX, seed=True)  # type: ignore[arg-type]


# --- _round_to_multiple + _clamp -----------------------------------------


@pytest.mark.parametrize(
    ("value", "base", "expected"),
    [
        (1024, 64, 1024),
        (1000, 64, 1024),
        (1025, 64, 1024),
        (33, 64, 64),
        (0, 64, 0),
    ],
)
def test_round_to_multiple(value: float, base: int, expected: int) -> None:
    assert _round_to_multiple(value, base) == expected


@pytest.mark.parametrize(
    ("value", "lo", "hi", "expected"),
    [
        (500, 512, 1280, 512),
        (1024, 512, 1280, 1024),
        (1500, 512, 1280, 1280),
        (512, 512, 1280, 512),
        (1280, 512, 1280, 1280),
    ],
)
def test_clamp(value: int, lo: int, hi: int, expected: int) -> None:
    assert _clamp(value, lo, hi) == expected


# --- _compute_target_size ---------


def test_compute_target_size_always_returns_512x512() -> None:
    assert _compute_target_size(512, 512, master_px=DEFAULT_MASTER_PX) == (512, 512)
    assert _compute_target_size(256, 256, master_px=DEFAULT_MASTER_PX) == (512, 512)
    assert _compute_target_size(500, 1000, master_px=DEFAULT_MASTER_PX) == (512, 512)
    assert _compute_target_size(1000, 500, master_px=DEFAULT_MASTER_PX) == (512, 512)


def test_compute_target_size_aspect_above_6_raises() -> None:
    """7:1-Sample → OffsetError mit Klartext (kein Clipping)."""
    with pytest.raises(OffsetError, match="zu extrem"):
        _compute_target_size(200, 1400, master_px=DEFAULT_MASTER_PX)
    with pytest.raises(OffsetError, match="zu extrem"):
        _compute_target_size(1400, 200, master_px=DEFAULT_MASTER_PX)


def test_compute_target_size_aspect_exactly_6_allowed() -> None:
    """Exakt 6:1 ist erlaubt (Cap ist ``> MAX_ASPECT``, nicht ``>=``).
    Resampling staucht das 1:6-Sample auf 512×512 — Aspekt geht verloren,
    aber kein Fehler."""
    assert _compute_target_size(200, 1200, master_px=DEFAULT_MASTER_PX) == (512, 512)


# --- _resize_to_target ---------------------------------------------------


def test_resize_to_target_no_op_when_already_target() -> None:
    src = np.full((1024, 1024, 3), 77, dtype=np.uint8)
    out = _resize_to_target(src, target_h=1024, target_w=1024)
    assert out.shape == src.shape
    assert np.array_equal(out, src)
    assert out is not src


def test_resize_to_target_downscale() -> None:
    src = np.full((2000, 2000, 3), 100, dtype=np.uint8)
    out = _resize_to_target(src, target_h=512, target_w=512)
    assert out.shape == (512, 512, 3)


def test_resize_to_target_upscale() -> None:
    src = np.full((100, 100, 3), 100, dtype=np.uint8)
    out = _resize_to_target(src, target_h=1024, target_w=1024)
    assert out.shape == (1024, 1024, 3)


# --- Generate_seamless_tile (Mock-Pipeline) -----------------------------


class _ConstantFillPipeline:
    """Mock-LamaSession: füllt Maske mit konstantem Wert, lässt Außen-
    pixel unangetastet — identisch zur Test-Pipeline in
    ``test_lama_filler.py`` (bewusst dupliziert, um Test-Module zu
    entkoppeln)."""

    def __init__(self, fill: int = 128) -> None:
        self.fill = fill
        self.calls: list[dict[str, Any]] = []

    def infer(self, image: np.ndarray, mask: np.ndarray) -> np.ndarray:
        self.calls.append({"image_shape": image.shape, "mask_shape": mask.shape})
        out = image.copy()
        out[mask == 255] = self.fill
        return out


def _make_random_sample(h: int, w: int, seed: int = 0) -> np.ndarray:
    rng = np.random.default_rng(seed)
    return rng.integers(0, 256, size=(h, w, 3), dtype=np.uint8)


def test_generate_seamless_tile_smoke_returns_uint8_rgb() -> None:
    pipe = _ConstantFillPipeline(fill=150)
    sample = _make_random_sample(256, 256, seed=1)
    out = generate_seamless_tile(
        sample,
        source_cm=(60.0, 60.0),
        pipeline=pipe,
        seed=42,
    )
    assert out.dtype == np.uint8
    assert out.ndim == 3 and out.shape[2] == 3
    assert out.shape == (512, 512, 3)


def test_generate_seamless_tile_pipeline_called_once() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=2)
    generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1)
    assert len(pipe.calls) == 1


def test_generate_seamless_tile_landscape_stauchung_zu_512x512() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(400, 1200, seed=3)  # 3:1 landscape
    out = generate_seamless_tile(sample, (60.0, 20.0), pipeline=pipe, seed=1)
    assert out.shape == (512, 512, 3)


def test_generate_seamless_tile_rejects_extreme_aspect() -> None:
    """7:1-Sample → OffsetError, Pipeline darf nicht aufgerufen sein."""
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(200, 1500, seed=4)  # 7.5:1
    with pytest.raises(OffsetError, match="zu extrem"):
        generate_seamless_tile(sample, (60.0, 8.0), pipeline=pipe, seed=1)
    assert pipe.calls == []


def test_generate_seamless_tile_rejects_bad_sample() -> None:
    pipe = _ConstantFillPipeline()
    with pytest.raises(OffsetError):
        generate_seamless_tile(
            np.zeros((64, 64), dtype=np.uint8),
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
        )
    assert pipe.calls == []


@pytest.mark.parametrize(
    "bad_pct",
    [0.0, MIN_SEAM_WIDTH_PCT - 0.001, MAX_SEAM_WIDTH_PCT + 0.001, 0.5],
)
def test_generate_seamless_tile_rejects_seam_pct_out_of_range(
    bad_pct: float,
) -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=5)
    with pytest.raises(OffsetError, match="seam_width_pct"):
        generate_seamless_tile(
            sample,
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
            seam_width_pct=bad_pct,
        )
    assert pipe.calls == []


@pytest.mark.parametrize(
    "bad_master_px",
    [MIN_SIDE_PX - 1, MAX_SIDE_PX + 1, 0, 1024, 2048],
)
def test_generate_seamless_tile_rejects_master_px_out_of_range(
    bad_master_px: int,
) -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=6)
    with pytest.raises(OffsetError, match="master_px"):
        generate_seamless_tile(
            sample,
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
            master_px=bad_master_px,
        )
    assert pipe.calls == []


def test_generate_seamless_tile_rejects_bad_source_cm() -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=7)
    with pytest.raises(OffsetError, match="> 0"):
        generate_seamless_tile(sample, (0.0, 60.0), pipeline=pipe, seed=1)
    assert pipe.calls == []


def test_generate_seamless_tile_output_pixel_identity_property() -> None:
    pipe = _ConstantFillPipeline(fill=200)
    sample = _make_random_sample(800, 800, seed=8)
    out = generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1)

    # Reproduziere die interne Resampling-/Maske-Geometrie deterministisch,
    # um den Vergleich gegen die *resamplete* Eingabe zu fahren.
    target_h, target_w = _compute_target_size(*sample.shape[:2], master_px=DEFAULT_MASTER_PX)
    resized = _resize_to_target(sample, target_h=target_h, target_w=target_w)

    mask_offset = compute_offset_mask(resized.shape[:2])
    mask_edge = undo_offset(mask_offset)
    assert np.array_equal(resized[mask_edge == 0], out[mask_edge == 0])


def test_generate_seamless_tile_output_is_unoffset() -> None:
    """Der Output liegt im natürlichen Sample-Rahmen — wenn man ``apply_offset`` darauf anwendet,
    landen die Naht-Pixel wieder im Zentrum (sichtbar als hoher Anteil an Filler-Pixeln am Kreuz)."""
    pipe = _ConstantFillPipeline(fill=200)
    sample = _make_random_sample(512, 512, seed=9)
    out = generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1)
    reoffset = apply_offset(out)
    mask_center = compute_offset_mask(reoffset.shape[:2])
    # Im Zentrum (mask=255) müssen die Filler-Pixel (alle Komponenten 200)
    # deutlich überwiegen — wir prüfen Mehrheit, nicht Identität (Tile-
    # Streifen können auch Pixel knapp ums Kreuz schreiben, die später
    # per Post-Korrektur restauriert werden).
    center_pixels = reoffset[mask_center == 255]
    filler_fraction = float((center_pixels == 200).all(axis=-1).mean())
    assert filler_fraction > 0.9, (
        f"Erwartet >90% Filler-Pixel im Naht-Kreuz, gemessen {filler_fraction:.2%}"
    )


def test_generate_seamless_tile_seed_is_passed_through(monkeypatch: Any) -> None:
    """Seed wird validiert und durchgereicht — V1.5 nutzt LaMa
    deterministisch, der Seed-Vertrag bleibt für API-Stabilität bestehen.
    Wir prüfen hier nur, dass die Validierung ihn akzeptiert (Smoke)."""
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=10)
    # Verschiedene Seeds → beide laufen durch ohne Fehler.
    generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=0)
    generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=99999)
    assert len(pipe.calls) == 2


def test_generate_seamless_tile_dispatches_to_lama_filler(
    monkeypatch: Any,
) -> None:
    """Orchestrator delegiert an :func:`fill_with_lama` mit der korrekten
    Offset-/Mask-Geometrie."""
    captured: dict[str, Any] = {}

    def _fake_fill_with_lama(image: np.ndarray, mask: np.ndarray, *, pipeline: Any) -> np.ndarray:
        captured["image_shape"] = image.shape
        captured["mask_shape"] = mask.shape
        captured["pipeline"] = pipeline
        return image  # passthrough

    monkeypatch.setattr(seamless_offset, "fill_with_lama", _fake_fill_with_lama)
    pipe = object()
    sample = _make_random_sample(256, 256, seed=11)
    generate_seamless_tile(sample, (60.0, 60.0), pipeline=pipe, seed=1)
    assert captured["pipeline"] is pipe
    # Mask-Shape stimmt mit Image-Shape überein
    assert captured["mask_shape"] == captured["image_shape"][:2]


# --- Seam_width_px-Override-Pfad durch den Orchestrator -------------


def test_generate_seamless_tile_passes_seam_width_px_to_mask(monkeypatch: Any) -> None:
    """``seam_width_px`` muss bis zu :func:`compute_offset_mask` durchwandern."""
    captured: dict[str, Any] = {}
    real_compute = seamless_offset.compute_offset_mask

    def _spy_compute(shape: tuple[int, int], **kwargs: Any) -> np.ndarray:
        captured["shape"] = shape
        captured["kwargs"] = kwargs
        return real_compute(shape, **kwargs)

    monkeypatch.setattr(seamless_offset, "compute_offset_mask", _spy_compute)
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=21)
    generate_seamless_tile(
        sample,
        (60.0, 60.0),
        pipeline=pipe,
        seed=1,
        seam_width_px=(30, 50),
    )
    assert captured["kwargs"].get("seam_width_px") == (30, 50)


@pytest.mark.parametrize(
    "bad_px",
    [
        (MIN_SEAM_WIDTH_PX - 1, 40),
        (40, MAX_SEAM_WIDTH_PX + 1),
        (0, 40),
        (40, 0),
    ],
)
def test_generate_seamless_tile_rejects_seam_width_px_out_of_range(
    bad_px: tuple[int, int],
) -> None:
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=22)
    with pytest.raises(OffsetError, match="seam_width_px"):
        generate_seamless_tile(
            sample,
            (60.0, 60.0),
            pipeline=pipe,
            seed=1,
            seam_width_px=bad_px,
        )
    assert pipe.calls == []


def test_generate_seamless_tile_seam_width_px_overrides_pct(monkeypatch: Any) -> None:
    """Wenn ``seam_width_px`` gesetzt ist, hat ``seam_width_pct`` keinen Effekt."""
    captured: dict[str, Any] = {}
    real_compute = seamless_offset.compute_offset_mask

    def _spy_compute(shape: tuple[int, int], **kwargs: Any) -> np.ndarray:
        captured.setdefault("calls", []).append(kwargs)
        return real_compute(shape, **kwargs)

    monkeypatch.setattr(seamless_offset, "compute_offset_mask", _spy_compute)
    pipe = _ConstantFillPipeline()
    sample = _make_random_sample(256, 256, seed=23)
    # seam_width_pct=0.15 wird vom seam_width_px=(20, 20) überschrieben.
    generate_seamless_tile(
        sample,
        (60.0, 60.0),
        pipeline=pipe,
        seed=1,
        seam_width_pct=0.15,
        seam_width_px=(20, 20),
    )
    last_call = captured["calls"][-1]
    assert last_call["seam_width_px"] == (20, 20)
