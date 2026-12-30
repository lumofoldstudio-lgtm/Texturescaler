"""Pydantic-Schemas für ``POST /api/v1/compose``.

Single-Tile-Composer: nimmt ein Sample-Foto + ein quadratisches Crop-Rechteck in Foto-Pixeln + die
zugewiesene Material-Kantenlänge ``master_cm`` entgegen. Liefert eine nahtlose Master-Kachel.

Drei Schemas:

* :class:`CropRect` — quadratisches Crop in Foto-Pixeln.
* :class:`ComposeRequest` — Multipart-``params``-Feld. Sample-PNG/JPEG
  kommt parallel als ``file``-Feld (siehe :mod:`backend.api.routes.compose`).
* :class:`ComposeResponse` — Master-PNG-URL + Sidecar-JSON-URL + Inline-Metadaten.

Schicht-Hinweis: dieses Modul lebt unter :mod:`backend.api.schemas` und
nutzt die Konstanten aus :mod:`backend.core.seamless_offset` als
Slider-Bound-Quelle (analog :class:`backend.api.schemas.generate.GenerateRequest`).
"""

from __future__ import annotations

from pydantic import BaseModel, Field, model_validator

from backend.core.seamless_offset import (
    DEFAULT_SEAM_WIDTH_PCT,
    MAX_SEAM_WIDTH_PCT,
    MAX_SEAM_WIDTH_PX,
    MIN_SEAM_WIDTH_PCT,
    MIN_SEAM_WIDTH_PX,
)

# --- Master-Bounds ----------------------------------------------------------
#
# Werte hier als Konstanten, damit die Frontend-Validation-Lock-Pattern (vgl.
# ``test_api_generate.py:: test_generate_request_field_bounds_match_seamless_offset_constants``)
# auch für Compose greift, sobald der UI-Slider dieselben Grenzen hart einträgt.

MIN_MASTER_CM: float = 1.0
"""Untere Grenze für ``master_cm``."""

MAX_MASTER_CM: float = 500.0
"""Obere Grenze für ``master_cm``.

500 cm = 5 m Materialkante, deutlich über realistischen
Fliesenformat-Größen — der Slider lässt extreme Materialien
(Wandverkleidung) zu, ohne dass das Backend einen separaten Bound
nachreichen muss.
"""

# ``source_cm`` (Generieren) liegt im gleichen Wertebereich wie ``master_cm`` (Composer); beides
# ist Material-Kantenlänge in cm. Wir halten zwei Namen, damit Generieren und Compose ihre eigene
# Semantik behalten — die Werte sind aber per Definition identisch.
MIN_SOURCE_CM: float = MIN_MASTER_CM
MAX_SOURCE_CM: float = MAX_MASTER_CM

# --- Crop-Bounds ------------------------------------------------------------

MIN_CROP_SIZE_PX: int = 16
"""Untere Grenze für die Crop-Kantenlänge in Foto-Pixeln.

Synchron zu :func:`backend.core.seamless_offset.compute_offset_mask`, das auf Bilder ``< 16 px``
mit :class:`OffsetError` reagiert.
"""

MAX_CROP_SIZE_PX: int = 8192
"""Obere Grenze für die Crop-Kantenlänge in Foto-Pixeln.

8192 deckt 8K-Sample-Fotos vollständig ab (typisches DSLR-RAW liegt bei
6000-9000 px Längsseite). Hartes Cap, damit ein versehentlich falsch
geschickter ``size``-Wert keine 100-GB-Master triggert.
"""


