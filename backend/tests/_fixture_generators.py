"""Deterministische Erzeuger der Test-Fixtures.

Wird von zwei Stellen genutzt:

* ``backend/tests/conftest.py`` schreibt die Fixtures Session-weise in
  einen Pytest-Tmp-Pfad — Tests bleiben damit unabhängig vom On-Disk-
  Stand des Repos.
* ``scripts/generate_test_fixtures.py`` schreibt dieselben Bytes in
  ``backend/tests/fixtures/``, eingecheckt zur menschlichen Inspektion.

Der Modul-Name beginnt mit Unterstrich, damit Pytest die Datei nicht
versehentlich als Test-Modul einsammelt. Alle Funktionen nehmen ein
Zielverzeichnis und liefern den geschriebenen :class:`Path` zurück.
Bei gleicher Pillow-Version sind die Outputs bit-identisch zwischen
Aufrufen.
"""

from __future__ import annotations

import random
from pathlib import Path

import numpy as np
from PIL import Image

EXIF_ORIENTATION_TAG = 0x0112
EXIF_ROTATE_90_CW = 6


def _save_solid_red(target_dir: Path, suffix: str, **save_kwargs: object) -> Path:
    path = target_dir / f"solid_red_10x10{suffix}"
    Image.new("RGB", (10, 10), (255, 0, 0)).save(path, **save_kwargs)
    return path


def make_solid_red_png(target_dir: Path) -> Path:
    return _save_solid_red(target_dir, ".png")


def make_solid_red_tiff(target_dir: Path) -> Path:
    return _save_solid_red(target_dir, ".tiff")


def make_solid_red_bmp(target_dir: Path) -> Path:
    return _save_solid_red(target_dir, ".bmp")


def make_solid_red_webp(target_dir: Path) -> Path:
    # Lossless, damit Round-Trip-Tests pixelgenau bleiben.
    return _save_solid_red(target_dir, ".webp", lossless=True)


def make_gradient_png(target_dir: Path) -> Path:
    path = target_dir / "gradient_64x64.png"
    arr = np.zeros((64, 64, 3), dtype=np.uint8)
    ramp = np.linspace(0, 255, 64, dtype=np.uint8)
    arr[..., 0] = ramp[None, :]  # R wächst nach rechts
    arr[..., 1] = ramp[:, None]  # G wächst nach unten
    Image.fromarray(arr, mode="RGB").save(path)
    return path


def make_grayscale_png(target_dir: Path) -> Path:
    """Single-Channel-Bild (Mode ``L``) — deckt den Non-RGB/Non-RGBA-Pfad ab."""
    path = target_dir / "grayscale_16x16.png"
    arr = np.tile(np.linspace(0, 255, 16, dtype=np.uint8), (16, 1))
    Image.fromarray(arr, mode="L").save(path)
    return path


def make_with_alpha_png(target_dir: Path) -> Path:
    """RGBA 32×32: linke Hälfte transparent, rechte Hälfte deckend rot."""
    path = target_dir / "with_alpha_32x32.png"
    arr = np.zeros((32, 32, 4), dtype=np.uint8)
    arr[:, 16:, 0] = 255  # rot
    arr[:, 16:, 3] = 255  # voll deckend
    Image.fromarray(arr, mode="RGBA").save(path)
    return path


def make_exif_rotated_jpg(target_dir: Path) -> Path:
    """JPEG mit Rohgröße 64×32 (W×H) und EXIF-Tag 6 (Rotate 90 CW).

    Nach ``ImageOps.exif_transpose`` ist das Bild visuell 32×64 (W×H);
    NumPy-Shape ist entsprechend ``(64, 32, 3)``.
    """
    path = target_dir / "exif_rotated_64x32.jpg"
    img = Image.new("RGB", (64, 32), (128, 64, 200))
    exif = img.getexif()
    exif[EXIF_ORIENTATION_TAG] = EXIF_ROTATE_90_CW
    img.save(path, exif=exif.tobytes())
    return path


