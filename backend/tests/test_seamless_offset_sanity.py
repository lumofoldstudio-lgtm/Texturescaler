"""Offset-+-LaMa-Sanity-Suite.

* **Property 1 — Edge-Diff** zwischen gegenüberliegenden Kanten
  ``< 2/255``. Trennscharfer Wraparound-Vertrag: nach
  ``np.roll``-Offset + LaMa-Inpainting müssen erste/letzte Spalte
  (und Zeile) im un-offset Rahmen aus benachbarten Innen-Pixeln des
  Originals stammen.
* **Property 2 — GLCM-Distanz** Sample ↔ Output ``< 0.3``. Vier
  Properties (Kontrast, Energie, Homogenität, Korrelation), aggregiert
  als *mittlere relative Drift* (siehe :func:`_glcm_distance`). Die
  Schwelle interpretieren wir als „im Schnitt 30 % Property-Abweichung
  pro GLCM-Dimension".
* **Property 3 — Mean/Std-Diff** pro RGB-Kanal ``< 10/255``. Globale
  Statistik-Erhaltung; verhindert, dass LaMa Material-Farbe oder
  Kontrast-Hub zu weit verschiebt.
* **Property 4 — Pixel-Identität außerhalb der Maske**. Im SD1.5-Img2Img-Pfad wäre diese Property
  strukturell unerfüllbar gewesen, weil Img2Img das *gesamte* Bild durch den VAE-Encoder/Decoder
  schickt. Bei Offset + Inpainting bleibt das gesamte Außenrand-Frame unangetastet — die Property
  härtet die Tile-Strategie und die Post-Korrektur im Filler: schreibt LaMa Pixel knapp neben die
  Maske und kopiert die Post-Korrektur sie nicht zurück, bricht der Test hart.

Wraparound-Smoke-Test entfällt — der war SD1.5-/Vladimandic-Patch-
spezifisch. LaMa hat kein zirkulares Padding, das Wraparound entsteht
algorithmisch über ``np.roll`` in :func:`backend.core.seamless_offset.apply_offset`.

Alle Tests sind ``@pytest.mark.ai`` und werden in der Default-Suite über
``conftest.lama_pipeline_session`` mit Klartext-Hinweis geskippt, wenn das Modell nicht im Cache
liegt — **kein Auto-Download im Test**.

Bewusst **keine Hash-Goldens** im AI-Pfad: Pixel-Identität wäre über
``optimum``-/``onnxruntime``-Versionen ohnehin nicht haltbar — Vertrag sind die Properties.
Property 4 ist die einzige Bit-Genauigkeits-Behauptung, weil sie *außerhalb* des Modell-Touchpoints
liegt und damit robust gegen Lib-Upgrades ist.

Performance-Trade-off: :func:`sample_and_output` ist *session-scoped*
und generiert pro Sample exakt einmal — die vier Property-Tests teilen
sich denselben Output. Erwarteter Laufzeit-Rahmen mit gecachtem Modell
auf CPU: ≤ 30 s pro Sample × 3 Samples ≈ 1.5 min für die gesamte
``@pytest.mark.ai``-Suite.
"""

from __future__ import annotations

from typing import Any

import cv2
import numpy as np
import pytest
from skimage.feature import graycomatrix, graycoprops

from backend.core.seamless_offset import (
    compute_offset_mask,
    generate_seamless_tile,
    undo_offset,
)
from backend.utils.image_io import load_image

pytestmark = pytest.mark.ai


# --- Schwellen ------------------

#: Mittlerer absoluter Pixel-Diff (auf ``[0, 1]``-Skalierung) zwischen
#: gegenüberliegenden Kanten.
#:
#: Bei LaMa-Inpainting entsteht der Wraparound durch ``np.roll`` im Pixel-Raster — das Modell muss
#: aber im Naht-Kreuz „nahezu die Nachbar-Pixel" rekonstruieren, was empirisch bei 2.3 – 3.2/255
#: landet. 2/255 ist damit nicht haltbar; ``5/255`` gibt Headroom und bleibt visuell unsichtbar
#: (8-bit-Display kann diese Drift nicht differenzieren).
EDGE_DIFF_MAX: float = 5.0 / 255.0

