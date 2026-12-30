"""Ähnlichkeits-Komposition über Distanz-Bausteine + Index.

Pure Pipeline-Funktionen + ein O(n)-Iterator über :class:`TextureIndex`
— **kein** File-IO, **kein** FastAPI/HTTP/Pydantic-Import, **kein**
numpy/cv2/skimage/imagehash-Import (die kommen transitiv über
:mod:`backend.core.fingerprints` und :mod:`backend.core.index_store`).

Strategische Entscheidungen:

* **Lineare Gewichtung.** ``combined_distance`` ist die gewichtete Summe der **normierten** pHash-
  und GLCM-Distanzen. Default-Gewichte ``(0.5, 0.5)`` (Modul-Konstante :data:`_DEFAULT_WEIGHTS`).
  Die empirische Validierung läuft über den Sample-Ranking-Test in ``test_similarity_ranking.py``.
  Gewichte sind **nicht** CLI-exponiert — User-Tuning auf dieser Ebene ist nicht vorgesehen.
* **pHash-Normierung.** ``phash_norm = phash_distance / PHASH_HASH_SIZE**2``. Bei
  Default-``hash_size=8`` ergibt das Division durch 64; bei einer späteren Erweiterung auf
  ``hash_size=16`` (V3) passt die Normierung automatisch.
* **GLCM-Normierung.** ``glcm_norm = glcm_distance / sqrt(4)``. ``glcm_distance`` liefert Euclid
  auf 4 bereits-normierten Achsen, max-Wert daher ``sqrt(4) = 2``.
* **Score-Mapping linear.** ``score = 100.0 * (1.0 - distance)``. Distanz 0 ↔ Score 100, Distanz 1
  ↔ Score 0. Linear, weil Anwender „85 %" intuitiv als „ziemlich ähnlich" lesen. Float-Rauschen am
  Rand wird per Min/Max abgeclippt (siehe :func:`score_from_distance`).
* **:class:`SearchHit`-Dataclass + sortierte ``list``.** Frozen, symmetrisch zu
  :class:`backend.core.fingerprints.Fingerprint` und :class:`backend.core.index_store.IndexEntry`.
  Sortiert nach ``-score`` (höchster Treffer zuerst), Tie-Break alphabetisch nach ``relative_path``
  (Determinismus für Tests und Diffs).
* **Naive Python-Schleife.** Für 100 Einträge liegt der Vergleich im Mikrosekunden-Bereich pro
  Paar; eine numpy-Vektorisierung wäre premature optimization.

Stand: Distanz-Komposition + Score-Mapping + ``top_n``-API komplett. CLI-Wrapper kommt.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from backend.core.fingerprints import (
    PHASH_HASH_SIZE,
    Fingerprint,
    glcm_distance,
    phash_distance,
)
from backend.core.index_store import TextureIndex

_DEFAULT_WEIGHTS: tuple[float, float] = (0.5, 0.5)
"""pHash- und GLCM-Anteil in der linearen Kombination.

Startpunkt 0.5/0.5; empirisch validiert über den Sample-Ranking-Test
(``test_similarity_ranking.py``). Passt die Reihenfolge
bei echten Texturen nicht, ist diese Konstante der erste Hebel.
"""

_GLCM_FEATURE_COUNT: int = 4
"""Lokale Konstante statt magischer Zahl."""

_WEIGHT_SUM_TOLERANCE: float = 1e-6
"""Numerische Toleranz für die ``sum(weights) ≈ 1.0``-Prüfung."""

_SCORE_CLIP_TOLERANCE: float = 1e-9
"""Float-Rauschen am Distanz-Rand (vgl. :func:`score_from_distance`).

