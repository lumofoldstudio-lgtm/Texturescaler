"""Pydantic-Schemas für die Library (``/library/open``, ``/prep``).

* ``POST /api/v1/library/open`` — registriert einen Ordner als aktive Library-Wurzel
  (Path-Traversal-Schutz) und liefert die Liste der enthaltenen Bilddateien als
  :class:`LibraryEntry`-Sequenz.
* ``GET /api/v1/thumbnail?path=...&size=200|512|1024`` — wird in
  :mod:`backend.api.routes.thumbnails` direkt mit Query-Parametern
  bedient, braucht hier kein Request-Schema.
* ``POST /api/v1/prep`` — nimmt Multipart-Body (``source``-UploadFile +
  ``params``-JSON) und streamt ein PNG zurück. ``params`` wird gegen
  :class:`PrepOperations` validiert.

Schicht-Hinweis: dieses Modul lebt unter :mod:`backend.api.schemas` und
ist Pydantic-pur.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

MIN_ROTATE_DEG: float = -45.0
"""Untere Grenze für ``PrepOperations.rotate_deg`` (Slider ±45°).

War ``-10.0`` („Maserung um 1–2° begradigen").
"""

MAX_ROTATE_DEG: float = 45.0
"""Obere Grenze für ``PrepOperations.rotate_deg`` (Slider ±45°). War ±10°."""

THUMBNAIL_SIZES: frozenset[int] = frozenset({200, 512, 1024})
"""Erlaubte ``size``-Werte für ``GET /thumbnail``.

* 200 — Grid-Kachel (200²-Vorschau).
* 512 — CSS-Quick-Tiling-Layer (4x4 auf 200²-Grid = 800², Browser
  skaliert 512² hoch via ``background-size: 25% 25%``).
* 1024 — Frontend-Live-Preview im Prep-Zone-Canvas (downsample-Pfad für Rotations-Slider auf
  großen Originalen).
"""

THUMBNAIL_JPG_QUALITY: int = 90
"""JPG-Qualität beim Schreiben in den Disk-Cache."""


class CropRect(BaseModel):
    """Normalisiertes Crop-Rechteck — Fraktionen je 0..1.

    Die vier Felder beziehen sich auf die **post-Transform-Bounding-Box**: den sichtbaren
    Vorschau-Stand **nach** Quarter → Flip → Fein-Rotation → Fill (die ggf. expandierte Leinwand),
    nicht aufs Original. WYSIWYG: der Rahmen, den man über die Vorschau zieht, ist exakt der
    Ausschnitt.

    Auflösungs-unabhaengig: dieselben Fraktionen treffen das 1024er-Vorschau-Thumbnail wie die
    voll-aufloesende Backend-Leinwand — :func:`backend.core.prep.apply_prep` rechnet sie als
    **letzten** Schritt auf die tatsächlichen Ziel-Leinwandmasse um und schneidet dort. ``x+w``
    bzw. ``y+h`` dürfen rechnerisch über 1 hinausragen (ein Rahmen in die schwarzen Eck-Bereiche
    ist erlaubt) — das Backend klemmt den Slice hart auf die Leinwand und garantiert mindestens 1
    px Kantenlänge.
    """

    x: float = Field(
        ..., ge=0.0, le=1.0, description="Linke Kante als Fraktion 0..1 der Leinwandbreite."
    )
    y: float = Field(
        ..., ge=0.0, le=1.0, description="Obere Kante als Fraktion 0..1 der Leinwandhöhe."
    )
    w: float = Field(
        ..., ge=0.0, le=1.0, description="Breite als Fraktion 0..1 der Leinwandbreite."
    )
    h: float = Field(..., ge=0.0, le=1.0, description="Höhe als Fraktion 0..1 der Leinwandhöhe.")


class PrepOperations(BaseModel):
    """Rotations-Pipeline für ``POST /prep``.

    Identity-Pfad: ``rotate_deg == 0.0`` mit ``fill_voids == 'reflect'`` **und** ``rotate_quarter
    == 0 and not flip_h and not flip_v`` **und** ``crop is None`` ist Bit-Identität.
    Der Endpoint-Handler erkennt den Identity-Fall und streamt das Original ohne
    ``apply_prep``-Aufruf. Ein gesetztes ``crop`` macht den Pfad non-identity (auch bei
    ``rotate_deg == 0`` — ein reiner Bildausschnitt ohne Rotation ist erlaubt).

    Verlustfreie Ausricht-Ops: ``rotate_quarter`` (90°-Schritte), ``flip_h`` / ``flip_v``
    (Spiegelungen) werden in :func:`backend.core.prep.apply_prep` per ``np.rot90`` / ``np.flip``
    **vor** der void-erzeugenden ``rotate_deg``-Fein-Rotation angewandt (Reihenfolge: Quarter →
    Flip → Fein-Rotation → Fill). Sie erzeugen keine Eck-Dreiecke und brauchen daher keinen
    ``fill_voids``-Pfad.

    ``fill_voids`` wählt das Border-Verhalten beim Rotieren: ``"reflect"`` (Default) nutzt
    ``BORDER_REFLECT_101`` — bit-identisch zum Verhalten, damit Bestandsclients ohne das Feld
    unverändert bleiben. ``"lama"`` rotiert mit ``BORDER_CONSTANT=0`` und ruft anschließend die
    einseitige LaMa-Eckenfüller-Pipeline. ``"mirror"`` spiegel-paddet vor der Rotation und füllt
    die Eck-Dreiecke beidseitig (Interpolation statt Extrapolation — keine innere Diagonalkante);
    bei sehr tiefem Void (großer Winkel x Längsformat) greift dort automatisch ein
    Multi-Scale-Schritt — für den Client unsichtbar, kein eigener ``fill_voids``-Wert.
    ``"quilting"`` füllt die Eck-Dreiecke per Image-Quilting mit echten Patches aus dem scharfen
    Original (ohne LaMa, deterministisch — die Maserung läuft real durch statt milchig-generativ);
    A/B-Option neben ``mirror``. Der Cross-Check (``lama``/``mirror`` brauchen eine geladene
    Pipeline, ``quilting`` nicht) lebt in der Route, nicht im Schema.
    """

    rotate_deg: float = Field(
        default=0.0,
        ge=MIN_ROTATE_DEG,
        le=MAX_ROTATE_DEG,
        description=(
            "Rotationswinkel in Grad. Positiv = im Uhrzeigersinn (User-Konvention). "
            "Slider-Range ±45° (Transform-Werkbank). Die "
            "verlustfreien 90°-Schritte/Spiegelungen laufen über rotate_quarter/"
            "flip_h/flip_v, nicht über dieses Feld."
        ),
    )
    rotate_quarter: int = Field(
        default=0,
        ge=0,
        le=3,
        description=(
            "Verlustfreie 90°-Schritte im Uhrzeigersinn. 0 = keine, "
            "1 = 90° rechts, 2 = 180°, 3 = 270° rechts. Wird in "
            ":func:`backend.core.prep.apply_prep` per ``np.rot90`` **vor** der "
            "void-erzeugenden ``rotate_deg``-Fein-Rotation angewandt ("
            "Reihenfolge: Quarter → Flip → Fein-Rotation → Fill) — kein "
            "Resampling, keine Eck-Dreiecke."
        ),
    )
    flip_h: bool = Field(
        default=False,
        description=(
            "Verlustfreie Spiegelung an der vertikalen Achse (links↔rechts, "
            "``np.flip`` axis=1). Angewandt **nach** ``rotate_quarter`` "
            "und **vor** der Fein-Rotation."
        ),
    )
    flip_v: bool = Field(
        default=False,
        description=(
            "Verlustfreie Spiegelung an der horizontalen Achse (oben↔unten, "
            "``np.flip`` axis=0). Angewandt **nach** ``rotate_quarter`` "
            "und **vor** der Fein-Rotation."
        ),
    )
    fill_voids: Literal["reflect", "lama", "mirror", "quilting"] = Field(
        default="reflect",
        description=(
            "Strategie für die nach Rotation entstehenden Eck-Dreiecke. "
            "``'reflect'`` (Default) nutzt ``BORDER_REFLECT_101`` und ist "
            "bit-identisch zum Verhalten. ``'lama'`` rotiert mit "
            "schwarzen Ecken und füllt sie per LaMa-Inpainting einseitig "
            "(Eck-Tile-Strategie). ``'mirror'`` spiegel-paddet vor "
            "der Rotation und füllt die Eck-Dreiecke beidseitig per LaMa "
            "(Interpolation statt Extrapolation, keine innere "
            "Diagonalkante). ``'quilting'`` füllt sie per Image-Quilting mit "
            "echten Patches aus dem scharfen Original (ohne LaMa, "
            "deterministisch, Maserung läuft durch). Bei ``rotate_deg == "
            "0.0`` ist das Feld irrelevant — keine Voids zu füllen."
        ),
    )
    crop: CropRect | None = Field(
        default=None,
        description=(
            "optionaler Crop-Ausschnitt. Normalisierte Fraktionen "
            "(0..1) relativ zur post-Transform-Bounding-Box (WYSIWYG auf "
            "dem sichtbaren Vorschau-Stand). Wird in "
            ":func:`backend.core.prep.apply_prep` als **letzter** Schritt "
            "angewandt — nach Quarter → Flip → Fein-Rotation → Fill (feste "
            "Reihenfolge). ``null`` (Default) = kein Crop, bit-identisch zum "
            "Stand."
        ),
    )


class PrepSaveResponse(BaseModel):
    """Antwort von ``POST /api/v1/prep-save``.

    Der Endpoint **schreibt** das gerenderte (oder hochgeladene) Resultat voll-aufloesend an einen
    client-gewaehlten Pfad (nativer Save-Dialog) und streamt es — anders als ``/prep`` — **nicht**
    zurück. Die Antwort bestätigt nur den geschriebenen Pfad und die Dateigröße, damit das
    Frontend eine knappe Erfolgsmeldung zeigen kann.
    """

    saved_path: str = Field(
        ..., description="Absoluter Pfad, an den geschrieben wurde (Echo des save_path)."
    )
    bytes: int = Field(..., ge=0, description="Größe der geschriebenen Datei in Bytes.")


class LibraryEntry(BaseModel):
    """Ein Eintrag im aktiven Library-Ordner.

    Ohne ``parsed_cm`` und ohne ``status`` — beides leistet das Frontend selbst. Der Endpoint
    liefert reine Dateimetadaten, das Frontend annotiert.
    """

    absolute_path: str = Field(..., description="Absoluter Pfad zur Bilddatei.")
    relative_path: str = Field(
        ...,
        description="Pfad relativ zum aktiven Library-Ordner (POSIX-Separator).",
    )
    filename: str = Field(..., description="Reiner Datei-Basisname.")
    bytes: int = Field(..., ge=0, description="Dateigröße in Bytes (``os.stat``).")
    mtime: float = Field(
        ...,
        description="Modifikationszeit als Unix-Timestamp (``os.stat().st_mtime``).",
    )
    ctime: float = Field(
        ...,
        description=(
            "Erstellzeit als Unix-Timestamp. Quelle: "
            "``getattr(stat, 'st_birthtime', None) or stat.st_ctime``. "
            "Plattform-Caveat: Auf Windows (TextureScaler-Primärplattform) "
            "liefert ``st_ctime`` die echte Erstellzeit. Auf Linux gibt es "
            "kein ``st_birthtime`` und ``st_ctime`` ist die Metadaten-"
            "Änderungszeit — dort ist ``ctime`` also nur eine Näherung "
            "(meist >= mtime)."
        ),
    )


class LibraryOpenRequest(BaseModel):
    """Request-Body für ``POST /api/v1/library/open``."""

    folder_path: str = Field(
        ...,
        description=(
            "Absoluter Pfad zum Library-Ordner. Wird vom Frontend per Tauri-"
            "Folder-Dialog ermittelt — der Endpoint validiert ``Path(...).is_dir()``."
        ),
    )


class LibraryOpenResponse(BaseModel):
    """Response-Body für ``POST /api/v1/library/open``.

    Sortier-Reihenfolge: deterministisch (POSIX-relativ, ``sorted``) —
    symmetrisch zu :func:`backend.core.index_store.iter_image_files`,
    damit Frontend und Index-Browser dieselbe Reihenfolge sehen.
    """

    folder_path: str = Field(
        ...,
        description=(
            "Resolved (kanonisierter) Pfad des registrierten Library-Ordners. "
            "Frontend kann das gegen den übergebenen Pfad vergleichen, um "
            "Casing-/Symlink-Auflösungen zu erkennen."
        ),
    )
    entries: list[LibraryEntry] = Field(
        ...,
        description="Bilddateien unter dem Ordner (rekursiv, sortiert).",
    )