def make_corrupt_jpg(target_dir: Path) -> Path:
    """50 Bytes deterministischer Müll (Seed 42) — kein gültiges Bildformat."""
    path = target_dir / "corrupt.jpg"
    rng = random.Random(42)
    path.write_bytes(rng.randbytes(50))
    return path


GENERATORS = (
    make_solid_red_png,
    make_solid_red_tiff,
    make_solid_red_bmp,
    make_solid_red_webp,
    make_gradient_png,
    make_grayscale_png,
    make_with_alpha_png,
    make_exif_rotated_jpg,
    make_corrupt_jpg,
)


def generate_all(target_dir: Path) -> list[Path]:
    """Schreibt alle Fixtures nach ``target_dir`` und liefert die Pfade."""
    target_dir.mkdir(parents=True, exist_ok=True)
    return [generator(target_dir) for generator in GENERATORS]


# Versionierte Platzhalter-Texturen für die ``@pytest.mark.ai``-Sanity-Suite.
# Bewusst prozedural (kein Polyhaven-Download im Repo-Setup, kein Hersteller-
# Material), damit der Generator deterministisch und ohne Netz reproduzierbar
# bleibt und das Repo keine externe Lizenz-Last trägt. Echte Hersteller-/
# Polyhaven-Samples gehören in ``backend/tests/_real_samples_ignored/``
# (gitignored) und dienen der Sichtprüfung, nicht für die
# automatisierten Sanity-Tests.
#
# Charakteristik: drei Texturen, die qualitativ verschieden genug sind, dass
# GLCM-Distanz / Mean-Std-Properties trennscharf werden — *nicht* fotorealistisch,
# aber strukturreich (Multi-Frequenz-Variation, mittlere Korrelationslängen).

#: Default-Kantenlänge der AI-Fixtures. 256 hält die PNGs klein (< 200 KB),
#: liegt unter der LaMa-Untergrenze ``MIN_SIDE_PX = 512`` — der Sanity-Test
#: resamplet das Sample beim Aufruf von ``generate_seamless_tile`` ohnehin
#: auf ein Vielfaches von 64 zwischen ``[MIN_SIDE_PX, MAX_SIDE_PX]``.
AI_SAMPLE_SIZE: int = 256


def _bilinear_upsample(small: np.ndarray, target_h: int, target_w: int) -> np.ndarray:
    """Bilineares Upsampling über PIL — vermeidet cv2-Abhängigkeit in den
    Fixture-Generatoren (cv2 ist Produktiv-Dep, aber Fixture-Setup soll
    minimal sein) und ist deterministisch über Pillow-Versionen hinweg
    für gleich-skalige Resizes.
    """
    pil = Image.fromarray(np.clip(small * 255.0, 0, 255).astype(np.uint8), mode="L")
    up = pil.resize((target_w, target_h), Image.Resampling.BILINEAR)
    return np.asarray(up, dtype=np.float32) / 255.0


def _fractal_noise(size: int, seed: int, *, octaves: int = 4) -> np.ndarray:
    """Additive Fractal-Noise auf ``[0, 1]`` durch Summieren mehrerer
    upgesampelter Low-Res-Random-Felder mit halbierter Amplitude pro Oktave.

    Liefert eine ``(size, size)``-float32-Map. Deterministisch über
    ``np.random.default_rng(seed)`` — keine Pillow-Resize-Drift, weil das
    Low-Res-Raster pro Oktave aus dem RNG kommt und PIL ein bit-identisches
    Bilinear-Upsampling liefert (für reine Up-Skalierung ohne Antialiasing).
    """
    rng = np.random.default_rng(seed)
    field = np.zeros((size, size), dtype=np.float32)
    amplitude = 1.0
    for octave in range(octaves):
        low = max(4, 2 ** (octave + 2))
        low = min(low, size)
        small = rng.random((low, low), dtype=np.float32)
        up = _bilinear_upsample(small, size, size)
        field += up * amplitude
        amplitude *= 0.5
    field -= field.min()
    field /= field.max() + 1e-9
    return field


