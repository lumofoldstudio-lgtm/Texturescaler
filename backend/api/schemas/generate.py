"""Pydantic-Schemas für ``POST /api/v1/generate``.

Pipeline-Split + Direct-Drop-Rückkehr: ``/generate`` ist eine reine **Source → Quilt → Output**-
Pipeline ohne LaMa-Vorbehandlung. Die Eingabe ist eine beliebige Source-Datei (Foto vom Laufwerk);
die Master-/Composer-Pipeline mit LaMa bleibt ein eigenständiges Werkzeug unter
``/api/v1/compose``, das nicht mehr in den Generieren-Pfad hineinwirkt.

Folge im Schema:

* ``source_cm`` ist ``tuple[float, float]`` — Material-Maße der Source-
  Kachel in cm ``(width, height)``. Rechteck-Source ist erlaubt (z. B.
  60×40 cm-Fliese); für quadratische Samples gibt der User zweimal
  den gleichen Wert ein. ``master_cm`` ist ersatzlos entfallen, weil
  Generieren keinen Composer-Master mehr konsumiert.
* ``dpi`` gibt es nicht. Die Pixeldichte der Ausgabe wird aus der Quelle abgeleitet
  (``src_px / source_cm``).
* ``compose_mode``/``seam_width_pct``/``master_px`` sind weg — die
  LaMa-Naht-Entfernung lebt ausschließlich in ``/compose``. Wer
  Generieren mit einer nahtlosen Source betreiben will, lae:dt entweder
  einen fertigen Composer-Master als gewöhnliche Datei oder vertraut
  dem Quilting-Algorithmus, der gegen leichte Naht-Wiederholungen
  robust ist.

Trennung Request-/Response-Klassen ist hier wichtig, weil ``params`` im Multipart-Body als
JSON-**String** ankommt (FastAPI: ``params: str = Form(...)``) und nachgelagert per
:meth:`GenerateRequest.model_validate_json` geparst wird — der Endpoint baut nicht die ganze
Multipart-Struktur als einen Pydantic-Body, weil FastAPI multipart + `BaseModel` nur eingeschränkt
mischt.
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class GenerateRequest(BaseModel):
    """Pipeline-Parameter für ``POST /generate``.

    Bei Verletzung der ``ge``/``le``-Constraints wirft FastAPI eine
    ``RequestValidationError`` mit 422-Status — die Mapping-Funktion in
    :mod:`backend.main` fängt das nicht, weil FastAPIs Default-
    Validator bereits ein strukturiertes Error-Body liefert.
    """

    target_cm: tuple[float, float] = Field(
        ...,
        description="Ziel-Maße ``(width_cm, height_cm)``. Beide Werte > 0.",
    )
    source_cm: tuple[float, float] = Field(
        ...,
        description=(
            "Material-Maße der Source-Kachel in cm ``(width_cm, height_cm)``. "
            "Akzeptiert beliebige Aspekte — quadratisch (gleiche Werte) oder "
            "Rechteck. Bounds pro Achse werden im Endpoint-Handler "
            "validiert (``MIN_SOURCE_CM`` <= w, h <= ``MAX_SOURCE_CM``), weil "
            "Pydantic ``Field(ge=...)`` auf Tupel-Komponenten nicht greift."
        ),
    )
    seed: int = Field(default=0, description="Basis-Seed für Determinismus.")
    patch_cm: float = Field(
        default=6.0,
        gt=0,
        description="Quilting-Patch-Kantenlänge in cm (Hebel 1.5).",
    )
    num_candidates: int = Field(
        default=50,
        ge=1,
        description="Hard-Cap der Patch-Kandidaten-Menge.",
    )
    tolerance: float = Field(
        default=0.1,
        ge=0.0,
        description="Distanz-Toleranz der Patch-Auswahl.",
    )


class GenerateResponse(BaseModel):
    """Response-Body für ``POST /generate``.

    ``preview_url``/``download_url``/``websocket_url`` sind **server-
    relative Pfade** (``/api/v1/...``). Der Frontend-Client hängt den
    Origin (``http://127.0.0.1:<port>``) selbst davor, weil der Sidecar
    keinen verlässlichen externen Origin kennt.
    """

    job_id: str = Field(..., description="UUID4-hex (32 Zeichen).")
    preview_url: str = Field(..., description="GET-Pfad zur JPEG-Preview.")
    download_url: str = Field(..., description="GET-Pfad zum Original-Format-Download.")
    websocket_url: str = Field(..., description="WS-Pfad zum Progress-/Cancel-Stream.")
