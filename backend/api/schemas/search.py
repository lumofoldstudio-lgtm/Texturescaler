"""Pydantic-Schemas für ``/api/v1/index`` und ``/api/v1/search``.

Drei Modelle, zwei Endpoints:

* :class:`IndexRequest` / :class:`IndexResponse` — ``POST /index`` startet einen Job-Pool-Lauf
  (analog ``/generate``). Antwort ist ``202`` mit ``job_id`` plus geschätzter
  ``total_entries``-Anzahl für den Toast-Progress.
* :class:`SearchRequest` / :class:`SearchResponse` / :class:`SearchHitSchema` — ``POST /search``
  ist synchron. Antwort ``200`` mit Treffer-Liste in einem Roundtrip; die O(n)-Iteration über den
  Index bleibt unter 50 ms für 1000 Einträge.

Bewusst **kein** ``folder``-Feld in den Requests — die aktive Library-Wurzel kommt aus
:func:`backend.api.routes.library.get_active_library_root`. Zwei Pfade zum selben Ordner wären
eine Drift-Quelle (welcher kanonisiert, welcher gilt).

Schicht-Hinweis: dieses Modul lebt unter :mod:`backend.api.schemas` und
ist Pydantic-pur — die Core-Spiegelung
(:class:`backend.core.similarity.SearchHit`) bleibt Frozen-Dataclass.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class IndexRequest(BaseModel):
    """Request-Body für ``POST /api/v1/index``.

    Kein ``folder``-Feld — Endpoint liest die aktive Library-Wurzel aus
    :func:`backend.api.routes.library.get_active_library_root`. Bei
    fehlender aktiver Library antwortet der Endpoint mit ``400``.
    """

    rebuild: bool = Field(
        default=False,
        description=(
            "Wenn ``true``, wird der bestehende ``_textureindex.json`` "
            "ignoriert und vollständig neu aufgebaut. Default ``false`` — "
            "inkrementelles Update über ``mtime_ns + size_bytes``."
        ),
    )


class IndexResponse(BaseModel):
    """Response-Body für ``POST /api/v1/index`` (Status 202).

    ``total_entries`` ist die Anzahl der im Pre-Walk gefundenen Bilddateien — Vorab-Schätzung für
    den Toast-Progress. Bei einem Pre-Walk-Fehler (kein Lese-Zugriff auf einen Unterordner) liefert
    der Endpoint ``-1``; der Worker zählt dann während des Laufs hoch und schickt
    :class:`ProgressEvent`s mit dem tatsächlichen ``total``.
    """

    job_id: str = Field(
        ...,
        description=(
            "UUID4-hex des Index-Jobs. Frontend abonniert "
            "``/api/v1/progress/{job_id}`` über WebSocket für Fortschritts-"
            "Events und Cancel-Messages."
        ),
    )
    total_entries: int = Field(
        ...,
        description=(
            "Anzahl der im Pre-Walk gefundenen Bilddateien (Schätzung); "
            "``-1`` falls der Pre-Walk fehlschlug."
        ),
    )


class SearchRequest(BaseModel):
    """Request-Body für ``POST /api/v1/search`` (Wiederverwendung).

    ``query_relative_path`` muss ein Pfad **im aktiven Library-Ordner**
    sein (POSIX-Forward-Slash, wie in :class:`LibraryEntry.relative_path`).
    Der Endpoint lädt das Bild, berechnet on-the-fly einen Fingerprint
    und ruft :func:`backend.core.similarity.top_n` gegen den
    persistierten Index.
    """

    query_relative_path: str = Field(
        ...,
        min_length=1,
        description=(
            "POSIX-Pfad relativ zur aktiven Library-Wurzel. Identisch zum "
            "``relative_path`` im :class:`LibraryEntry` aus ``/library/open``."
        ),
    )
    top_n: int = Field(
        default=10,
        ge=1,
        le=100,
        description=(
            "Anzahl der zurückgegebenen Top-Treffer. Default 10 entspricht der UI-Vorgabe."
        ),
    )


class SearchHitSchema(BaseModel):
    """Ein einzelner Treffer in :class:`SearchResponse.hits`.

    Spiegelt :class:`backend.core.similarity.SearchHit` 1:1; die separate
    Pydantic-Variante hält die API-Schicht Pydantic-rein (Core hat keine
    BaseModel-Imports).
    """

    relative_path: str = Field(
        ...,
        description=(
            "POSIX-Forward-Slash-Pfad relativ zur Library-Wurzel. Frontend "
            "mappt das per Helper :func:`indexedPathToAbsolute` zurück auf "
            "``LibraryEntry.absolute_path``."
        ),
    )
    score: float = Field(
        ...,
        ge=0.0,
        le=100.0,
        description=(
            "Score in ``[0, 100]`` — ``100 * (1 - combined_distance)``. Selbst-Match liefert 100."
        ),
    )
    distance: float = Field(
        ...,
        ge=0.0,
        le=1.0,
        description=(
            "Rohe Distanz in ``[0, 1]`` — gewichteter Mittelwert aus normierter "
            "pHash- und GLCM-Distanz. UI nutzt ``score``, dieses "
            "Feld dient Debug-Zwecken."
        ),
    )


class SearchResponse(BaseModel):
    """Response-Body für ``POST /api/v1/search`` (Status 200).

    Sortierung: ``-score, relative_path`` (Tie-Break alphabetisch),
    deterministisch und symmetrisch zu :func:`backend.core.similarity.top_n`.
    """

    hits: list[SearchHitSchema] = Field(
        ...,
        description="Bis zu ``top_n`` Treffer, sortiert von höchstem Score absteigend.",
    )
    query_relative_path: str = Field(
        ...,
        description=(
            "Echo des Query-Pfades aus :class:`SearchRequest`. Erlaubt dem "
            "Frontend, einen veralteten Response zu erkennen, falls der User "
            "die Selection zwischen Request und Response gewechselt hat."
        ),
    )