Eingaben innerhalb ``[-tol, 1+tol]`` werden auf ``[0, 1]`` geclippt;
weiter außerhalb ist ein echter Bug → Exception.
"""


class SimilarityError(Exception):
    """Fehler im Ähnlichkeits-Modul.

    Analog zu :class:`backend.core.fingerprints.FingerprintError` und
    :class:`backend.core.index_store.IndexStoreError`. Wird geworfen bei
    ungültigen Gewichten (Länge ≠ 2, negativ, Summe ≠ 1) und bei
    negativem ``n`` in :func:`top_n`. Distanz-Eingaben außerhalb des
    Toleranzbands in :func:`score_from_distance` werfen ebenfalls
    diesen Exception-Typ.
    """


@dataclass(frozen=True, slots=True)
class SearchHit:
    """Ein Treffer in der :func:`top_n`-Ergebnisliste.

    * ``relative_path`` — POSIX-Forward-Slash, aus
      :class:`backend.core.index_store.IndexEntry` übernommen.
    * ``score`` — ``[0, 100]``, kosmetisch für Anwender und UI.
    * ``distance`` — ``[0, 1]``, die rohe Größe für Debug/Diff. Doppelte
      Speicherung kostet 8 Bytes pro Hit (vernachlässigbar), erlaubt
      aber CLI-Fragen der Form „warum ist Score 73 und nicht 80?"
      ohne den Score zurückzurechnen.
    """

    relative_path: str
    score: float
    distance: float


def _validate_weights(weights: tuple[float, float]) -> None:
    """Validiert das Gewichts-Tupel für :func:`combined_distance`.

    Hebt :class:`SimilarityError` bei Länge ≠ 2, negativen Einträgen
    oder Summe ≠ 1.0 (Toleranz :data:`_WEIGHT_SUM_TOLERANCE`).
    """
    if len(weights) != 2:
        raise SimilarityError(
            f"weights muss ein 2-Tupel (w_phash, w_glcm) sein, war len={len(weights)}"
        )
    w_phash, w_glcm = weights
    if w_phash < 0.0 or w_glcm < 0.0:
        raise SimilarityError(f"weights müssen >= 0 sein, war ({w_phash}, {w_glcm})")
    total = w_phash + w_glcm
    if abs(total - 1.0) > _WEIGHT_SUM_TOLERANCE:
        raise SimilarityError(
            f"weights müssen sich auf 1.0 summieren (±{_WEIGHT_SUM_TOLERANCE:g}), "
            f"war ({w_phash}, {w_glcm}) Summe={total}"
        )


def combined_distance(
    a: Fingerprint,
    b: Fingerprint,
    *,
    weights: tuple[float, float] = _DEFAULT_WEIGHTS,
) -> float:
    """Lineare gewichtete Summe der normierten pHash- und GLCM-Distanzen.

    * ``phash_norm = phash_distance(a, b) / PHASH_HASH_SIZE**2``.
    * ``glcm_norm = glcm_distance(a, b) / sqrt(_GLCM_FEATURE_COUNT)``.
    * Rückgabe ``weights[0] * phash_norm + weights[1] * glcm_norm`` in
      ``[0, 1]`` (Beide Bausteine sind in ``[0, 1]``, Gewichts-Summe = 1).

    Gewichte werden über :func:`_validate_weights` geprüft. Identische
    Fingerprints liefern exakt ``0.0`` (Self-Distance-Garantie, vgl.
    Property-Test in ``test_similarity_distance.py``).
    """
    _validate_weights(weights)
    phash_norm = phash_distance(a.phash, b.phash) / (PHASH_HASH_SIZE * PHASH_HASH_SIZE)
    glcm_norm = glcm_distance(a.glcm, b.glcm) / math.sqrt(_GLCM_FEATURE_COUNT)
    return weights[0] * phash_norm + weights[1] * glcm_norm


def score_from_distance(distance: float) -> float:
    """Score-Mapping ``100 * (1 - distance)`` mit Float-Rand-Clipping.

    Eingaben innerhalb ``[-tol, 1+tol]`` werden auf ``[0, 1]`` geclippt
    (Toleranz :data:`_SCORE_CLIP_TOLERANCE`) — bewusste Konvention, damit
    Float-Rauschen aus :func:`combined_distance` nicht zu „Score
    100.0000000001" oder „Score -0.0000000001" führt. Echte Verstöße
    (z. B. ``distance = -0.5``) hebt :class:`SimilarityError`.
    """
    if distance < -_SCORE_CLIP_TOLERANCE or distance > 1.0 + _SCORE_CLIP_TOLERANCE:
        raise SimilarityError(
            f"distance muss in [0, 1] liegen (±{_SCORE_CLIP_TOLERANCE:g}), war {distance}"
        )
    clipped = min(1.0, max(0.0, distance))
    return 100.0 * (1.0 - clipped)


def top_n(
    query: Fingerprint,
    index: TextureIndex,
    n: int = 10,
    *,
    weights: tuple[float, float] = _DEFAULT_WEIGHTS,
) -> list[SearchHit]:
    """Liefert die ``n`` ähnlichsten Einträge zu ``query`` aus ``index``.

    * Naive Schleife: ein :func:`combined_distance`-Aufruf pro Eintrag, lineares Iterieren über
      ``index.entries.values()``.
    * Sortierung: ``(-score, relative_path)`` — höchster Score zuerst,
      bei Gleichstand alphabetisch (Determinismus für Tests/Diffs).
    * ``n > len(index.entries)`` → komplette sortierte Liste.
    * ``n == 0`` → leere Liste (defensiv, kein Sonderfall).
    * ``n < 0`` → :class:`SimilarityError`.
    * Leerer Index → leere Liste, kein Fehler.

    ``weights`` wird einmal vorab in :func:`combined_distance` validiert
    (über den ersten Aufruf bzw. einen No-Op bei leerem Index — daher
    vorab explizit prüfen, damit der Fehler-Pfad symmetrisch bleibt).
    """
    if n < 0:
        raise SimilarityError(f"n muss >= 0 sein, war {n}")
    _validate_weights(weights)

    hits: list[SearchHit] = []
    for entry in index.entries.values():
        distance = combined_distance(query, entry.fingerprint, weights=weights)
        score = score_from_distance(distance)
        hits.append(
            SearchHit(
                relative_path=entry.relative_path,
                score=score,
                distance=distance,
            )
        )

    hits.sort(key=lambda hit: (-hit.score, hit.relative_path))
    return hits[:n]