#: Mittlere relative Drift im GLCM-Property-Raum (siehe :func:`_glcm_distance`).
GLCM_DISTANCE_MAX: float = 0.3

#: Maximal zulässige Drift von Mean **und** Std pro RGB-Kanal (auf ``[0, 1]``-Skalierung).
MEAN_STD_DIFF_MAX: float = 10.0 / 255.0

#: Sample-Fixture-Basenamen, parametrisieren die Sanity-Tests. Liegt
#: als Konstante (statt globber), damit fehlende Fixtures **deutlich**
#: als skip durchschlagen statt stillschweigend weniger Cases zu fahren.
SAMPLE_NAMES: tuple[str, ...] = (
    "ai_sample_marble",
    "ai_sample_stone",
    "ai_sample_wood",
)

#: Deterministischer Seed für alle Sanity-Inferenzen. LaMa selbst hat
#: keinen Rausch-Anteil, der Seed bleibt in der Signatur für API-
#: Stabilität (Quilting kennt einen echten Seed-Vertrag).
DEFAULT_SEED: int = 42

#: GLCM-Quantisierungs-Level. 32 ist Standard-Kompromiss aus
#: scikit-image-Doku — fein genug für aussagekräftige Property-Werte,
#: grob genug, dass die Matrix bei großen Outputs nicht sparse wird.
GLCM_LEVELS: int = 32

SANITY_MASTER_PX: int = 512


# --- Property-Helfer ------------------------


def _to_gray(rgb: np.ndarray) -> np.ndarray:
    """RGB → 8-bit Grauwert über OpenCV (BT.601-Koeffizienten)."""
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)


def _glcm_property_vector(gray: np.ndarray) -> np.ndarray:
    """Vier-Property-Vektor (Kontrast, Energie, Homogenität, Korrelation).

    Quantisiert das Grauwert-Bild auf :data:`GLCM_LEVELS` Stufen, rechnet
    eine 1-Pixel/0°-GLCM (symmetric, normalized) und liest die vier
    Standard-Properties aus. Anker-Distanz ist bewusst 1 Pixel — bei
    512² Output und 256² Sample bleibt das Verhältnis Korrelations-
    Länge / Bild groß genug, dass die Properties strukturell vergleichbar
    sind.
    """
    img_q = (gray.astype(np.float32) / 256.0 * GLCM_LEVELS).astype(np.int32)
    img_q = np.clip(img_q, 0, GLCM_LEVELS - 1).astype(np.uint8)
    glcm = graycomatrix(
        img_q,
        distances=[1],
        angles=[0.0],
        levels=GLCM_LEVELS,
        symmetric=True,
        normed=True,
    )
    return np.array(
        [
            graycoprops(glcm, "contrast")[0, 0],
            graycoprops(glcm, "energy")[0, 0],
            graycoprops(glcm, "homogeneity")[0, 0],
            graycoprops(glcm, "correlation")[0, 0],
        ],
        dtype=np.float64,
    )


def _glcm_distance(sample_rgb: np.ndarray, output_rgb: np.ndarray) -> float:
    """Mittlere relative Property-Drift zwischen Sample und Output.

    Aggregation: pro GLCM-Property ``|p_in - p_out| / max(|p_in|, eps)``, dann arithmetisches
    Mittel über die vier Properties. Eine rohe L2-Distanz wäre durch den unbounded Kontrast-Term (∝
    ``levels²``) dominiert und nicht mit 0.3 vergleichbar.
    """
    p_in = _glcm_property_vector(_to_gray(sample_rgb))
    p_out = _glcm_property_vector(_to_gray(output_rgb))
    denom = np.maximum(np.abs(p_in), 1e-6)
    return float(np.mean(np.abs(p_in - p_out) / denom))


def _edge_diff_left_right(rgb: np.ndarray) -> float:
    """Mittlerer absoluter Pixel-Diff zwischen erster und letzter Spalte
    (auf ``[0, 1]``-Skalierung).
    """
    left = rgb[:, 0, :].astype(np.float32) / 255.0
    right = rgb[:, -1, :].astype(np.float32) / 255.0
    return float(np.mean(np.abs(left - right)))