class CropRect(BaseModel):
    """Quadratisches Crop-Rechteck in Foto-Pixeln.

    ``(x, y)`` ist die obere linke Ecke, ``size`` die Kantenlänge. Die Composer-UI erzwingt ``w ==
    h`` konstruktiv über den festen quadratischen Crop-Rahmen — der Request-Vertrag muss diese
    Invariante nicht zusätzlich validieren (wäre Doppelung), reicht aber nur ``size`` durch
    (statt ``(w, h)``), damit das Schema die UI-Semantik widerspiegelt.

    Out-of-bounds-Prüfung (``x + size <= sample_w`` etc.) lebt nicht
    hier, weil dem Schema die Sample-Dimensionen nicht bekannt sind;
    der Endpoint-Handler in :mod:`backend.api.routes.compose` prüft
    das gegen den geladenen Sample und liefert sonst einen
    RFC-7807-:class:`ProblemDetail`-400.
    """

    x: int = Field(..., ge=0, description="X-Position der oberen linken Crop-Ecke in Foto-Pixeln.")
    y: int = Field(..., ge=0, description="Y-Position der oberen linken Crop-Ecke in Foto-Pixeln.")
    size: int = Field(
        ...,
        ge=MIN_CROP_SIZE_PX,
        le=MAX_CROP_SIZE_PX,
        description=(
            "Kantenlänge des quadratischen Crops in Foto-Pixeln. Composer-"
            "UI erzwingt ``w == h``, daher nur ein Wert."
        ),
    )


class ComposeRequest(BaseModel):
    """Pipeline-Parameter für ``POST /compose``.

    Wird im Multipart-Body als JSON-String im ``params``-Form-Feld
    eingereicht (analog :class:`backend.api.schemas.generate.GenerateRequest`).
    Die Sample-Datei kommt parallel im ``source``-File-Feld.
    """

    crop: CropRect = Field(
        ...,
        description="Quadratisches Crop-Rechteck im Sample-Foto (Pixel-Koordinaten).",
    )
    master_cm: float = Field(
        ...,
        ge=MIN_MASTER_CM,
        le=MAX_MASTER_CM,
        description=(
            "Kantenlänge des Crops in cm Material (1:1, weil Crop quadratisch ist). "
            "Ersetzt das früher benötigte ``source_cm``-Paar — der User antwortet "
            "visuell via Pan+Zoom-Composer, statt das Foto-Aspekt-Verhältnis zu raten."
        ),
    )
    seed: int = Field(
        default=0,
        description=(
            "Basis-Seed für Determinismus. LaMa-Inferenz ist deterministisch, "
            "der Seed wandert in die Sidecar-JSON für Replay/Audit, beeinflusst aber "
            "die Master-Pixel nicht."
        ),
    )
    seam_width_pct: float = Field(
        default=DEFAULT_SEAM_WIDTH_PCT,
        ge=MIN_SEAM_WIDTH_PCT,
        le=MAX_SEAM_WIDTH_PCT,
        description=(
            "Naht-Breite der Offset-LaMa-Maske als Anteil der 512-Master-Kantenlänge. "
            "Wird ignoriert, wenn ``seam_width_px_x`` und ``seam_width_px_y`` gesetzt "
            "sind (zwei unabhängige Pixel-Slider im Composer)."
        ),
    )
    seam_width_px_x: int | None = Field(
        default=None,
        ge=MIN_SEAM_WIDTH_PX,
        le=MAX_SEAM_WIDTH_PX,
        description=(
            "Naht-Breite in Pixeln entlang der X-Achse (vertikaler Naht-Streifen). "
            "Wenn gesetzt, muss auch ``seam_width_px_y`` gesetzt sein. Überschreibt "
            "``seam_width_pct`` (Composer)."
        ),
    )
    seam_width_px_y: int | None = Field(
        default=None,
        ge=MIN_SEAM_WIDTH_PX,
        le=MAX_SEAM_WIDTH_PX,
        description=(
            "Naht-Breite in Pixeln entlang der Y-Achse (horizontaler Naht-Streifen). "
            "Wenn gesetzt, muss auch ``seam_width_px_x`` gesetzt sein. Überschreibt "
            "``seam_width_pct`` (Composer)."
        ),
    )

    @model_validator(mode="after")
    def _check_seam_width_px_pair(self) -> ComposeRequest:
        """Beide Pixel-Achsen müssen entweder gesetzt oder beide ``None`` sein.

        Sonst wäre die User-Intention mehrdeutig: ein einzelner Pixel-Wert plus
        ``seam_width_pct`` für die andere Achse ergibt keinen klaren Vorrang.
        """
        x_set = self.seam_width_px_x is not None
        y_set = self.seam_width_px_y is not None
        if x_set != y_set:
            raise ValueError(
                "seam_width_px_x und seam_width_px_y müssen beide gesetzt oder "
                "beide weggelassen werden."
            )
        return self


