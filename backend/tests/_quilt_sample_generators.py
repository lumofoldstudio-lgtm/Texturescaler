"""Deterministische Erzeuger der Quilt-Test-Samples.

Liefert die fünf synthetischen 128×128-Texturen, die für visuelle Sichtprüfung und für die Goldens
verwendet werden. Alle Samples sind ``uint8``-RGB, deterministisch über einen festen Seed pro
Generator, nutzen ausschließlich :mod:`numpy` und :mod:`PIL.Image` und enthalten keinerlei externe
Bilddaten.

Zwei Aufruf-Pfade:

* ``scripts/generate_quilt_test_samples.py`` schreibt die PNGs nach
  ``backend/tests/fixtures/quilt_samples/`` (eingecheckt).
* :func:`generate_all` kann von Tests/Scripts mit beliebigem Zielverzeichnis
  aufgerufen werden; bei gleicher Pillow-Version sind die Outputs
  bit-identisch zwischen Aufrufen.

Der Modul-Name beginnt mit Unterstrich, damit Pytest die Datei nicht
versehentlich als Test-Modul einsammelt.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

SAMPLE_PX = 128
"""Kantenlänge aller Samples in Pixeln (128×128, klein genug fürs Repo)."""


def _save_rgb(target_dir: Path, name: str, arr: np.ndarray) -> Path:
    if arr.dtype != np.uint8 or arr.shape != (SAMPLE_PX, SAMPLE_PX, 3):
        raise ValueError(f"unerwartete Sample-Shape/dtype: {arr.shape}, {arr.dtype}")
    path = target_dir / name
    Image.fromarray(arr, mode="RGB").save(path, optimize=True)
    return path


def _value_noise_2d(rng: np.random.Generator, size: int, scale: int) -> np.ndarray:
    """Bilinear interpoliertes 2-D-Value-Noise auf ``size×size`` mit Gitterweite ``scale``.

    Eigene Implementation, damit kein externes Perlin-Paket nötig wird.
    Bei ``scale = 8`` entstehen feinkörnige Strukturen, bei ``scale = 32``
    große Flecken — gleiches Verfahren in beiden ``perlin``-Samples.
    """
    grid_n = size // scale + 2
    grid = rng.random((grid_n, grid_n), dtype=np.float32)
    coords = np.arange(size, dtype=np.float32) / scale
    gi = coords.astype(np.int32)
    gf = coords - gi
    # Smoothstep-Falloff für weichere Übergänge als reine Linear-Interpolation.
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
    """Map ``[0, 1]``-Skalarfeld auf RGB durch lineare Interpolation zwischen zwei Farben."""
    a = np.asarray(color_a, dtype=np.float32)
    b = np.asarray(color_b, dtype=np.float32)
    f = np.clip(field, 0.0, 1.0).astype(np.float32)[..., None]
    out = a + (b - a) * f
    return np.clip(out, 0.0, 255.0).astype(np.uint8)


def make_noise_speckle(target_dir: Path) -> Path:
    """Gefärbtes Gauss-Rauschen, geringe Korrelation. Smoke-Test für Patch-Auswahl."""
    rng = np.random.default_rng(20260510)
    base = rng.normal(loc=0.5, scale=0.18, size=(SAMPLE_PX, SAMPLE_PX, 3))
    arr = np.clip(base * 255.0, 0.0, 255.0).astype(np.uint8)
    # Leichter Sepia-Bias, damit Channel-übergreifende Min-Cuts nicht entarten.
    tint = np.array([20, 5, -10], dtype=np.int16)
    arr = np.clip(arr.astype(np.int16) + tint, 0, 255).astype(np.uint8)
    return _save_rgb(target_dir, "noise_speckle.png", arr)


def make_noise_perlin_fine(target_dir: Path) -> Path:
    """Feinkörniges 2-D-Value-Noise (Skala 8 px). Testet Sub-Patch-Strukturen."""
    rng = np.random.default_rng(20260511)
    field = _value_noise_2d(rng, SAMPLE_PX, scale=8)
    arr = _to_uint8_rgb(field, (40, 30, 25), (220, 200, 180))
    return _save_rgb(target_dir, "noise_perlin_fine.png", arr)


def make_noise_perlin_coarse(target_dir: Path) -> Path:
    """Großskalige Flecken (Skala 32 px). Testet Patch-Übergänge auf großen Strukturen."""
    rng = np.random.default_rng(20260512)
    field = _value_noise_2d(rng, SAMPLE_PX, scale=32)
    arr = _to_uint8_rgb(field, (30, 60, 90), (200, 220, 240))
    return _save_rgb(target_dir, "noise_perlin_coarse.png", arr)


def make_streaks_diagonal(target_dir: Path) -> Path:
    """Gerichtete Diagonal-Streifen mit überlagertem Rauschen. Testet Anisotropie."""
    rng = np.random.default_rng(20260513)
    yy, xx = np.indices((SAMPLE_PX, SAMPLE_PX), dtype=np.float32)
    # Streifen alle ~10 px, 45° geneigt. sin() sorgt für weichen Übergang.
    streaks = 0.5 + 0.5 * np.sin((xx + yy) * (2.0 * np.pi / 10.0))
    noise = rng.normal(loc=0.0, scale=0.08, size=(SAMPLE_PX, SAMPLE_PX)).astype(np.float32)
    field = np.clip(streaks + noise, 0.0, 1.0)
    arr = _to_uint8_rgb(field, (50, 50, 60), (200, 180, 140))
    return _save_rgb(target_dir, "streaks_diagonal.png", arr)


def make_blobs_voronoi(target_dir: Path) -> Path:
    """Worley/Voronoi-ähnliche Zellen. Testet weiche Kanten und Patch-Selektion an Zellgrenzen."""
    rng = np.random.default_rng(20260514)
    n_seeds = 24
    seed_yx = rng.uniform(0.0, SAMPLE_PX, size=(n_seeds, 2)).astype(np.float32)
    seed_colors = rng.uniform(40, 220, size=(n_seeds, 3)).astype(np.float32)
    yy, xx = np.indices((SAMPLE_PX, SAMPLE_PX), dtype=np.float32)
    # Distanz-Matrix (n_seeds, H, W) — bei 24 Seeds und 128² ist das 1.5 MB float32.
    dy = yy[None, ...] - seed_yx[:, 0, None, None]
    dx = xx[None, ...] - seed_yx[:, 1, None, None]
    dist = np.sqrt(dy * dy + dx * dx)
    nearest = np.argmin(dist, axis=0)  # (H, W)
    arr = seed_colors[nearest]  # (H, W, 3)
    # Weiche Kanten: gewichteter Übergang anhand des zweitnächsten Seeds.
    sorted_dist = np.sort(dist, axis=0)
    edge = sorted_dist[1] - sorted_dist[0]
    softness = np.clip(edge / 4.0, 0.0, 1.0)[..., None]
    blurred = arr * softness + 128.0 * (1.0 - softness)
    return _save_rgb(target_dir, "blobs_voronoi.png", np.clip(blurred, 0.0, 255.0).astype(np.uint8))


GENERATORS = (
    make_noise_speckle,
    make_noise_perlin_fine,
    make_noise_perlin_coarse,
    make_streaks_diagonal,
    make_blobs_voronoi,
)

SAMPLE_NAMES: tuple[str, ...] = (
    "noise_speckle",
    "noise_perlin_fine",
    "noise_perlin_coarse",
    "streaks_diagonal",
    "blobs_voronoi",
)


def generate_all(target_dir: Path) -> list[Path]:
    """Schreibt alle fünf Samples nach ``target_dir`` und liefert die Pfade."""
    target_dir.mkdir(parents=True, exist_ok=True)
    return [generator(target_dir) for generator in GENERATORS]