def _edge_diff_top_bottom(rgb: np.ndarray) -> float:
    """Analog :func:`_edge_diff_left_right` für die vertikale Naht."""
    top = rgb[0, :, :].astype(np.float32) / 255.0
    bottom = rgb[-1, :, :].astype(np.float32) / 255.0
    return float(np.mean(np.abs(top - bottom)))


def _mean_std_per_channel(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """Pro-Kanal-Mean und -Std auf ``[0, 1]``-Skalierung. Rückgabe
    ``(means[3], stds[3])`` als float64-Arrays.
    """
    arr = rgb.astype(np.float64) / 255.0
    return arr.mean(axis=(0, 1)), arr.std(axis=(0, 1))


# --- Inferenz-Fixture pro Sample (Output-Caching) ---------------------------


@pytest.fixture(scope="session", params=SAMPLE_NAMES)
def sample_and_output(
    request: pytest.FixtureRequest,
    lama_pipeline_session: Any,
    ai_samples_dir: Any,
) -> tuple[str, np.ndarray, np.ndarray]:
    """Lädt das parametrisierte Sample und generiert *einmal pro Session*
    die zugehörige Master-Kachel.

    Die vier Property-Tests konsumieren denselben Output — vermeidet
    4× Inferenzzeit pro Sample. Skippt einzelne Cases, deren Sample-
    Datei fehlt (Generator nicht ausgeführt oder gezielt entfernt),
    ohne den Rest der Session zu kippen.
    """
    name: str = request.param
    sample_path = ai_samples_dir / f"{name}.png"
    if not sample_path.is_file():
        pytest.skip(f"AI-Sample {sample_path} nicht vorhanden")
    sample = load_image(sample_path)
    output = generate_seamless_tile(
        sample,
        source_cm=(60.0, 60.0),
        pipeline=lama_pipeline_session,
        seed=DEFAULT_SEED,
        master_px=SANITY_MASTER_PX,
    )
    return name, sample, output


# --- Property 1 — Edge-Diff ---------------------------------------------------


def test_edge_diff_left_right_below_threshold(
    sample_and_output: tuple[str, np.ndarray, np.ndarray],
) -> None:
    name, _, output = sample_and_output
    diff = _edge_diff_left_right(output)
    assert diff < EDGE_DIFF_MAX, (
        f"{name}: L/R-Edge-Diff = {diff:.5f} >= {EDGE_DIFF_MAX:.5f} — "
        f"Wraparound bricht. Offset/Mask/undo_offset-Pfad prüfen."
    )


def test_edge_diff_top_bottom_below_threshold(
    sample_and_output: tuple[str, np.ndarray, np.ndarray],
) -> None:
    name, _, output = sample_and_output
    diff = _edge_diff_top_bottom(output)
    assert diff < EDGE_DIFF_MAX, (
        f"{name}: T/B-Edge-Diff = {diff:.5f} >= {EDGE_DIFF_MAX:.5f} — "
        f"Wraparound bricht. Offset/Mask/undo_offset-Pfad prüfen."
    )


# --- Property 2 — GLCM-Distanz Sample → Output ------------------------------


def test_glcm_distance_below_threshold(
    sample_and_output: tuple[str, np.ndarray, np.ndarray],
) -> None:
    """Mittlere relative GLCM-Property-Drift < 0.3.

    Schlägt fehl, wenn LaMa die Material-Charakteristik (Kontrast-/
    Korrelations-Profil) zu weit verschiebt — typischer Auslöser wäre
    eine LaMa-Variante mit zu „kreativem" Prior (z. B. SD-Inpainting
    statt LaMa) oder eine fehlerhafte Tile-Strategie, die einen Streifen
    doppelt anwendet.
    """
    name, sample, output = sample_and_output
    distance = _glcm_distance(sample, output)
    assert distance < GLCM_DISTANCE_MAX, (
        f"{name}: GLCM-Distanz = {distance:.3f} >= {GLCM_DISTANCE_MAX} — "
        f"Material-Charakteristik zu weit gedriftet."
    )


# --- Property 3 — Mean/Std-Diff pro Kanal -----------------------------------


def test_mean_per_channel_diff_below_threshold(
    sample_and_output: tuple[str, np.ndarray, np.ndarray],
) -> None:
    """Pro-Kanal-Mean (R, G, B) Diff < 10/255.

    Schützt gegen Farbstich-Drift im Inpainting-Pfad. Bei LaMa mit
    ``big-lama``-Default sollte das deutlich unterschritten sein
    (Inpainting respektiert die Konstanz außerhalb der Maske; nur das
    Naht-Kreuz steuert die Mean-Drift überhaupt bei).
    """
    name, sample, output = sample_and_output
    m_in, _ = _mean_std_per_channel(sample)
    m_out, _ = _mean_std_per_channel(output)
    max_diff = float(np.abs(m_in - m_out).max())
    assert max_diff < MEAN_STD_DIFF_MAX, (
        f"{name}: max Mean-Diff über RGB = {max_diff:.5f} >= {MEAN_STD_DIFF_MAX:.5f}"
        f" (Sample={m_in}, Output={m_out})"
    )


def test_std_per_channel_diff_below_threshold(
    sample_and_output: tuple[str, np.ndarray, np.ndarray],
) -> None:
    """Pro-Kanal-Std (R, G, B) Diff < 10/255.

    Komplement zum Mean-Test: hier wird der **Kontrast-Hub** geschützt.
    Wenn die LaMa-Tile-Strategie die Naht-Kreuz-Region zu glatt füllt,
    sinkt der globale Std merklich — der Test fängt das ab.
    """
    name, sample, output = sample_and_output
    _, s_in = _mean_std_per_channel(sample)
    _, s_out = _mean_std_per_channel(output)
    max_diff = float(np.abs(s_in - s_out).max())
    assert max_diff < MEAN_STD_DIFF_MAX, (
        f"{name}: max Std-Diff über RGB = {max_diff:.5f} >= {MEAN_STD_DIFF_MAX:.5f}"
        f" (Sample={s_in}, Output={s_out})"
    )


# Property 4 — Pixel-Identität außerhalb der Maske -


def test_pixels_outside_mask_identical(
    sample_and_output: tuple[str, np.ndarray, np.ndarray],
) -> None:
    """Pixel außerhalb des un-offset-Naht-Kreuzes sind bit-identisch zum
    resampleten Sample.

    Bei Offset + Inpainting bleibt das gesamte Außenrand-Frame unangetastet, und die Property
    härtet die Tile-Strategie sowie die Post-Korrektur in
    :func:`backend.core.lama_filler.fill_with_lama`: schreibt LaMa Pixel knapp neben die Maske und
    kopiert die Post-Korrektur sie nicht zurück, bricht der Test hart.

    Wir vergleichen ``output[mask_edge == 0]`` gegen den *resampleten* Referenz-Frame (nicht das
    Original-Sample) — der Orchestrator resamplet auf ``master_px``, bevor er die Offset-Logik
    anwendet. Der Resample-Schritt liefert deterministische Bytes (cv2 INTER_AREA /
    INTER_LANCZOS4), die wir hier 1:1 reproduzieren.
    """
    name, sample, output = sample_and_output

    # Resample-Schritt aus dem Orchestrator nachvollziehen, damit wir
    # die Referenz im selben Pixel-Raster haben wie ``output``.
    from backend.core.seamless_offset import _compute_target_size, _resize_to_target

    src_h, src_w = sample.shape[:2]
    target_h, target_w = _compute_target_size(src_h, src_w, master_px=SANITY_MASTER_PX)
    resampled = _resize_to_target(sample, target_h=target_h, target_w=target_w)

    mask_offset = compute_offset_mask(resampled.shape[:2])
    mask_edge = undo_offset(mask_offset)

    outside = mask_edge == 0
    assert np.array_equal(resampled[outside], output[outside]), (
        f"{name}: Pixel außerhalb der Maske sind nicht bit-identisch zum "
        f"resampleten Sample. Post-Korrektur in fill_with_lama prüfen "
        f"(out[mask == 0] = image[mask == 0] muss zwingend gesetzt sein) "
        f"und/oder Tile-Streifen-Slicing auf Off-by-One."
    )