class MasterMetadata(BaseModel):
    """Persistente Master-Metadaten.

    Disk-Layout: ``$TEMP/texturescaler-masters/<master_id>/master.json`` enthält diesen Body als
    ``json.dumps(..., indent=2, sort_keys=True)``.

    ``master_id`` ist Pflichtfeld, damit ein vom Disk gelesener Sidecar
    ohne externen Kontext eindeutig zugeordnet werden kann (selbst wenn
    er aus der Master-Dir herausgewandert ist).
    """

    master_id: str = Field(..., description="UUID4-hex (32 Zeichen).")
    master_cm: float = Field(..., description="Kantenlänge des Masters in cm Material.")
    master_size_px: int = Field(
        ...,
        description=(
            "Tatsächliche Kantenlänge des persistierten Master-PNGs in Pixeln. "
            "Identisch zu ``crop.size``."
        ),
    )
    crop_rect: CropRect = Field(..., description="Quadratisches Crop-Rect im Sample-Foto.")
    source_filename: str = Field(
        ..., description="Original-Dateiname des Samples (aus Multipart, kein Pfad)."
    )
    seed: int = Field(..., description="Basis-Seed der Compose-Inferenz.")
    seam_width_pct: float = Field(
        ...,
        description=(
            "Effektive Naht-Breite als Anteil der 512-Master-Kantenlänge. Bleibt "
            "für Backwards-Compat mit alten Sidecars erhalten; bei X/Y-Pixel-Vorgabe "
            "ist es ``round((px_x + px_y) / 2) / MASTER_PX``."
        ),
    )
    seam_width_px_x: int = Field(
        ..., description="Effektive Naht-Breite in Pixeln entlang der X-Achse (512-Master)."
    )
    seam_width_px_y: int = Field(
        ..., description="Effektive Naht-Breite in Pixeln entlang der Y-Achse (512-Master)."
    )
    created_at: str = Field(
        ..., description="ISO-8601-UTC-Timestamp der Master-Erzeugung (Sekunden-Präzision)."
    )


class ComposeResponse(BaseModel):
    """Response-Body für ``POST /compose``.

    Inline-Metadaten doppeln :class:`MasterMetadata` (kein extra HTTP-
    Roundtrip für den UI-Default-Lesepfad); ``master_url`` und
    ``master_meta_url`` sind server-relative GET-Pfade (analog
    :class:`backend.api.schemas.generate.GenerateResponse` — Origin
    hängt der Frontend-Client selbst davor).
    """

    master_id: str = Field(..., description="UUID4-hex (32 Zeichen).")
    master_url: str = Field(..., description="GET-Pfad zum Master-PNG (FileResponse).")
    master_meta_url: str = Field(..., description="GET-Pfad zur Sidecar-JSON (FileResponse).")
    master_cm: float = Field(..., description="Kantenlänge des Masters in cm Material.")
    master_size_px: int = Field(..., description="Kantenlänge des Master-PNGs in Pixeln.")
    crop_rect: CropRect = Field(..., description="Verwendetes Crop-Rect.")
    source_filename: str = Field(..., description="Original-Dateiname des Samples.")
    seed: int = Field(..., description="Basis-Seed.")
    seam_width_pct: float = Field(
        ...,
        description=(
            "Effektive Naht-Breite als Anteil-Wert. Bleibt für Backwards-Compat; "
            "bei X/Y-Pixel-Vorgabe der gemittelte Wert."
        ),
    )
    seam_width_px_x: int = Field(
        ..., description="Effektive Naht-Breite in Pixeln entlang der X-Achse."
    )
    seam_width_px_y: int = Field(
        ..., description="Effektive Naht-Breite in Pixeln entlang der Y-Achse."
    )
    created_at: str = Field(..., description="ISO-8601-UTC-Timestamp.")
