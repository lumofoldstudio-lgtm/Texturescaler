"""Pytest-Fixtures für TextureScaler.

Erzeugt die definierten Test-Bilder zur Session-Lifetime in einen tmp-Pfad. Die
Generator-Funktionen sind nach :mod:`backend.tests._fixture_generators` ausgelagert, damit
``scripts/generate_test_fixtures.py`` dieselbe Logik deterministisch in ``backend/tests/fixtures/``
schreiben kann.

Zusätzlich werden die AI-spezifischen Session-Fixtures ``lama_pipeline_session`` und
``ai_samples_dir`` für die ``@pytest.mark.ai``-Sanity-Suite bereitgestellt. Beide skippen mit
Klartext-Hinweis, wenn ihre Vorbedingung (Modell-Cache bzw. Sample-Ordner) fehlt — **kein
Auto-Download** im Test.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from backend.api import security
from backend.tests._fixture_generators import (
    make_corrupt_jpg,
    make_exif_rotated_jpg,
    make_gradient_png,
    make_grayscale_png,
    make_solid_red_bmp,
    make_solid_red_png,
    make_solid_red_tiff,
    make_solid_red_webp,
    make_with_alpha_png,
)
from backend.utils import model_store


@pytest.fixture(scope="session")
def fixture_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("textur_fixtures")


@pytest.fixture(scope="session")
def solid_red_png(fixture_dir: Path) -> Path:
    return make_solid_red_png(fixture_dir)


@pytest.fixture(scope="session")
def solid_red_tiff(fixture_dir: Path) -> Path:
    return make_solid_red_tiff(fixture_dir)


@pytest.fixture(scope="session")
def solid_red_bmp(fixture_dir: Path) -> Path:
    return make_solid_red_bmp(fixture_dir)


@pytest.fixture(scope="session")
def solid_red_webp(fixture_dir: Path) -> Path:
    return make_solid_red_webp(fixture_dir)


@pytest.fixture(scope="session")
def gradient_png(fixture_dir: Path) -> Path:
    return make_gradient_png(fixture_dir)


@pytest.fixture(scope="session")
def grayscale_png(fixture_dir: Path) -> Path:
    return make_grayscale_png(fixture_dir)


@pytest.fixture(scope="session")
def with_alpha_png(fixture_dir: Path) -> Path:
    return make_with_alpha_png(fixture_dir)


@pytest.fixture(scope="session")
def exif_rotated_jpg(fixture_dir: Path) -> Path:
    return make_exif_rotated_jpg(fixture_dir)


@pytest.fixture(scope="session")
def corrupt_jpg(fixture_dir: Path) -> Path:
    return make_corrupt_jpg(fixture_dir)


# --- AI-Sanity-Suite -------------------------------------------------


@pytest.fixture(scope="session")
def ai_samples_dir() -> Path:
    """Pfad zu den versionierten AI-Sample-Fixtures.

    Liegt **nicht** im Tmp-Pfad — die Sample-PNGs sind versionierter
    Bestandteil des Repos (siehe ``backend/tests/fixtures/ai_samples/``
    + Generatoren in :data:`backend.tests._fixture_generators.AI_SAMPLE_GENERATORS`).
    Skippt, wenn der Ordner leer ist (Generator nicht ausgeführt) —
    parametrisierte Sanity-Tests skippen dann ebenfalls per
    ``sample_path.is_file()``-Check.
    """
    path = Path(__file__).parent / "fixtures" / "ai_samples"
    if not any(path.glob("*.png")):
        pytest.skip(
            f"Keine AI-Sample-Fixtures in {path}. "
            f"Generator ausführen: `python scripts/generate_test_fixtures.py`."
        )
    return path


@pytest.fixture(scope="session")
def lama_pipeline_session() -> Any:
    """Lädt die LaMa-Onnx-FP32-Inpainting-Pipeline einmal pro Testlauf.

    Skippt mit Klartext-Hinweis, wenn das Onnx-Bundle nicht im Default-Cache
    (``~/.texturescaler/models/lama-onnx-fp32``) liegt — **kein Auto-Download** im Test. Sobald
    :data:`backend.utils.model_store.LAMA_ONNX_FP32_BUNDLE_SHA256` gepinnt ist, läuft die
    Integritätsprüfung beim Laden automatisch mit — Cache-Korruption schlägt mit
    :class:`backend.utils.model_store.ModelNotAvailableError` durch und landet hier als Skip mit
    Klartext.

    Cache-Pfad ist die Produktiv-Default ``~/.texturescaler/models``.
    Der Sinn ist explizit, das *gecachte* Modell zu testen — nicht
    eine Wegwerf-Kopie pro Lauf neu zu bauen.
    """
    bundle_dir = model_store.DEFAULT_CACHE_DIR / model_store.BUNDLE_SUBDIR
    if not model_store._bundle_is_present(bundle_dir):
        pytest.skip(
            "LaMa-Modell nicht im Cache. Erst "
            "`python -m backend.cli.model_download` ausführen, dann "
            "`pytest -m ai`."
        )
    try:
        return model_store.load_lama_pipeline()
    except model_store.ModelNotAvailableError as exc:
        pytest.skip(f"LaMa-Pipeline konnte nicht geladen werden: {exc}")


@pytest.fixture(autouse=True)
def _allow_test_host(monkeypatch: pytest.MonkeyPatch) -> None:
    """``TestClient`` meldet sich als Host ``testserver``."""
    monkeypatch.setattr(security, "ALLOWED_HOSTS", {*security.ALLOWED_HOSTS, "testserver"})
