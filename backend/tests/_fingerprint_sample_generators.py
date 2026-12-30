"""Deterministische Erzeuger der Fingerprint-Test-Samples.

Liefert vier 256×256-RGB-Texturen — zwei marmor-ähnliche und zwei holz-ähnliche — für den
qualitativen Distanz-Ranking-Test. Alle Samples sind ``uint8``-RGB, deterministisch über einen
festen Seed pro Generator und nutzen ausschließlich :mod:`numpy` und :mod:`backend.utils.image_io`
(PIL-Save) — keine externen Bilddaten, keine Hersteller-Dekore.

Zwei Aufruf-Pfade (analog zu :mod:`backend.tests._quilt_sample_generators`):

* ``scripts/generate_fingerprint_test_samples.py`` schreibt die PNGs
  nach ``backend/tests/fixtures/fingerprint_samples/`` (eingecheckt).
* :func:`generate_all` kann von Tests/Scripts mit beliebigem
  Zielverzeichnis aufgerufen werden; bei gleicher Pillow-Version sind
  die Outputs bit-identisch zwischen Aufrufen.

Der Modul-Name beginnt mit Unterstrich, damit Pytest die Datei nicht
versehentlich als Test-Modul einsammelt.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np

from backend.utils.image_io import save_image

SAMPLE_PX = 256
"""Kantenlänge aller Samples in Pixeln (256², ~50 KB pro PNG)."""


def _value_noise_2d(rng: np.random.Generator, size: int, scale: int) -> np.ndarray:
    """Bilinear interpoliertes 2-D-Value-Noise mit Smoothstep-Falloff.

    Kopiert aus :mod:`backend.tests._quilt_sample_generators`, damit die
    Fingerprint-Samples keine Cross-Modul-Test-Abhängigkeit ziehen.
    """
    grid_n = size // scale + 2
    grid = rng.random((grid_n, grid_n), dtype=np.float32)
    coords = np.arange(size, dtype=np.float32) / scale
    gi = coords.astype(np.int32)
    gf = coords - gi
    gf = gf * gf * (3.0 - 2.0 * gf)
    fy = gf[:, None]
    fx = gf[None, :]
    iy = gi[:, None]
    ix = gi[None, :]
    g00 = grid[iy, ix]
    g10 = grid[iy, ix + 1]
    g01 = grid[iy + 1, ix]
    g11 = grid[iy + 1, ix + 1]
    top = g00 + (g10 - g00) * fx
    bot = g01 + (g11 - g01) * fx
    return top + (bot - top) * fy


def _to_uint8_rgb(
    field: np.ndarray, color_a: tuple[int, int, int], color_b: tuple[int, int, int]
) -> np.ndarray:
    """Linearer Farb-Lerp zwischen zwei RGB-Punkten anhand eines [0,1]-Skalarfelds."""
    a = np.asarray(color_a, dtype=np.float32)
    b = np.asarray(color_b, dtype=np.float32)
    f = np.clip(field, 0.0, 1.0).astype(np.float32)[..., None]
    out = a + (b - a) * f
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def _marble(rng: np.random.Generator) -> np.ndarray:
    """Marmor-ähnlich: starke Diagonal-Adern mit moderater Verzerrung.

    Die Parameter sind so gewählt, dass die dominante Struktur (Diagonal-Periode 64 px) in den
    pHash-Sichtbereich (Top-Left-8×8 der 32²-DCT, Bins ≤ 8) fällt — bei 256² Sample-Größe sitzt das
    bei Bin ≈ 4. Die Strukturgewichtung 0.85 (vs. 0.15 Noise) hält das Adern-Layout
    seed-übergreifend stabil; sonst landet der pHash zweier Marmor-Samples auf Random-Niveau
    („optisch ähnlich, aber nicht identisch").
    """
    base = _value_noise_2d(rng, SAMPLE_PX, scale=24)
    yy, xx = np.indices((SAMPLE_PX, SAMPLE_PX), dtype=np.float32)
    distortion = (base - 0.5) * 3.0
    veins = 0.5 + 0.5 * np.sin((xx + yy) * (2.0 * np.pi / 64.0) + distortion)
    field = np.clip(0.15 * base + 0.85 * veins, 0.0, 1.0)
    return _to_uint8_rgb(field, (210, 205, 195), (95, 85, 75))


def _wood(rng: np.random.Generator, *, frequency: float, phase: float) -> np.ndarray:
    """Holz-ähnlich: anisotrope vertikale Streifen mit Maserungs-Rauschen.

    ``frequency`` regelt die Streifen-Dichte, ``phase`` verschiebt sie seitlich. wood_a und wood_b
    teilen die Streifen-Frequenz und unter- scheiden sich nur in Phase und Detail-Noise — sonst
    sieht pHash sie als komplett verschiedene Streifen-Muster, nicht als zwei Holz-Varianten
    („Variation von wood_a, anderer Seed"). Frequenz 48 px legt das Streifen-Muster in den
    pHash-Top-Left-8×8-Bereich (Bin ≈ 5), sonst sähe der DCT nur Rauschen.
    """
    yy, xx = np.indices((SAMPLE_PX, SAMPLE_PX), dtype=np.float32)
    grain = 0.5 + 0.5 * np.sin(xx * (2.0 * np.pi / frequency) + phase)
    detail = _value_noise_2d(rng, SAMPLE_PX, scale=6)
    field = np.clip(0.85 * grain + 0.15 * detail, 0.0, 1.0)
    return _to_uint8_rgb(field, (180, 130, 70), (95, 60, 30))


def make_marble_a(target_dir: Path) -> Path:
    """Marmor-Variante A — Adern-Muster mit Seed 20260520."""
    rng = np.random.default_rng(20260520)
    arr = _marble(rng)
    path = target_dir / "marble_a.png"
    save_image(arr, path)
    return path


def make_marble_b(target_dir: Path) -> Path:
    """Marmor-Variante B — gleicher Generator, anderer Seed → optisch ähnlich.

    Seed empirisch gewählt: pHash trennt damit innerhalb-Klasse von cross-Klasse mit Margin ≥ 8.
    """
    rng = np.random.default_rng(20260525)
    arr = _marble(rng)
    path = target_dir / "marble_b.png"
    save_image(arr, path)
    return path


def make_wood_a(target_dir: Path) -> Path:
    """Holz-Variante A — vertikale Streifen, Frequenz 48 px (innerhalb pHash-DCT)."""
    rng = np.random.default_rng(20260522)
    arr = _wood(rng, frequency=48.0, phase=0.0)
    path = target_dir / "wood_a.png"
    save_image(arr, path)
    return path


def make_wood_b(target_dir: Path) -> Path:
    """Holz-Variante B — gleiche Frequenz und Phase wie wood_a, anderer Detail-Seed.

    pHash ist sehr phasen-empfindlich (DCT-Bins ändern sich mit jedem Phase-Shift); Variation läuft
    daher ausschließlich über das Detail-Noise (Wortlaut: „Variation von wood_a, anderer Seed").
    """
    rng = np.random.default_rng(20260523)
    arr = _wood(rng, frequency=48.0, phase=0.0)
    path = target_dir / "wood_b.png"
    save_image(arr, path)
    return path


GENERATORS = (
    make_marble_a,
    make_marble_b,
    make_wood_a,
    make_wood_b,
)

SAMPLE_NAMES: tuple[str, ...] = (
    "marble_a",
    "marble_b",
    "wood_a",
    "wood_b",
)


def generate_all(target_dir: Path) -> list[Path]:
    """Schreibt alle vier Samples nach ``target_dir`` und liefert die Pfade."""
    target_dir.mkdir(parents=True, exist_ok=True)
    return [generator(target_dir) for generator in GENERATORS]
