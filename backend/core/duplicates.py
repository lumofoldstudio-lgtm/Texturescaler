"""Duplikat-Cluster auf pHash-Hamming.

Modul ohne File-IO, FastAPI-/HTTP-/Pydantic-Imports und ohne
cv2/skimage/imagehash-Direktimports — die kommen transitiv über
:mod:`backend.core.fingerprints` (für :func:`phash_distance`) und
:mod:`backend.core.index_store` (für :class:`TextureIndex`).
Schicht-Vertrag analog zu :mod:`backend.core.similarity`.

Strategische Entscheidungen:

* **Schwelle: nur pHash, drei diskrete Stufen.** Default ``hamming_threshold = 5`` (UI „Normal");
  UI exponiert ``3 / 5 / 10`` (Streng / Normal / Locker). GLCM **bewusst** nicht in die
  Cluster-Bedingung — Holzmaserungen mit ähnlicher GLCM-Statistik würden sonst fälschlich
  zusammengefasst.
* **Algorithmus: Breitensuche über vektorisierte Hamming-Abstände.** Identische Hashes werden
  vorher gebündelt. Exakt gleiches Ergebnis wie der Vergleich aller Paare (Referenz in
  ``test_duplicates_exact.py``).
* **Match-Bezug: Hamming zum Cluster-Zentroid.** Pro Cluster ist der Zentroid der Eintrag mit
  minimaler Summe-Hamming zu allen anderen Mitgliedern; Tie-Break alphabetisch. UI rechnet daraus
  ``100 * (1 - hamming / hash_bits)``-%-Badge (Frontend-Mapping in
  ``src/lib/duplicate_scoring.ts``). Begründung gegen Mittelwert-Hamming: pHash ist kein Vektor,
  mittlere Hamming wäre ungewöhnlich für Anwender.
* **Strictness-Range:** ``hamming_threshold`` ∈ ``[0, 64]`` — passt zu ``PHASH_HASH_SIZE = 8`` (64
  bit). Out-of-Range hebt :class:`DuplicatesError`.

Deterministik-Garantien:

* Cluster-Reihenfolge sortiert nach ``min(member.relative_path)``;
  ``cluster_id`` ist der 0-basierte Index nach dieser Sortierung.
* Innerhalb eines Clusters sind die Member alphabetisch nach
  ``relative_path`` sortiert.
* Zentroid-Wahl: minimale Summe-Hamming, Tie-Break alphabetisch.
* Singletons (Einzeleinträge ohne Cluster-Partner) wandern in ein
  separates Tuple, nicht in ``clusters``. Reihenfolge alphabetisch.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from backend.core.fingerprints import phash_distance
from backend.core.index_store import TextureIndex

HAMMING_MIN = 0
"""Untere Grenze für ``hamming_threshold`` (identische pHashes)."""

HAMMING_MAX = 64
"""Obere Grenze: ``PHASH_HASH_SIZE = 8`` → 64 bit."""

DEFAULT_HAMMING_THRESHOLD = 5
"""Default-Schwelle (UI „Normal")."""


class DuplicatesError(Exception):
    """Fehler im Duplikat-Modul.

    Analog zu :class:`backend.core.similarity.SimilarityError` und
    :class:`backend.core.fingerprints.FingerprintError`. Aktuell nur ein
    Pfad: ``hamming_threshold`` außerhalb ``[HAMMING_MIN, HAMMING_MAX]``.
    """


@dataclass(frozen=True, slots=True)
class ClusterMember:
    """Ein Mitglied in einem :class:`Cluster`.

    * ``relative_path`` — POSIX-Forward-Slash, aus
      :class:`backend.core.index_store.IndexEntry` übernommen.
    * ``hamming_to_centroid`` — Hamming-Distanz zum Cluster-Zentroid im pHash-Sinn. Der Zentroid
      selbst trägt ``0``.
    """

    relative_path: str
    hamming_to_centroid: int


@dataclass(frozen=True, slots=True)
class Cluster:
    """Gruppe von mindestens zwei pHash-ähnlichen Index-Einträgen.

    * ``cluster_id`` — 0-basiert nach deterministischer Cluster-
      Sortierung (Sort über ``min(member.relative_path)``). Kein Hash,
      keine UUID — Tests verlassen sich auf vorhersagbare IDs.
    * ``members`` — Tupel mit ≥ 2 :class:`ClusterMember`-Einträgen,
      alphabetisch nach ``relative_path`` sortiert. Singletons werden
      nicht als :class:`Cluster` ausgegeben (separates ``singletons``-
      Tuple in :class:`DuplicateResult`).
    """

    cluster_id: int
    members: tuple[ClusterMember, ...]


@dataclass(frozen=True, slots=True)
class DuplicateResult:
    """Rückgabe von :func:`find_duplicate_clusters`.

    * ``clusters`` — nur Multi-Member-Cluster (≥ 2 Einträge).
    * ``singletons`` — Einzeleinträge ohne Cluster-Partner,
      alphabetisch sortiert. Frontend-„Unique"-Sektion am Grid-Ende.
    * ``hamming_threshold`` — Echo des Inputs, damit die UI weiß,
      welche Strenge sie gerade darstellt (Re-Render bei Wechsel).
    * ``total_compared`` — ``len(index.entries)``; UI-Footer
      „X von Y Texturen verglichen".
    """

    clusters: tuple[Cluster, ...]
    singletons: tuple[str, ...]
    hamming_threshold: int
    total_compared: int


def _group_hashes(unique: np.ndarray, threshold: int) -> list[np.ndarray]:
    """Zusammenhangskomponenten verschiedener Hashes (Hamming <= ``threshold``).

    Breitensuche: Jeder Hash wird einmal gegen alle noch nicht zugeordneten
    verglichen, vektorisiert über XOR und Bit-Zählung. Das Ergebnis ist
    dasselbe wie beim Vergleich aller Paare.

    Returns:
        Liste von Index-Arrays in ``unique``.
    """
    groups: list[np.ndarray] = []
    remaining = np.arange(unique.size)
    while remaining.size:
        members = [remaining[:1]]
        frontier = [int(remaining[0])]
        remaining = remaining[1:]
        while frontier and remaining.size:
            distance = np.bitwise_count(unique[remaining] ^ unique[frontier.pop()])
            near = distance <= threshold
            if near.any():
                found = remaining[near]
                members.append(found)
                frontier.extend(found.tolist())
                remaining = remaining[~near]
        groups.append(np.concatenate(members))
    return groups


def _choose_centroid(paths: list[str], phashes: dict[str, int]) -> str:
    """Wählt den pHash-Zentroid eines Clusters.

    Minimum-Summe-Hamming-Eintrag; Tie-Break alphabetisch. ``paths``
    muss vorab alphabetisch sortiert sein. Gleiche Hashes haben gleiche
    Summen und werden nur einmal gerechnet, gewichtet mit ihrer Anzahl.
    """
    hashes = np.array([phashes[p] for p in paths], dtype=np.uint64)
    unique, inverse, counts = np.unique(hashes, return_inverse=True, return_counts=True)
    sums = np.array([int((np.bitwise_count(unique ^ h) * counts).sum()) for h in unique])
    # ``argmin`` liefert den ersten, also alphabetisch kleinsten Treffer.
    return paths[int(np.argmin(sums[inverse]))]


def find_duplicate_clusters(
    index: TextureIndex,
    *,
    hamming_threshold: int = DEFAULT_HAMMING_THRESHOLD,
) -> DuplicateResult:
    """Findet pHash-Cluster im :class:`TextureIndex`.

    Algorithmus:

    1. Alle Pfade alphabetisch sortieren — Deterministik-Anker für
       Pair-Loop, Cluster-Reihenfolge und Centroid-Tie-Break.
    2. Identische Hashes bündeln und die verschiedenen über
       :func:`_group_hashes` zu Komponenten verbinden (gleiches Ergebnis wie
       ein Vergleich aller Paare).
    3. Komponenten einsammeln, Singletons separieren.
    4. Pro Multi-Member-Komponente: Zentroid wählen, ``hamming_to_centroid``
       berechnen.
    5. Cluster-Reihenfolge nach ``min(relative_path)`` sortieren,
       ``cluster_id`` 0-basiert vergeben.

    ``hamming_threshold`` Range-Check: ``[HAMMING_MIN, HAMMING_MAX]``,
    sonst :class:`DuplicatesError`. Leerer Index liefert leere Listen,
    kein Fehler.
    """
    if hamming_threshold < HAMMING_MIN or hamming_threshold > HAMMING_MAX:
        raise DuplicatesError(
            f"hamming_threshold muss in [{HAMMING_MIN}, {HAMMING_MAX}] liegen, "
            f"war {hamming_threshold}"
        )

    paths = sorted(index.entries.keys())
    phashes: dict[str, int] = {p: index.entries[p].fingerprint.phash for p in paths}
    total_compared = len(paths)

    # Iteration über ``paths`` (sortiert) → Member-Listen sind in jeder
    # Komponente bereits alphabetisch.
    unique, inverse = np.unique(
        np.array([phashes[p] for p in paths], dtype=np.uint64), return_inverse=True
    )
    component_of = np.empty(unique.size, dtype=np.int64)
    for number, group in enumerate(_group_hashes(unique, hamming_threshold)):
        component_of[group] = number
    components: dict[int, list[str]] = {}
    for path, component in zip(paths, component_of[inverse].tolist(), strict=True):
        components.setdefault(component, []).append(path)

    multi_components: list[list[str]] = []
    singletons: list[str] = []
    for members in components.values():
        if len(members) == 1:
            singletons.append(members[0])
        else:
            multi_components.append(members)

    # Cluster-Reihenfolge: alphabetisch nach erstem (= kleinstem) Member.
    multi_components.sort(key=lambda members: members[0])

    clusters: list[Cluster] = []
    for cluster_id, member_paths in enumerate(multi_components):
        centroid = _choose_centroid(member_paths, phashes)
        centroid_hash = phashes[centroid]
        cluster_members = tuple(
            ClusterMember(
                relative_path=path,
                hamming_to_centroid=phash_distance(centroid_hash, phashes[path]),
            )
            for path in member_paths
        )
        clusters.append(Cluster(cluster_id=cluster_id, members=cluster_members))

    singletons.sort()

    return DuplicateResult(
        clusters=tuple(clusters),
        singletons=tuple(singletons),
        hamming_threshold=hamming_threshold,
        total_compared=total_compared,
    )
