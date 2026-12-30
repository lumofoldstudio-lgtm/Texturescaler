"""Pydantic-Schemas für ``/api/v1/duplicates``.

Spiegelt :mod:`backend.core.duplicates` 1:1 in die API-Schicht:

* :class:`DuplicatesRequest` — nur ``hamming_threshold``.
* :class:`ClusterMemberSchema` / :class:`ClusterSchema` /
  :class:`DuplicatesResponse` — sind die Pydantic-Pendants zu den
  Frozen-Dataclasses :class:`backend.core.duplicates.ClusterMember`,
  :class:`backend.core.duplicates.Cluster` und
  :class:`backend.core.duplicates.DuplicateResult`.

Bewusste Doppelung Core/API: Core bleibt Pydantic-frei, API bleibt Pydantic-pur — der kleine
Kopier-Aufwand in der Endpoint-Funktion ist der Preis dafür.

Schicht-Hinweis: dieses Modul lebt unter :mod:`backend.api.schemas` und
darf :mod:`backend.core` **nicht** importieren — Schemas sind Vertrag,
nicht Compute.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

HAMMING_THRESHOLD_MIN = 0
"""Untere Grenze (identische pHashes; spiegelt ``HAMMING_MIN`` in Core)."""

HAMMING_THRESHOLD_MAX = 64
"""Obere Grenze (``PHASH_HASH_SIZE=8`` → 64 bit; spiegelt ``HAMMING_MAX``)."""


class DuplicatesRequest(BaseModel):
    """Request-Body für ``POST /api/v1/duplicates``.

    ``hamming_threshold`` ist im Schema offen ``[0, 64]``; das Frontend mappt drei diskrete Stufen
    darauf (Streng 3 / Normal 5 / Locker 10, siehe ``src/lib/duplicate_strictness.ts``).
    """

    hamming_threshold: int = Field(
        default=5,
        ge=HAMMING_THRESHOLD_MIN,
        le=HAMMING_THRESHOLD_MAX,
        description=(
            "pHash-Hamming-Schwelle für die Cluster-Bedingung. Zwei Einträge "
            "kommen in denselben Cluster, wenn ihre pHash-Hamming-Distanz "
            f"<= diesem Wert ist. Range ``[{HAMMING_THRESHOLD_MIN}, "
            f"{HAMMING_THRESHOLD_MAX}]``; Default ``5`` entspricht der UI-Stufe "
            "'Normal'."
        ),
    )


class ClusterMemberSchema(BaseModel):
    """Ein Mitglied in :class:`ClusterSchema.members`.

    ``hamming_to_centroid`` ist die Distanz zum pHash-Zentroid des
    Clusters; der Zentroid selbst trägt ``0``. Frontend mappt über
    :func:`mapHammingToScorePct` auf das %-Badge in der Kachel.
    """

    relative_path: str = Field(
        ...,
        description=(
            "POSIX-Forward-Slash-Pfad relativ zur Library-Wurzel — identisch "
            "zum Index-Schlüssel in ``_textureindex.json``."
        ),
    )
    hamming_to_centroid: int = Field(
        ...,
        ge=0,
        le=HAMMING_THRESHOLD_MAX,
        description=("Hamming-Distanz zum Cluster-Zentroid im pHash-Sinn. Zentroid selbst: ``0``."),
    )


class ClusterSchema(BaseModel):
    """Eine Gruppe mit mindestens zwei pHash-aehnlichen Einträgen.

    Singletons werden **nicht** als Cluster ausgegeben (separates
    :attr:`DuplicatesResponse.singletons`-Feld); ``members`` hat also mindestens zwei Einträge.
    Reihenfolge innerhalb ``members`` alphabetisch nach ``relative_path`` (Determinismus).
    """

    cluster_id: int = Field(
        ...,
        ge=0,
        description=(
            "0-basierter Index nach deterministischer Cluster-Sortierung "
            "(Sort über ``min(member.relative_path)``)."
        ),
    )
    members: list[ClusterMemberSchema] = Field(
        ...,
        min_length=2,
        description=(
            "Cluster-Mitglieder, alphabetisch nach ``relative_path``. "
            "Mindestens 2 Einträge — Singletons leben in "
            ":attr:`DuplicatesResponse.singletons`."
        ),
    )


class DuplicatesResponse(BaseModel):
    """Response-Body für ``POST /api/v1/duplicates`` (Status 200).

    Felder-Spiegel von :class:`backend.core.duplicates.DuplicateResult`.
    ``total_compared`` (``len(index.entries)``) ist für den UI-Footer
    „X von Y Texturen verglichen" gedacht.
    """

    clusters: list[ClusterSchema] = Field(
        ...,
        description=(
            "Multi-Member-Cluster, sortiert nach ``min(member.relative_path)``. "
            "Leer, wenn der Index keine paarweise ähnlichen Einträge hält."
        ),
    )
    singletons: list[str] = Field(
        ...,
        description=(
            "POSIX-Pfade von Einträgen ohne Cluster-Partner, alphabetisch "
            "sortiert. Frontend rendert sie in einer separaten Unique-Sektion "
            "am Grid-Ende."
        ),
    )
    hamming_threshold: int = Field(
        ...,
        ge=HAMMING_THRESHOLD_MIN,
        le=HAMMING_THRESHOLD_MAX,
        description=(
            "Echo des Request-Werts — UI kann veraltete Responses gegen die "
            "aktuell gewählte Strictness prüfen."
        ),
    )
    total_compared: int = Field(
        ...,
        ge=0,
        description=(
            "Anzahl der überprüften Index-Einträge (= ``len(index.entries)``). "
            "Für UI-Footer 'X von Y Texturen verglichen'."
        ),
    )
