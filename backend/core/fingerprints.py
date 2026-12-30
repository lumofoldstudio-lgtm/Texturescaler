"""Fingerprint-Modul — pHash + GLCM als Frozen-Dataclass.

Pure Pipeline-Funktionen ohne File-IO, FastAPI- oder Logger-Abhängigkeiten — analog zu
:mod:`backend.core.quilting` und :mod:`backend.core.upscaling`.

Strategische Entscheidungen:

* Der Wrapper kommt als ``backend/api/schemas/fingerprint.py``. ``schema_version=1`` ist der Anker
  für die Index-Migration und für additive V3-Felder (z. B. CLIP-Embeddings über
  ``schema_version=2``).
* **`imagehash`-Library für pHash.** ``imagehash.phash`` ist der gepflegte 8×8-DCT-Hash (64 bit).
  Eigenbau brächte keine Performance, aber Versions-Drift bei der Hex-Repräsentation. Speicherform:
  Python-``int`` intern, **Hex-String** in :meth:`Fingerprint.to_dict`, weil manche JSON-Parser
  64-bit-Ints auf 53 bit truncaten.
* **GLCM-Parameter sind fest.** ``levels=32`` (5-bit-Reduktion), ``distances=[1]``, vier
  Standard-Winkel, Pooling per Mittelwert für Rotation-Invarianz. Kein CLI-Flag — User-Tuning auf
  dieser Ebene ist nicht vorgesehen.
* **Distanzen sind die Bausteine, keine kombinierte Gewichtung.** :func:`phash_distance` und
  :func:`glcm_distance` bleiben pur; ``combined_distance`` ist Thema.

Stand: pHash, GLCM-Features, ``Fingerprint``-Dataclass und JSON-Round-Trip sind komplett.
:func:`compute_fingerprint` liefert ein voll besetztes Tupel — der ``glcm``-Default ``(0.0, 0.0,
0.0, 0.0)`` ist nur noch Konstruktions-Komfort, kein Stub-Pfad mehr. Das qualitative Ranking gegen
die vier prozeduralen Samples kommt.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import imagehash
import numpy as np
from PIL import Image
from skimage.feature import graycomatrix, graycoprops

PHASH_HASH_SIZE = 8
"""Default-Kantenlänge des pHash-Bit-Quadrats (8 → 64 bit)."""

PHASH_HEX_LEN = (PHASH_HASH_SIZE * PHASH_HASH_SIZE) // 4
"""Erwartete Hex-Länge: ``(hash_size**2) / 4`` Zeichen (64 bit → 16 Hex)."""

_GLCM_LEVELS = 32
"""Bit-Reduktion auf 5 bit: voller 256²-GLCM ist für 1024²-Bilder unnötig groß."""

_GLCM_DISTANCES: tuple[int, ...] = (1,)
"""Klassischer Nahbereich; größere Distanzen wären separates Feature."""

_GLCM_ANGLES: tuple[float, ...] = (0.0, np.pi / 4, np.pi / 2, 3 * np.pi / 4)
"""Vier Standard-Winkel; Pooling per Mittelwert erzeugt Rotation-Invarianz."""

_GLCM_PROPERTIES: tuple[str, ...] = ("contrast", "energy", "homogeneity", "correlation")
"""Reihenfolge der vier Floats im :class:`Fingerprint`-Tupel."""

_GLCM_REFERENCE_RANGES: tuple[tuple[float, float], ...] = (
    (0.0, 5000.0),  # contrast (geclippt; 1024²-uint8 typisch < 5000)
    (0.0, 1.0),  # energy
    (0.0, 1.0),  # homogeneity
    (-1.0, 1.0),  # correlation
)
"""Per-Feature Min-Max-Bereiche für die normierte Euclid-Distanz.