def make_ai_sample_marble(target_dir: Path) -> Path:
    """Marmor-ähnliche Textur: Fractal-Noise moduliert mit einer
    Sinus-Wellen-Achse — erzeugt schmierige, gerichtete Streifen mit
    feinkörnigem Detail (charakteristisch für GLCM-Korrelations-Tests).
    """
    path = target_dir / "ai_sample_marble.png"
    size = AI_SAMPLE_SIZE
    noise = _fractal_noise(size, seed=20260512, octaves=5)
    coords_y, coords_x = np.mgrid[0:size, 0:size].astype(np.float32)
    stripes = 0.5 + 0.5 * np.sin((coords_x + 0.6 * coords_y) * (2 * np.pi / 80.0))
    field = 0.55 * noise + 0.45 * stripes
    field = np.clip(field, 0.0, 1.0)
    rgb = np.stack([field * 0.92, field * 0.88, field * 0.82], axis=-1)
    arr = np.clip(rgb * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path)
    return path


def make_ai_sample_stone(target_dir: Path) -> Path:
    """Stein-ähnliche Textur: kontrastreiche Fractal-Noise mit härteren
    Bändern (höhere Oktav-Anzahl + Schwellwert-Klammer) — kürzere
    Korrelationslänge als Marmor, breiteres Histogramm.
    """
    path = target_dir / "ai_sample_stone.png"
    size = AI_SAMPLE_SIZE
    noise = _fractal_noise(size, seed=20260513, octaves=6)
    field = 1.0 / (1.0 + np.exp(-8.0 * (noise - 0.5)))
    rgb = np.stack([field * 0.78, field * 0.82, field * 0.86], axis=-1)
    arr = np.clip(rgb * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path)
    return path


def make_ai_sample_wood(target_dir: Path) -> Path:
    """Holz-ähnliche Textur: konzentrische Ringe (radial-modulierte
    Sinus-Wellen) verzerrt durch Low-Frequency-Noise — stark gerichtetes
    GLCM-Profil, ungleichmäßiges Mean pro Achse.
    """
    path = target_dir / "ai_sample_wood.png"
    size = AI_SAMPLE_SIZE
    coords_y, coords_x = np.mgrid[0:size, 0:size].astype(np.float32)
    center_y, center_x = size * 0.3, -size * 0.4
    radius = np.sqrt((coords_x - center_x) ** 2 + (coords_y - center_y) ** 2)
    distortion = _fractal_noise(size, seed=20260514, octaves=3) * 18.0
    rings = 0.5 + 0.5 * np.sin((radius + distortion) * (2 * np.pi / 22.0))
    grain = _fractal_noise(size, seed=20260515, octaves=4) * 0.25
    field = np.clip(0.7 * rings + 0.3 * grain, 0.0, 1.0)
    rgb = np.stack([0.30 + field * 0.55, 0.18 + field * 0.45, 0.10 + field * 0.30], axis=-1)
    arr = np.clip(rgb * 255.0, 0, 255).astype(np.uint8)
    Image.fromarray(arr, mode="RGB").save(path)
    return path


AI_SAMPLE_GENERATORS = (
    make_ai_sample_marble,
    make_ai_sample_stone,
    make_ai_sample_wood,
)


def generate_ai_samples(target_dir: Path) -> list[Path]:
    """Sub-Verzeichnis ist Konvention — die Sanity-Suite parametrisiert über
    den Konstanten-Namen ``SAMPLE_NAMES`` und löst zur Laufzeit
    ``<ai_samples_dir>/<name>.png`` auf; fehlt eine Datei, wird der
    einzelne Case mit Klartext-Hinweis übersprungen, ohne den Rest der
    Suite zu kippen.
    """
    sub = target_dir / "ai_samples"
    sub.mkdir(parents=True, exist_ok=True)
    return [generator(sub) for generator in AI_SAMPLE_GENERATORS]