Ohne Normierung dominiert ``contrast`` (Range ~5000) alle anderen Features.
Werte außerhalb werden in :func:`glcm_distance` per ``np.clip`` an den
Range angelegt — selten, aber möglich bei Hochkontrast-Texturen.
"""


class FingerprintError(Exception):
    """Fehler im Fingerprint-Modul.

    Analog zu :class:`backend.core.quilting.QuiltError` und
    :class:`backend.core.upscaling.UpscaleError`. Wird geworfen bei
    Verletzungen der Vorbedingungen (Shape, dtype, Schema-Drift,
    Tupel-Länge) sowie beim JSON-Round-Trip.
    """


@dataclass(frozen=True, slots=True)
class Fingerprint:
    """Kompakter, JSON-serialisierbarer Texturen-Fingerabdruck.

    * ``phash`` — 64-bit Perceptual Hash als nicht-negatives Python-``int``.
    * ``glcm`` — vier Floats ``(contrast, energy, homogeneity, correlation)`` gemittelt über die
      vier GLCM-Standard-Winkel. Noch ein ``(0.0, 0.0, 0.0, 0.0)``-Stub; echte Werte.
    * ``schema_version`` — Index-Migrations-Anker. V3 wird per ``schema_version=2`` additiv
      erweitert (z. B. CLIP-Embedding-Slot).
    """

    phash: int
    glcm: tuple[float, float, float, float] = (0.0, 0.0, 0.0, 0.0)
    schema_version: int = 1

    def to_dict(self) -> dict[str, object]:
        """Serialisiert in eine JSON-kompatible ``dict``-Form.

        ``phash`` wird als **lower-case Hex-String** mit fester Breite (16 Zeichen für
        ``hash_size=8``) geschrieben — JSON-Parser, die Integer auf 53 bit beschränken, würden den
        vollen 64-bit-Wert sonst leise truncaten.
        """
        return {
            "phash": format(self.phash, f"0{PHASH_HEX_LEN}x"),
            "glcm": [float(v) for v in self.glcm],
            "schema_version": self.schema_version,
        }

    @classmethod
    def from_dict(cls, data: dict[str, object]) -> Fingerprint:
        """Rekonstruiert ein :class:`Fingerprint` aus :meth:`to_dict`-Output.

        Validiert Schema-Version, Feld-Anwesenheit, Typen und die GLCM-Tupel-Länge.
        """
        if not isinstance(data, dict):
            raise FingerprintError(f"erwarte dict, war {type(data).__name__}")

        version = data.get("schema_version")
        if version != 1:
            raise FingerprintError(f"unbekannte schema_version {version!r}; erwartet wird 1")

        phash_raw = data.get("phash")
        if not isinstance(phash_raw, str):
            raise FingerprintError(
                f"phash muss als Hex-String vorliegen, war {type(phash_raw).__name__}"
            )
        try:
            phash_int = int(phash_raw, 16)
        except ValueError as exc:
            raise FingerprintError(f"phash ist kein gültiger Hex-Wert: {phash_raw!r}") from exc
        if phash_int < 0:
            raise FingerprintError(f"phash muss nicht-negativ sein, war {phash_int}")

        glcm_raw = data.get("glcm")
        if not isinstance(glcm_raw, (list, tuple)):
            raise FingerprintError(f"glcm muss list/tuple sein, war {type(glcm_raw).__name__}")
        if len(glcm_raw) != 4:
            raise FingerprintError(f"glcm muss 4 Werte haben, hatte {len(glcm_raw)}")
        try:
            glcm_tuple = tuple(float(v) for v in glcm_raw)
        except (TypeError, ValueError) as exc:
            raise FingerprintError(
                f"glcm-Werte müssen float-konvertierbar sein: {glcm_raw!r}"
            ) from exc

        return cls(phash=phash_int, glcm=glcm_tuple, schema_version=1)


def _ndarray_to_pil(image: np.ndarray) -> Image.Image:
    """Konvertiert ein ``uint8``-RGB-Array in ein PIL-Image (lokal).

    Kein File-IO, nur ein In-Memory-View für die imagehash-API. Das verletzt die Regel „Pillow
    lädt, OpenCV rechnet" nicht — Pillow ist hier ein API-Adapter, kein Loader.
    """
    if not isinstance(image, np.ndarray):
        raise FingerprintError(f"image muss np.ndarray sein, war {type(image).__name__}")
    if image.ndim != 3 or image.shape[2] != 3:
        raise FingerprintError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise FingerprintError(f"image muss dtype uint8 haben, war {image.dtype}")
    return Image.fromarray(image, mode="RGB")


def phash(image: np.ndarray, *, hash_size: int = PHASH_HASH_SIZE) -> int:
    """Berechnet den Perceptual Hash eines RGB-Bildes als nicht-negatives ``int``.

    Der Default ``hash_size=8`` liefert 64 bit. Werte > 8 sind ein algorithmischer Tuning-Knob,
    werden nicht via CLI/Config exponiert.

    ``imagehash.phash`` macht intern bereits Grayscale-Konversion und Resize auf ``hash_size * 4``;
    wir übergeben das RGB-Bild direkt (kein Vorab-Grayscale, sonst doppelte Konversion).
    """
    pil = _ndarray_to_pil(image)
    hash_obj = imagehash.phash(pil, hash_size=hash_size)
    return int(str(hash_obj), 16)


def phash_distance(a: int, b: int) -> int:
    """Hamming-Distanz zweier pHash-Ints. Range ``[0, hash_size**2]``.

    Bei ``hash_size=8`` (Default) liegt das Ergebnis in ``[0, 64]``.
    Plattform-stabil (Bit-Operationen auf Python-``int``).
    """
    return (a ^ b).bit_count()


def _to_grayscale_reduced(image: np.ndarray) -> np.ndarray:
    """Konvertiert RGB → 5-bit-Grayscale für GLCM.

    Validiert Shape ``(H, W, 3)`` und dtype ``uint8`` — sonst
    :class:`FingerprintError`. Nutzt ``cv2.cvtColor(..., COLOR_RGB2GRAY)``
    statt eigener Luma-Formel: konsistent mit dem Stack und vermeidet
    Float-Round-Trip. Anschließend Bit-Reduktion auf
    :data:`_GLCM_LEVELS` Stufen via Integer-Division.
    """
    if not isinstance(image, np.ndarray):
        raise FingerprintError(f"image muss np.ndarray sein, war {type(image).__name__}")
    if image.ndim != 3 or image.shape[2] != 3:
        raise FingerprintError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise FingerprintError(f"image muss dtype uint8 haben, war {image.dtype}")
    gray = cv2.cvtColor(image, cv2.COLOR_RGB2GRAY)
    return (gray // (256 // _GLCM_LEVELS)).astype(np.uint8)


def glcm_features(image: np.ndarray) -> tuple[float, float, float, float]:
    """Berechnet die vier GLCM-Sanity-Features eines RGB-Bildes.

    Reihenfolge: ``(contrast, energy, homogeneity, correlation)``, jeweils gemittelt über
    :data:`_GLCM_ANGLES`. Auf konstanten Patches ist ``correlation`` mathematisch undefiniert
    (Division durch Standardabweichung 0); das Feature wird per ``np.nan_to_num(..., nan=0.0)`` auf
    0 gezogen — bewusste Konvention, keine Bug-Maskierung.
    """
    gray = _to_grayscale_reduced(image)
    glcm = graycomatrix(
        gray,
        distances=list(_GLCM_DISTANCES),
        angles=list(_GLCM_ANGLES),
        levels=_GLCM_LEVELS,
        symmetric=True,
        normed=True,
    )
    values: list[float] = []
    for prop in _GLCM_PROPERTIES:
        per_angle = graycoprops(glcm, prop)
        mean = float(np.nan_to_num(per_angle.mean(), nan=0.0))
        values.append(mean)
    return (values[0], values[1], values[2], values[3])


def glcm_distance(a: tuple[float, ...], b: tuple[float, ...]) -> float:
    """Euclid-Distanz zweier GLCM-Tupel auf normierten Achsen.

    Pro Feature wird per :data:`_GLCM_REFERENCE_RANGES` auf ``[0, 1]``
    skaliert und außerhalb-liegende Werte ``np.clip``-pt — sonst
    dominiert ``contrast`` mit seinem ~5000er-Range alles andere. Beide
    Tupel müssen exakt 4 Werte haben; sonst :class:`FingerprintError`.
    """
    if len(a) != 4 or len(b) != 4:
        raise FingerprintError(
            f"glcm_distance erwartet 4-Tupel, war len(a)={len(a)} len(b)={len(b)}"
        )
    diffs = []
    for value_a, value_b, (lo, hi) in zip(a, b, _GLCM_REFERENCE_RANGES, strict=True):
        span = hi - lo
        norm_a = (np.clip(value_a, lo, hi) - lo) / span
        norm_b = (np.clip(value_b, lo, hi) - lo) / span
        diffs.append(norm_a - norm_b)
    return float(np.sqrt(sum(d * d for d in diffs)))


def compute_fingerprint(image: np.ndarray) -> Fingerprint:
    """Berechnet einen vollen :class:`Fingerprint` für ein ``uint8``-RGB-Bild.

    Kombiniert :func:`phash` und :func:`glcm_features` in einem Aufruf. Beide Bausteine sind pure
    Funktionen — gleiche Eingabe liefert bit-identischen Fingerprint innerhalb einer Lib-Version
    (kein Seed nötig).
    """
    return Fingerprint(phash=phash(image), glcm=glcm_features(image))
