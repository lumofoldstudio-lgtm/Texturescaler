"""Library-Prep-Operationen: Rotation + optionale KI-Eckenfüller.

Pure-Function-Modul ohne File-IO, ohne FastAPI- oder Logger-Bezug — wie der Rest von
:mod:`backend.core`. Wird vom Prep-Endpoint (``backend/api/routes/prep.py``) gerufen, wenn der
Library-User ein leicht schiefes Sample begradigt, bevor es in einen der Verarbeitungs-Modi
(Compose/Generate/Tiles/TilesQ) wandert.

Konvention:

* **Rotation um Bildmitte.** Im Default-Pfad (``fill_mode='reflect'``) bleibt Output-Shape ==
  Input-Shape (in-place, ``W×H``); die leeren Ecken füllt ``cv2.BORDER_REFLECT_101``. Im
  ``fill_mode='lama'``-Pfad rotiert ``apply_prep`` mit ``BORDER_CONSTANT=0`` (LaMa braucht schwarze
  Eck-Pixel als "fülle hier"-Marker) und **vergrößert die Leinwand** auf die gedrehte
  Bounding-Box (:func:`_rotation_transform` ``expand=True``), damit keine Marmor-Ecke abgeschnitten
  wird; danach ruft es :func:`fill_rotation_voids`.
* **``cv2.INTER_LANCZOS4``** beim Drehen (8-Tap, hochwertig). Identity-Pfad: ``rotate_deg == 0.0``
  skippt ``warpAffine`` komplett — das Ergebnis ist bit-identisch.
* **Void-Maske**: die :func:`compute_rotation_void_mask`-Maske ist **pixelgenau** — ein weisses
  Plane wird mit derselben :func:`_rotation_transform`-Geometrie gewarpt wie das Bild
  (``BORDER_CONSTANT=0``, ``INTER_NEAREST``); wo das Ergebnis ``0`` ist, liegt exakt der Void
  (``255``), sonst ``0`` (Pixel-Hard-Copy aus dem rotierten Frame). Keine Dilatation — kein
  gültiger gedrehter Pixel wird markiert. Der ``expand``-Parameter muss dem Bild-Warp entsprechen,
  damit Maske und Bild deckungsgleich bleiben.
* **Raster-Tile-Strategie**: :func:`fill_rotation_voids` verteilt 512²-Tiles per
  :func:`_plan_void_tiles` als lückenloses 2D-Gitter (10 % Überlappung) über den gedrehten
  Frame, schickt jedes Tile mit Void-Pixeln einzeln durch
  :func:`backend.core.lama_filler.fill_with_lama` und kopiert Pixel außerhalb der Maske
  bit-identisch aus dem rotierten Frame zurück. Boxen ohne Void-Pixel werden übersprungen. Das
  deckt das komplette schwarze Band ab — unabhängig von Bildgröße und Winkel. Bei Bildseiten <
  512 px wird mit ``BORDER_REFLECT_101`` auf 512² gepaddet (Padding-Maske == 0, damit LaMa-Output
  am Padding verworfen wird).

Schichten-Vertrag: Pure-NumPy/cv2, keine Pydantic-Modelle (die wandern in
``backend/api/schemas/library.py``), kein File-IO, kein Logging. LaMa-Pipeline-Handle kommt von
außen als :class:`backend.core.lama_filler.LamaSession`-Protocol — dieses Modul lädt nie eine
Pipeline selbst.
"""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Literal, NamedTuple

import cv2
import numpy as np

from backend.core.lama_filler import LamaSession

# Die generische Quilting-Canonical-Fill-Maschinerie wurde aus diesem Modul nach
# :mod:`backend.core.rotation_fill` gehoben, damit der Per-Kachel-Void-Füller
# (:mod:`backend.core.tile_compose`) sie ohne Min-Cut-DP-Duplikat wiederverwenden kann.
# ``_quilt_patch_params`` + ``_quilt_fill_canonical`` nutzt :func:`_apply_quilting_fill` weiter
# direkt; ``_QUILT_PATCH_PX`` wird nur für die Bestands-Tests (Import aus ``backend.core.prep``)
# re-exportiert (redundantes ``as`` = bewusster Re-Export).
from backend.core.rotation_fill import _QUILT_PATCH_PX as _QUILT_PATCH_PX
from backend.core.rotation_fill import (
    _quilt_fill_canonical,
    _quilt_patch_params,
)

#: Eck-Tile-Kantenlänge in Pixeln. Konsistenz mit dem Carve/LaMa-Onnx-Bundle, das fix 512²-Inputs
#: erwartet (siehe :mod:`backend.utils.model_store` Adapter-Docstring).
_LAMA_TILE_PX: int = 512

#: Tile-Überlappung beim 2D-Raster (10 %). Verhindert eine harte Naht zwischen benachbarten Boxen;
#: der Schritt zwischen zwei Ankern ist ``round(tile_px * (1 - overlap))``.
#: Aussenkanten-Nahtlosigkeit ist kein Ziel, die Überlappung
#: dient nur der lückenlosen Void-Abdeckung.
_LAMA_OVERLAP: float = 0.10

#: Reserve-Rand (px) oben auf die Dreieck-Tiefe beim adaptiven Spiegel-Pad-Margin. Garantiert, dass
#: auch die **äußere** Seite des Eck-Dreiecks noch gespiegelten Kontext in der 512²-LaMa-Box hat.
#: Beispiel: 4° / 1200 px → Tiefe 84, M = 84 + 96 = 180 px.
_MIRROR_PAD_RESERVE_PX: int = 96

#: Untere Margin-Grenze (px). ``BORDER_REFLECT_101`` kann höchstens ``dim-1`` px spiegeln; die
#: obere Grenze ist daher ``min(H,W)-1`` (in :func:`_mirror_pad_margin` geklemmt).
_MIRROR_PAD_MIN_PX: int = 32

#: Dilatation (px) der Eck-Dreieck-Maske **in die S0-Seite hinein**, damit der hart-abgedunkelte
#: ``INTER_LANCZOS4``-Saum auf der Inhaltsseite der Diagonalkante mitgefüllt statt hart
#: zurückkopiert wird. Nur im ``mirror``-Pfad.
_MIRROR_SEAM_DILATE_PX: int = 3

#: Schwelle (px) für die Dreieck-Tiefe. Bis hierhin füllt der ``mirror``-Pfad direkt im scharfen
#: Voll-Auflösungs-Frame (beidseitiger Kontext passt in die 512²-LaMa-Box). **Oberhalb** greift
#: automatisch der Multi-Scale-Pfad (:func:`_apply_mirror_fill`): runter- skalieren bis die
#: Void-Tiefe in den Sweetspot fällt, grob füllen, hoch-skalieren, nur die Void-Pixel in den
#: scharfen S0-Frame zurückkomponieren. Früher wurde oberhalb nur gewarnt.
_MIRROR_MAX_TRIANGLE_DEPTH_PX: int = 350

#: Ziel-Void-Anteil an der 512²-Box für den Multi-Scale-Pfad. Der Zoom wird so gewählt, dass die
#: **grobe** Dreieck-Tiefe ``≈ FRAC·512 ≈ 171 px`` wird — Loch 1/3, Kontext 2/3 (der per Diagnose
#: belegte LaMa-Sweetspot). Fixe Konstante, keine
#: API-Option.
_MULTISCALE_TARGET_VOID_FRAC: float = 1.0 / 3.0

# Die Quilting-Patch-Konstanten (``_QUILT_PATCH_PX`` etc.) leben in
# :mod:`backend.core.rotation_fill`; ``_QUILT_PATCH_PX`` wird oben re-exportiert (Bestands-Tests).


class CropRect(NamedTuple):
    """Normalisiertes Crop-Rechteck — Fraktionen je 0..1.

    Pure-Core-Pendant zu :class:`backend.api.schemas.library.CropRect`. Die vier Felder sind
    Fraktionen relativ zur **post-Transform-Bounding-Box** (dem sichtbaren Vorschau-Stand nach
    Quarter → Flip → Fein-Rotation → Fill); :func:`_apply_crop` rechnet sie auf die tatsächlichen
    Ziel-Leinwandmasse um. ``x + w`` / ``y + h`` dürfen rechnerisch über 1 ragen (Rahmen in die
    schwarzen Ecken erlaubt) — :func:`_apply_crop` klemmt hart.
    """

    x: float
    y: float
    w: float
    h: float


FillMode = Literal["reflect", "lama", "mirror", "quilting"]
"""Wie :func:`apply_prep` die Rotations-Lückenfüllung erledigt:

* ``"reflect"`` — Default; ``cv2.BORDER_REFLECT_101`` im ``warpAffine``, bit-identisches Verhalten
  zum Pfad.
* LaMa füllt die Eck-Dreiecke **einseitig** (Extrapolation) — eine sichtbare innere Diagonalkante
  bleibt.
* Die Maske deckt das **ganze** Eck-Dreieck (kein gespiegeltes Pixel überlebt → kein V-Muster)
  plus einen ``_MIRROR_SEAM_DILATE_PX``-Saum in die S0-Seite. Output-Shape ist **deckungsgleich**
  zum ``lama``-Pfad. Der einseitige ``lama``-Pfad bleibt für A/B-Vergleich erhalten (kein stiller
  Default-Wechsel). Greift bei tiefem Void (``D > _MIRROR_MAX_TRIANGLE_DEPTH_PX``) automatisch der
  Multi-Scale-Pfad (:func:`_apply_mirror_fill`) — für den User unsichtbar (kein eigener Modus),
  bei flachem Void bit-identisch.
* Füllt die Eck-Dreiecke per Image-Quilting (Efros & Freeman) mit **echten** ader-tragenden
  Patches aus dem scharfen Original — die Maserung läuft real durch (kein milchiger generativer
  Block wie bei LaMa). Geometrie geteilt mit ``mirror`` (:func:`_plan_mirror_fill`,
  :func:`compute_mirror_void_mask`): in die gerade Lage zurück-gedrehte Void-Bänder werden vom
  S0-Rand nach außen gewachsen, Patch-Wahl per L2-Match, Naht per Min-Cut (Reuse der
  ``quilting.py``-Primitive, kein duplizierter DP-Code). **Deterministisch** über
  ``seed_for_tile`` → echter Golden-Hash möglich.
  Output-Shape **deckungsgleich** zum ``lama``/``mirror``-Pfad. A/B-Option neben ``mirror``; kein
  stiller Default-Wechsel.
"""


def _rotation_matrix(h: int, w: int, rotate_deg: float) -> np.ndarray:
    """Geteilte Dreh-Matrix-Quelle für :func:`apply_prep` UND die Void-Maske.

    Zentrum ``((w-1)/2, (h-1)/2)``, Winkel **negiert** (User-Konvention:
    positiv = im Uhrzeigersinn, siehe :func:`apply_prep`-Docstring),
    Skala ``1.0``. Indem Bild-Warp (``apply_prep``) und Masken-Warp
    (:func:`compute_rotation_void_mask`) dieselbe Matrix-Quelle nutzen,
    ist garantiert, dass beide mit **identischer Geometrie** gewarpt
    werden — der ``mask == 255``-Bereich deckt sich pixelgenau mit den
    schwarzen ``BORDER_CONSTANT=0``-Voids des Bild-Warps.

    Der zurückgegebene Wert ist bit-identisch zum früheren inline
    ``cv2.getRotationMatrix2D(center, -rotate_deg, 1.0)`` — der
    ``fill_mode='reflect'``-Golden-Test bleibt damit unverändert.

    Args:
        h: Bildhöhe in Pixeln.
        w: Bildbreite in Pixeln.
        rotate_deg: Rotationswinkel in Grad (positiv = im Uhrzeigersinn).

    Returns:
        ``2x3``-``float64``-Affin-Matrix für :func:`cv2.warpAffine`.
    """
    center = ((w - 1) / 2.0, (h - 1) / 2.0)
    return cv2.getRotationMatrix2D(center, -rotate_deg, 1.0)


def _rotation_transform(
    h: int,
    w: int,
    rotate_deg: float,
    *,
    expand: bool,
) -> tuple[np.ndarray, int, int]:
    """Liefert ``(matrix, out_w, out_h)`` für den Bild- **und** Masken-Warp.

    Gemeinsame Geometrie-Quelle für den Eck-Erhalt. Zwei Modi:

    * ``expand=False`` — In-Place: gibt ``_rotation_matrix(h, w, rotate_deg)``
      und ``(w, h)`` zurück, also **bit-identisch** zum bisherigen Verhalten
      (``reflect``-Golden + alle Bestands-Masken-Tests bleiben unverändert).
      Die gedrehten Ecken, die über die ``W×H``-Leinwand hinausragen, werden
      hier weiterhin von ``cv2.warpAffine`` abgeschnitten.
    * ``expand=True`` — Leinwand wächst auf die **gedrehte Bounding-Box**
      ``(W·|cos|+H·|sin|) × (W·|sin|+H·|cos|)`` (per ``ceil`` aufgerundet,
      damit kein Pixel an der Kante verloren geht). Die Translation der
      Matrix wird so verschoben, dass der Dreh-Fixpunkt (das Bild-Zentrum)
      auf das Zentrum der größeren Leinwand abgebildet wird — das komplette
      gedrehte Rechteck bleibt erhalten, **keine Ecke wird abgeschnitten**.
      Die Voids sind dann ausschließlich die vier Eck-Dreiecke der
      Bounding-Box außerhalb des Rechtecks.

    Indem :func:`apply_prep` (Bild) und :func:`compute_rotation_void_mask` (Maske) **dieselbe**
    ``(matrix, out_w, out_h)``-Quelle mit identischen Argumenten nutzen, bleibt ``mask == 255``
    deckungsgleich mit den schwarzen ``BORDER_CONSTANT=0``-Voids — die Garantie gilt im
    expandierten Frame unverändert weiter.

    Args:
        h: Bildhöhe in Pixeln (> 0).
        w: Bildbreite in Pixeln (> 0).
        rotate_deg: Rotationswinkel in Grad (endlich).
        expand: ``True`` wächst die Leinwand auf die Bounding-Box.

    Returns:
        ``(matrix, out_w, out_h)`` — ``2x3``-Affin-Matrix plus Ziel-Canvas-
        Maße für :func:`cv2.warpAffine`.
    """
    matrix = _rotation_matrix(h, w, rotate_deg)
    if not expand:
        return matrix, w, h

    # |cos|/|sin| direkt aus der (negierten, skalierten) Matrix lesen —
    # konsistent zur tatsächlich verwendeten Dreh-Matrix, nicht aus einer
    # separat berechneten Winkel-Quelle.
    cos = abs(float(matrix[0, 0]))
    sin = abs(float(matrix[0, 1]))
    out_w = int(math.ceil(w * cos + h * sin))
    out_h = int(math.ceil(w * sin + h * cos))
    # Dreh-Fixpunkt (Zentrum) auf das neue Canvas-Zentrum verschieben.
    matrix[0, 2] += (out_w - w) / 2.0
    matrix[1, 2] += (out_h - h) / 2.0
    return matrix, out_w, out_h


def _apply_lossless_orient(
    image: np.ndarray,
    *,
    rotate_quarter: int,
    flip_h: bool,
    flip_v: bool,
) -> np.ndarray:
    """Verlustfreie 90°-Drehung + Spiegelungen — kein Resampling.

    Reihenfolge: **(1) 90°-Quarter im Uhrzeigersinn → (2) Flip H → (3) Flip V**. Reine ``np.rot90``
    / ``np.flip``-Achsen-Permutationen (keine Interpolation, keine Eck-Dreiecke). Wird in
    :func:`apply_prep` **vor** der void-erzeugenden Fein-Rotation ``rotate_deg`` angewandt.

    Richtungs-Konvention: **positiv = im Uhrzeigersinn**. ``np.rot90(k=+1)`` dreht in Bild-Anzeige
    aber **gegen** den Uhrzeigersinn — für ``rotate_quarter`` 90°-Schritte **im** Uhrzeigersinn
    nutzen wir daher ``k = -quarter`` (mod 4). So dreht der UI-Button „90° rechts ⟳" (``+1``)
    rechtsherum, deckungsgleich mit der CSS-Vorschau ``rotate(quarter·90deg)``.

    ``flip_h`` spiegelt links↔rechts (``axis=1`` / CSS ``scaleX(-1)``),
    ``flip_v`` oben↔unten (``axis=0`` / CSS ``scaleY(-1)``).

    Das Ergebnis ist ``np.ascontiguousarray``-normalisiert, damit der
    nachgelagerte ``cv2.warpAffine`` / PNG-Encoder keinen nicht-contiguen
    View bekommt. Wird **nur** gerufen, wenn mindestens eine Op aktiv ist
    (sonst bleibt der Identity-Pfad bit-identisch, ohne Kopie).

    Args:
        image: ``uint8``-RGB-Array ``(H, W, 3)``.
        rotate_quarter: 90°-Schritte im Uhrzeigersinn (beliebige int, intern
            mod 4).
        flip_h: links↔rechts spiegeln.
        flip_v: oben↔unten spiegeln.

    Returns:
        ``uint8``-RGB-Array (contiguous). Bei 90°/270° sind H und W getauscht.
    """
    out = np.rot90(image, k=(-rotate_quarter) % 4)
    if flip_h:
        out = np.flip(out, axis=1)
    if flip_v:
        out = np.flip(out, axis=0)
    return np.ascontiguousarray(out)


def _apply_crop(image: np.ndarray, crop: CropRect) -> np.ndarray:
    """Schneidet den ``crop``-Ausschnitt aus ``image``.

    Rechnet die normalisierten Fraktionen auf die **tatsächlichen**
    Bildmasse um (``round`` aufs nächste Pixel) und schneidet per
    Integer-Slicing. Die Fraktionen beziehen sich auf den übergebenen
    Frame — in :func:`apply_prep` ist das die fertig transformierte
    (ggf. expandierte) Leinwand, also exakt der Vorschau-Stand (WYSIWYG).

    Die Fraktionen sind bereits **vorab im Frontend-Overlay** auf den schwarz-freien Inhalt
    geklemmt (``CropOverlay``-``bounds`` aus
    :func:`src.lib.crop_content_bounds.cropContentBounds`), sodass hier keine ungültigen (ins
    Schwarze ragenden) Crops mehr ankommen.

    Das harte Leinwand-Clamp unten bleibt als reine **Sicherung**: es klemmt auf die
    Leinwandgrenzen ``[0, W] × [0, H]`` und auf **mindestens 1 px** Kantenlänge — auch bei
    degenerierten Fraktionen (``w == 0`` o. ae.) bleibt der Output ein gültiges, nicht-leeres
    Bild.

    Args:
        image: ``uint8``-RGB-Array ``(H, W, 3)`` — die transformierte Leinwand.
        crop: :class:`CropRect` mit Fraktionen 0..1.

    Returns:
        ``uint8``-RGB-Array (contiguous) des Ausschnitts.
    """
    h, w = image.shape[:2]
    x0 = int(round(crop.x * w))
    y0 = int(round(crop.y * h))
    x1 = int(round((crop.x + crop.w) * w))
    y1 = int(round((crop.y + crop.h) * h))
    # Hart auf die Leinwand klemmen + mind. 1 px (degenerierte Fraktionen).
    x0 = max(0, min(x0, w - 1))
    y0 = max(0, min(y0, h - 1))
    x1 = max(x0 + 1, min(x1, w))
    y1 = max(y0 + 1, min(y1, h))
    return np.ascontiguousarray(image[y0:y1, x0:x1])


def apply_prep(
    image: np.ndarray,
    *,
    rotate_deg: float,
    rotate_quarter: int = 0,
    flip_h: bool = False,
    flip_v: bool = False,
    fill_mode: FillMode = "reflect",
    lama_pipeline: LamaSession | None = None,
    quilting_seed: int = 0,
    crop: CropRect | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """Wendet verlustfreie Ausricht-Ops + Rotation (+ optionalen Crop) auf ``image`` an.

    Zuerst die **verlustfreien** Ausricht-Ops (:func:`_apply_lossless_orient`): ``rotate_quarter``
    (90°-Schritte im Uhrzeigersinn), ``flip_h``/``flip_v`` (Spiegelungen). Sind alle drei neutral
    (``rotate_quarter % 4 == 0 and not flip_h and not flip_v``), wird der Schritt komplett
    übersprungen — der Pfad bleibt bit-identisch zum Bestand.

    Liegt eine Ausricht-Op an, aber ``rotate_deg == 0.0``, wird nur der verlustfreie
    ``np.rot90``/``np.flip``-Frame zurückgegeben (kein ``warpAffine``). Bei ``rotate_deg != 0.0``
    wird auf dem ausgerichteten Frame ``cv2.warpAffine`` mit ``INTER_LANCZOS4`` aufgerufen; der
    Border-Mode hängt von ``fill_mode`` ab:

    * ``fill_mode='reflect'`` (Default) — ``BORDER_REFLECT_101``, bit- identisch zum Pfad.
      Bestands-Aufrufer ohne ``fill_mode``-Argument bleiben unverändert.
    * ``fill_mode='lama'`` — ``BORDER_CONSTANT=0`` (LaMa braucht schwarze
      Eck-Pixel als "fülle hier"-Marker). Anschließend wird die
      :func:`compute_rotation_void_mask`-Maske berechnet und
      :func:`fill_rotation_voids` mit der LaMa-Pipeline aufgerufen.
      Pflicht-Argument ``lama_pipeline`` (sonst ``ValueError``).
    * Output-Shape **deckungsgleich** zum ``lama``-Pfad. Ebenfalls Pflicht-Argument
      ``lama_pipeline``.
    * Füllt die Eck-Dreiecke per Image-Quilting (:func:`_apply_quilting_fill`) mit echten Patches
      aus dem scharfen Original (Adern laufen durch). Teilt die ``mirror``-Geometrie, Output-Shape
      **deckungsgleich** zum ``lama``/ ``mirror``-Pfad. Deterministisch über ``quilting_seed``.

    Output-Shape: im ``reflect``-Pfad bleibt sie **gleich dem Input**. Im ``lama``-Pfad mit
    ``rotate_deg != 0`` **wächst** die Leinwand auf die gedrehte Bounding-Box ``(W·|cos|+H·|sin|)
    × (W·|sin|+H·|cos|)``, damit keine Ecke abgeschnitten wird (siehe :func:`_rotation_transform`).

    Args:
        image: ``uint8``-RGB-Array der Shape ``(H, W, 3)``. rotate_deg: Rotationswinkel in Grad.
        Bei ``fill_mode in ('lama', 'mirror')`` und ``rotate_deg != 0.0`` Pflicht; sonst (inkl.
        ``'quilting'``) ignoriert. quilting_seed: Basis-Seed für den ``'quilting'``-Pfad
        (:func:`seed_for_tile` pro Kante/Patch-Reihe). Gleicher Seed + gleiches Bild =
        bit-identisch. Wird als **letzter** Schritt angewandt (nach Quarter → Flip → Fein-Rotation
        → Fill), bezogen auf die fertig transformierte Leinwand. Ohne Pixel-Effekt.

    Returns:
        ``uint8``-RGB-Array. Bei gesetztem ``crop`` auf den Ausschnitt
        verkleinert (sonst wie bisher).

    Raises:
        ValueError: bei falscher Shape, falschem dtype, nicht-endlichem
            ``rotate_deg``, oder ``fill_mode in ('lama', 'mirror')`` mit
            ``rotate_deg != 0.0`` und fehlender ``lama_pipeline``.
    """
    if image.ndim != 3 or image.shape[2] != 3:
        raise ValueError(f"image muss Shape (H, W, 3) haben, war {image.shape}")
    if image.dtype != np.uint8:
        raise ValueError(f"image muss dtype uint8 haben, war {image.dtype}")
    if not math.isfinite(rotate_deg):
        raise ValueError(f"rotate_deg muss endlich sein, war {rotate_deg!r}")

    # Pipeline-Pflicht gilt nur, wenn LaMa tatsächlich gebraucht wird (``lama`` ODER ``mirror``
    # mit Drehung). Bei rotate_deg=0.0 gibt es keine Voids und der fill_mode ist irrelevant — die
    # Route darf dann gefahrlos eine None-Pipeline durchreichen.
    needs_lama = fill_mode in ("lama", "mirror") and rotate_deg != 0.0
    if needs_lama and lama_pipeline is None:
        raise ValueError(
            f"fill_mode={fill_mode!r} mit rotate_deg != 0 benötigt eine lama_pipeline."
        )

    # Verlustfreie Ausricht-Ops VOR der Fein-Rotation (Quarter → Flip → Fein-Rotation → Fill). Sind
    # alle neutral, bleibt ``oriented`` bit-identisch ``image`` (kein Kopie-Overhead, Identity-Pfad
    # unberührt). Alle folgenden Branches arbeiten auf ``oriented`` — nach einem 90°/270°- Quarter
    # sind dessen H/W getauscht, was Fein-Rotation/Fill korrekt mitnehmen (Shape kommt aus
    # ``oriented.shape``).
    if rotate_quarter % 4 != 0 or flip_h or flip_v:
        oriented = _apply_lossless_orient(
            image, rotate_quarter=rotate_quarter, flip_h=flip_h, flip_v=flip_v
        )
    else:
        oriented = image

    if rotate_deg == 0.0:
        rotated = oriented
    elif fill_mode == "mirror":
        # Spiegel-Kontext-Pfad: paddet vor der Rotation rundum gespiegelt, füllt die ganzen
        # Eck-Dreiecke mit beidseitigem Kontext und croppt zurück auf das ``lama``-deckungsgleiche
        # Bounding-Box-Maß. Komplett gekapselt, damit der reflect/lama-Zweig darunter unverändert
        # bleibt.
        assert lama_pipeline is not None  # needs_lama impliziert das
        rotated = _apply_mirror_fill(oriented, rotate_deg, pipeline=lama_pipeline)
    elif fill_mode == "quilting":
        # Image-Quilting-Eckenfüller: keine Pipeline nötig, füllt die Eck-Dreiecke mit echten
        # Patches aus dem scharfen Original. Teilt die ``mirror``-Geometrie, liefert dieselbe
        # Output-Shape, ist aber vollständig gekapselt (reflect/lama/mirror bleiben unberührt).
        rotated = _apply_quilting_fill(
            oriented,
            rotate_deg,
            seed=quilting_seed,
            progress_callback=progress_callback,
        )
    else:
        h, w = oriented.shape[:2]
        # Im ``lama``-Pfad wächst die Leinwand auf die gedrehte Bounding-Box (``expand=True``),
        # damit **keine Marmor-Ecke** abgeschnitten wird. Der ``reflect``-Pfad bleibt in-place
        # (``expand=False``) und damit bit-identisch zum Golden — die gespiegelten Ecken bleiben in
        # der ``W×H``-Leinwand, eine Expansion wäre dort sinnlos.
        #
        # Matrix + Ziel-Canvas-Maße kommen aus der geteilten
        # :func:`_rotation_transform`-Quelle, damit Bild- und Masken-Warp
        # deckungsgleich sind. Der in-place-Zweig ist inhaltlich bit-
        # identisch zum früheren inline-``getRotationMatrix2D`` (empirisch
        # verifiziert: ``-90°`` reproduziert ``np.rot90(k=-1)``, siehe
        # ``test_prep``).
        expand = fill_mode == "lama"
        matrix, out_w, out_h = _rotation_transform(h, w, rotate_deg, expand=expand)
        # Border-Mode hängt am fill_mode. REFLECT_101 ist der heutige Default; CONSTANT=0 markiert
        # die Voids für LaMa.
        border_mode = cv2.BORDER_CONSTANT if fill_mode == "lama" else cv2.BORDER_REFLECT_101
        rotated = cv2.warpAffine(
            oriented,
            matrix,
            (out_w, out_h),
            flags=cv2.INTER_LANCZOS4,
            borderMode=border_mode,
            borderValue=(0, 0, 0),
        )

        if needs_lama:
            # mypy: needs_lama impliziert lama_pipeline is not None
            assert lama_pipeline is not None
            # Maske im **gleichen** expandierten Frame berechnen (expand=True),
            # sonst passt ihre Shape nicht zu ``rotated``.
            mask = compute_rotation_void_mask(oriented.shape[:2], rotate_deg, expand=True)
            rotated = fill_rotation_voids(rotated, mask, pipeline=lama_pipeline)

    # Crop als LETZTER Schritt (feste Reihenfolge Quarter → Flip → Fein-Rotation → Fill → Crop).
    # Fraktionen beziehen sich auf ``rotated``, also die fertig transformierte Leinwand (WYSIWYG).
    # ``None`` = no-op, der Bit-Identitäts-Pfad (rotate_deg==0 + keine Ausricht-Op) bleibt
    # unberührt.
    if crop is not None:
        rotated = _apply_crop(rotated, crop)

    return rotated


# --- Void-Maske + Eck-Tile-LaMa ------------------------------------


def compute_rotation_void_mask(
    image_shape: tuple[int, int],
    rotate_deg: float,
    *,
    expand: bool = False,
) -> np.ndarray:
    """Liefert die **pixelgenaue** ``uint8``-Void-Maske.

    Methode: ein weisses Plane (``255``) wird mit **derselben** :func:`_rotation_matrix` gewarpt
    wie das Bild in :func:`apply_prep` (``BORDER_CONSTANT=0``, ``INTER_NEAREST``). Wo das Ergebnis
    ``0`` ist, liegt **exakt** der Void — dort markiert die Maske ``255``, sonst ``0``. Weil Bild-
    und Masken-Warp aus derselben Matrix-Quelle kommen, deckt sich ``mask == 255`` deckungsgleich
    mit den schwarzen ``BORDER_CONSTANT=0``-Pixeln des Bild-Warps.

    Bewusst **keine** Dilatation: die Maske ist eine strikte Teilmenge von ``{gewarptes Plane ==
    0}`` — kein gültiger (nicht-schwarzer) Pixel wird markiert, LaMa erfindet also nie gültigen
    gedrehten Inhalt neu. Der schmale ``INTER_LANCZOS4``-Saum auf
    der **Inhaltsseite** der Kante bleibt damit in der Hard-Copy-Region (``mask == 0``); er ist
    höchstens eine 1-px leicht abgedunkelte Linie, nie reines Schwarz.

    ``INTER_NEAREST`` (statt Lanczos) für den Masken-Warp: die Maske
    soll binär bleiben (``{0, 255}``), kein Anti-Aliasing-Grauwert am
    Rand. Bei ``rotate_deg == 0.0`` ist die Maske komplett ``0`` (Shape
    ``(H, W)``, ``expand`` irrelevant — kein Void).

    **Ersetzt** das frühere achsen-parallele Crop-Komplement (das markierte die Spangen zwischen
    Inscribed-Rechteck und rotierter Kante mit, obwohl dort gültige Pixel liegen).

    ``expand``: gibt den Modus von :func:`_rotation_transform` durch. ``expand=False`` (Default) →
    Maske ``(H, W)`` im in-place-Frame. ``expand=True`` → Maske im **expandierten** Frame ``(out_h,
    out_w)``, deckungsgleich mit dem ``expand=True``-Bild-Warp in :func:`apply_prep` (Eck-Erhalt).
    Die Void-Pixel sind dann die vier Eck-Dreiecke der Bounding-Box.

    Args:
        image_shape: ``(H, W)`` in Pixeln, beide > 0 (Original-Input-Maße).
        rotate_deg: Rotationswinkel in Grad (endlich, beliebige Richtung).
        expand: wie :func:`_rotation_transform` — ``True`` liefert die Maske
            im expandierten Bounding-Box-Frame.

    Returns:
        ``np.uint8``-Array mit Werten in ``{0, 255}``. Shape ``(H, W)`` bei
        ``expand=False``, sonst ``(out_h, out_w)``.

    Raises:
        ValueError: bei nicht-positiver ``image_shape`` oder nicht-
            endlichem ``rotate_deg``.
    """
    h, w = image_shape
    if w <= 0 or h <= 0:
        raise ValueError(f"image_shape muss positive Maße haben, war {image_shape!r}")
    if not math.isfinite(rotate_deg):
        raise ValueError(f"rotate_deg muss endlich sein, war {rotate_deg!r}")

    if rotate_deg == 0.0:
        return np.zeros((h, w), dtype=np.uint8)

    plane = np.full((h, w), 255, dtype=np.uint8)
    matrix, out_w, out_h = _rotation_transform(h, w, rotate_deg, expand=expand)
    warped = cv2.warpAffine(
        plane,
        matrix,
        (out_w, out_h),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )
    mask = np.zeros((out_h, out_w), dtype=np.uint8)
    mask[warped == 0] = 255
    return mask


def _plan_void_tiles(
    h: int,
    w: int,
    tile_px: int,
    overlap: float,
) -> list[tuple[int, int]]:
    """Pure Tile-Planung: ``(x0, y0)``-Anker eines lückenlosen 2D-Rasters.

    Verteilt ``tile_px``-Boxen mit ``overlap``-Ueberlappung als row-major-Gitter über ``(H, W)``,
    sodass die Union aller Boxen ``[0, W) × [0, H)`` vollständig abdeckt. Schritt zwischen zwei
    Ankern ist ``round(tile_px * (1 - overlap))``. Die **letzte** Box je Achse wird bündig an die
    Aussenkante gezogen (Anker = ``span - tile_px``), damit am Rand keine Lücke bleibt. Bei ``span
    <= tile_px`` gibt es genau **einen** Anker (``0``) auf der Achse — die Box wird später
    gepaddet.

    Ersetzt die feste 4-Ecken-Strategie (die das schwarze Band entlang der Kantenmitte bei Bildern
    > 1024 px verfehlte).

    Args:
        h: Bildhöhe in Pixeln (> 0).
        w: Bildbreite in Pixeln (> 0).
        tile_px: Box-Kantenlänge (> 0; typisch ``_LAMA_TILE_PX``).
        overlap: Überlappungs-Anteil in ``[0, 1)`` (typisch
            ``_LAMA_OVERLAP``).

    Returns:
        Row-major-Liste der ``(x0, y0)``-Anker (y außen, x innen).
    """
    step = max(1, round(tile_px * (1.0 - overlap)))

    def _axis(span: int) -> list[int]:
        if span <= tile_px:
            return [0]
        anchors: list[int] = []
        pos = 0
        while pos + tile_px < span:
            anchors.append(pos)
            pos += step
        last = span - tile_px
        if not anchors or anchors[-1] != last:
            anchors.append(last)
        return anchors

    xs = _axis(w)
    ys = _axis(h)
    return [(x0, y0) for y0 in ys for x0 in xs]


def fill_rotation_voids(
    rotated: np.ndarray,
    mask: np.ndarray,
    *,
    pipeline: LamaSession,
) -> np.ndarray:
    """Füllt die Voids in ``rotated`` per LaMa-Inpainting auf einem 2D-Raster.

    Raster-Strategie: :func:`_plan_void_tiles` verteilt 512²-Boxen mit
    ``_LAMA_OVERLAP``-Ueberlappung als row-major-Gitter über den gedrehten Frame, sodass das
    komplette schwarze Band **lückenlos** abgedeckt wird — unabhängig von Bildgröße und
    Drehwinkel. Boxen ohne Void-Pixel (``tile_mask == 255`` leer) werden übersprungen, sodass LaMa
    faktisch nur am Rand läuft.

    Pixel außerhalb der Maske bleiben bit-identisch zu ``rotated`` —
    Pixel-Hard-Copy nach der Inferenz (analog
    :func:`backend.core.lama_filler.fill_with_lama` Post-Korrektur).

    Edge Cases:

    * Bild kleiner als 512 px in einer Achse: das Tile wird mit
      ``BORDER_REFLECT_101`` auf 512² gepaddet, und das Padding wird in
      der Tile-Maske als ``0`` deklariert. LaMa-Output am Padding-Rand
      ist damit verworfen, der reflektierte Original-Inhalt bleibt
      erhalten.
    * Tile-Reihenfolge ist row-major (deterministisch). Bei überlappenden Boxen werden gemeinsam
      überdeckte Void-Pixel mehrfach geschrieben (last-write-wins); da beide Boxen dort plausiblen
      Inhalt liefern, ist die Reihenfolge kosmetisch. Überlapp-Pixel mit ``mask == 0`` sind
      Hard-Copy aus ``rotated``: Mehrfach-Schreiben mit identischem Wert ist No-Op.

    Args:
        rotated: ``uint8``-RGB-Array ``(H, W, 3)`` — Output von
            :func:`cv2.warpAffine` mit ``BORDER_CONSTANT=0``.
        mask: ``uint8``-Array ``(H, W)`` aus
            :func:`compute_rotation_void_mask` (``255`` = fülle hier).
        pipeline: :class:`LamaSession`-Handle, vom Aufrufer injiziert.

    Returns:
        ``uint8``-RGB-Array ``(H, W, 3)`` mit gefüllten Voids.

    Raises:
        ValueError: bei Shape-/dtype-Mismatch zwischen ``rotated`` und
            ``mask``.
    """
    if rotated.ndim != 3 or rotated.shape[2] != 3:
        raise ValueError(f"rotated muss Shape (H, W, 3) haben, war {rotated.shape}")
    if rotated.dtype != np.uint8:
        raise ValueError(f"rotated muss dtype uint8 haben, war {rotated.dtype}")
    if mask.ndim != 2 or mask.shape != rotated.shape[:2]:
        raise ValueError(f"mask muss Shape {rotated.shape[:2]} haben, war {mask.shape}")
    if mask.dtype != np.uint8:
        raise ValueError(f"mask muss dtype uint8 haben, war {mask.dtype}")

    h, w = rotated.shape[:2]
    out = rotated.copy()

    # Tile-Anker aus dem lückenlosen 2D-Raster (statt der festen 4 Ecken). Schwarz-freie Boxen
    # werden in der Schleife per Masken-Check übersprungen.
    tiles = _plan_void_tiles(h, w, _LAMA_TILE_PX, _LAMA_OVERLAP)

    for x0, y0 in tiles:
        x1 = min(x0 + _LAMA_TILE_PX, w)
        y1 = min(y0 + _LAMA_TILE_PX, h)
        tile_w = x1 - x0
        tile_h = y1 - y0

        # Slice aus dem in-progress ``out`` lesen, damit überlappende
        # Mitte-Pixel (kleine Bilder) bereits den hard-kopierten Wert
        # zurückliefern — bei mask==0 ist das identisch zu ``rotated``.
        tile = out[y0:y1, x0:x1].copy()
        tile_mask = mask[y0:y1, x0:x1].copy()

        pad_bottom = _LAMA_TILE_PX - tile_h
        pad_right = _LAMA_TILE_PX - tile_w
        if pad_bottom > 0 or pad_right > 0:
            tile = cv2.copyMakeBorder(
                tile,
                top=0,
                bottom=pad_bottom,
                left=0,
                right=pad_right,
                borderType=cv2.BORDER_REFLECT_101,
            )
            # Padding-Maske == 0: LaMa-Output am Padding-Rand wird durch
            # Hard-Copy verworfen, der reflektierte Original-Inhalt bleibt.
            tile_mask = cv2.copyMakeBorder(
                tile_mask,
                top=0,
                bottom=pad_bottom,
                left=0,
                right=pad_right,
                borderType=cv2.BORDER_CONSTANT,
                value=0,
            )

        if not bool((tile_mask == 255).any()):
            # Keine Voids in diesem Tile (z. B. sehr kleiner Rotationswinkel,
            # oder Eck-Dreieck liegt ganz außerhalb dieser Tile-Auswahl).
            # Inferenz wäre reine Rechenzeit.
            continue

        inferred = pipeline.infer(tile, tile_mask)
        # Pixel-Hard-Copy: außerhalb der Maske bit-identisch zum Tile-Input
        # (das wiederum aus ``out`` stammt — also rotated mit ggf. Padding).
        # Analog zur Post-Korrektur in ``backend.core.lama_filler.fill_with_lama``.
        # Defensive ``.copy()`` falls die Pipeline das Input-Array
        # zurückgibt (Mock-Pipelines im Test können das tun).
        inactive = tile_mask == 0
        inferred = inferred.copy() if inferred is tile else np.ascontiguousarray(inferred)
        inferred[inactive] = tile[inactive]

        # Zurück auf original-Tile-Größe (Padding abschneiden), in out schreiben.
        out[y0:y1, x0:x1] = inferred[:tile_h, :tile_w]

    return out


# --- Spiegel-Kontext-Eckenfüller (mirror) -------------------------


class _MirrorPlan(NamedTuple):
    """Reine Geometrie-Quelle für den ``mirror``-Pfad.

    Alle Felder folgen aus ``(h, w, rotate_deg)`` deterministisch
    (:func:`_plan_mirror_fill`) — keine Pipeline, kein File-IO, voll
    ohne-LaMa-testbar.

    Attribute:
        margin: Spiegel-Pad-Rand M (px) rundum vor der Rotation.
        matrix: ``2x3``-Affin-Matrix für das **gepaddete** Bild
            (``expand=True`` auf die gepaddeten Maße).
        padded_w / padded_h: Ziel-Canvas des gepaddeten Warps (px).
        crop_x / crop_y: linke obere Ecke des Rück-Crops auf das
            ``lama``-deckungsgleiche Bounding-Box-Fenster (px).
        out_w / out_h: Maße dieses Fensters — **identisch** zum
            ``lama``-Pfad-Output ``_rotation_transform(h, w, deg, expand=True)``.
        triangle_depth: senkrechte Eck-Dreieck-Tiefe (px), Basis für die
            Margin- und die Out-of-Scope-Entscheidung.
    """

    margin: int
    matrix: np.ndarray
    padded_w: int
    padded_h: int
    crop_x: int
    crop_y: int
    out_w: int
    out_h: int
    triangle_depth: float


def _triangle_depth_px(h: int, w: int, rotate_deg: float) -> float:
    """Senkrechte Eck-Dreieck-Tiefe (px): ``max(H,W)·|sin α|·|cos α|``.

    Die begrenzende Größe für die 512²-LaMa-Box. Aus der **tatsächlich
    verwendeten** Dreh-Matrix gelesen wäre genauer, aber die geschlossene Formel reicht für die
    Margin-Dimensionierung und die Out-of-Scope-Warnung.
    """
    angle = math.radians(rotate_deg)
    return max(h, w) * abs(math.sin(angle)) * abs(math.cos(angle))


def _mirror_pad_margin(h: int, w: int, rotate_deg: float) -> int:
    """Adaptiver Spiegel-Pad-Rand M (px) für den ``mirror``-Pfad.

    ``M = Dreieck-Tiefe + Reserve``, geklemmt auf ``[_MIRROR_PAD_MIN_PX, min(H,W)-1]``. Adaptiv
    vermeidet Verschwendung bei kleinen Winkeln und garantiert, dass auch die **äußere**
    Dreieck-Seite gespiegelten Kontext in der 512²-Box hat. Die obere Grenze ``min(H,W)-1`` ist
    hart: ``BORDER_REFLECT_101`` kann höchstens ``dim-1`` px spiegeln.

    Beispiel: 4° / 1200 px → Tiefe 84, M = 84 + 96 = 180 px.

    Args:
        h: Bildhöhe in Pixeln (> 0).
        w: Bildbreite in Pixeln (> 0).
        rotate_deg: Rotationswinkel in Grad (endlich).

    Returns:
        Margin M in Pixeln.
    """
    depth = _triangle_depth_px(h, w, rotate_deg)
    margin = int(math.ceil(depth)) + _MIRROR_PAD_RESERVE_PX
    margin = max(_MIRROR_PAD_MIN_PX, margin)
    # Obere Grenze hart: BORDER_REFLECT_101 spiegelt höchstens dim-1 px.
    return min(margin, min(h, w) - 1)


def _plan_mirror_fill(h: int, w: int, rotate_deg: float) -> _MirrorPlan:
    """Leitet die komplette ``mirror``-Geometrie aus ``(h, w, rotate_deg)`` ab.

    Pure Funktion (kein cv2-Warp, nur Matrix-Algebra). Der gepaddete Warp nutzt
    ``_rotation_transform(expand=True)`` auf den **gepaddeten** Maßen; das Rück-Crop-Fenster sind
    die **un**gepaddeten Bounding-Box-Maße (``out_w, out_h``), zentriert im gepaddeten Frame. Weil
    Padding symmetrisch ist und beide Warps um das jeweilige Zentrum drehen, fällt das ungepaddete
    Zentrum auf das gepaddete Canvas-Zentrum — der zentrale ``out_w × out_h``-Ausschnitt deckt sich
    daher mit dem gedrehten Original-Rechteck (deckungsgleich zum ``lama``-Pfad).

    Args:
        h: Bildhöhe in Pixeln (> 0).
        w: Bildbreite in Pixeln (> 0).
        rotate_deg: Rotationswinkel in Grad (endlich, != 0 erwartet).

    Returns:
        :class:`_MirrorPlan`.
    """
    margin = _mirror_pad_margin(h, w, rotate_deg)
    padded_h = h + 2 * margin
    padded_w = w + 2 * margin
    matrix, p_w, p_h = _rotation_transform(padded_h, padded_w, rotate_deg, expand=True)
    # Ungepaddetes Bounding-Box-Fenster = exakt der ``lama``-Output.
    _m, out_w, out_h = _rotation_transform(h, w, rotate_deg, expand=True)
    # Zentriert im gepaddeten Frame (floor → Slice bleibt in-range).
    crop_x = (p_w - out_w) // 2
    crop_y = (p_h - out_h) // 2
    return _MirrorPlan(
        margin=margin,
        matrix=matrix,
        padded_w=p_w,
        padded_h=p_h,
        crop_x=crop_x,
        crop_y=crop_y,
        out_w=out_w,
        out_h=out_h,
        triangle_depth=_triangle_depth_px(h, w, rotate_deg),
    )


def compute_mirror_void_mask(
    image_shape: tuple[int, int],
    rotate_deg: float,
) -> np.ndarray:
    """Liefert die ``mirror``-Void-Maske im **gepaddeten gedrehten Frame**.

    Methode:

    1. Ein S0-Label (``255`` im zentralen ``H×W``-Bereich des gepaddeten
       Bildes, ``0`` im Spiegel-Rand) wird mit **derselben** Matrix gewarpt
       wie das gepaddete Bild in :func:`_apply_mirror_fill`
       (``INTER_NEAREST``, ``BORDER_CONSTANT=0``) → die pixelgenaue Lage des
       Original-Rechtecks im gedrehten Frame.
    2. Void = ``(innerhalb des ungepaddeten Bounding-Box-Fensters)`` UND
       ``(kein S0-Pixel)`` — also exakt die vier Eck-Dreiecke **innerhalb**
       des Rück-Crop-Fensters. Kein gespiegeltes Pixel überlebt im Output
       (ganzes Dreieck, kein V).
    3. Dilatation ``_MIRROR_SEAM_DILATE_PX`` px **in die S0-Seite**
       (deckt den ``INTER_LANCZOS4``-Saum ab), anschließend
       hart auf das Fenster geklemmt — die Füllung bleibt aufs Crop-Fenster
       begrenzt.

    Bei ``rotate_deg == 0.0`` ist die Maske komplett ``0`` (Shape
    ``(H, W)``, kein Padding, kein Void).

    Args:
        image_shape: ``(H, W)`` in Pixeln, beide > 0 (Original-Input-Maße).
        rotate_deg: Rotationswinkel in Grad (endlich).

    Returns:
        ``np.uint8``-Array in ``{0, 255}``. Shape ``(H, W)`` bei
        ``rotate_deg == 0``, sonst ``(padded_h, padded_w)`` — deckungsgleich
        mit dem gepaddeten Bild-Warp in :func:`_apply_mirror_fill`.

    Raises:
        ValueError: bei nicht-positiver ``image_shape`` oder nicht-
            endlichem ``rotate_deg``.
    """
    h, w = image_shape
    if w <= 0 or h <= 0:
        raise ValueError(f"image_shape muss positive Maße haben, war {image_shape!r}")
    if not math.isfinite(rotate_deg):
        raise ValueError(f"rotate_deg muss endlich sein, war {rotate_deg!r}")

    if rotate_deg == 0.0:
        return np.zeros((h, w), dtype=np.uint8)

    plan = _plan_mirror_fill(h, w, rotate_deg)

    # S0-Label im UNgedrehten gepaddeten Frame, dann mit derselben Matrix
    # gewarpt wie das Bild → pixelgenaue Lage des Original-Rechtecks.
    label_src = np.zeros((h + 2 * plan.margin, w + 2 * plan.margin), dtype=np.uint8)
    label_src[plan.margin : plan.margin + h, plan.margin : plan.margin + w] = 255
    s0 = cv2.warpAffine(
        label_src,
        plan.matrix,
        (plan.padded_w, plan.padded_h),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )

    # Rück-Crop-Fenster (= ``lama``-Bounding-Box) als Maske.
    window = np.zeros((plan.padded_h, plan.padded_w), dtype=bool)
    window[
        plan.crop_y : plan.crop_y + plan.out_h,
        plan.crop_x : plan.crop_x + plan.out_w,
    ] = True

    # Void = innerhalb Fenster UND kein S0-Pixel = die vier Eck-Dreiecke.
    void = np.zeros((plan.padded_h, plan.padded_w), dtype=np.uint8)
    void[window & (s0 == 0)] = 255

    # Saum mitfressen: in die S0-Seite dilatieren, dann hart aufs Fenster
    # klemmen (kein Spiegel-Pixel außerhalb des Crops wird markiert).
    ksize = 2 * _MIRROR_SEAM_DILATE_PX + 1
    kernel = cv2.getStructuringElement(cv2.MORPH_RECT, (ksize, ksize))
    void = cv2.dilate(void, kernel, iterations=1)
    void[~window] = 0
    return void


def _multiscale_zoom(triangle_depth: float) -> float:
    """Zoom-Faktor ``s`` für den Multi-Scale-Pfad (pure).

    ``s = min(1, target / D)`` mit ``target = _MULTISCALE_TARGET_VOID_FRAC · _LAMA_TILE_PX ≈ 171
    px``. Bei flachem Void (``D ≤ target``) ist ``s = 1``. Bei tiefem Void (``D > target``)
    schrumpft ``s`` proportional, sodass die **grobe** Dreieck-Tiefe wieder den belegten Sweetspot
    ``≈ target`` trifft.

    Args:
        triangle_depth: Eck-Dreieck-Tiefe ``D`` in Pixeln (>= 0).

    Returns:
        Zoom-Faktor in ``(0, 1]``.
    """
    target_depth = _MULTISCALE_TARGET_VOID_FRAC * _LAMA_TILE_PX
    if triangle_depth <= 0.0:
        return 1.0
    return min(1.0, target_depth / triangle_depth)


def _composite_void_pixels(
    sharp_window: np.ndarray,
    filled: np.ndarray,
    void_window: np.ndarray,
) -> np.ndarray:
    """Setzt ``filled`` nur in den Void-Pixeln in ``sharp_window`` (pure).

    Hard-Copy: überall außer im Void bleibt ``sharp_window`` **pixelscharf**
    (unangetastet); nur wo ``void_window == 255`` ist, wird der (hoch-
    skalierte, weichere) Füll-Inhalt aus ``filled`` eingesetzt. Alle drei
    Arrays müssen deckungsgleich sein (gleiche ``out_h × out_w``-Geometrie).

    Args:
        sharp_window: scharfer Voll-Auflösungs-Frame ``(H, W, 3)`` uint8.
        filled: hoch-skalierter grober Füll-Frame, gleiche Shape.
        void_window: Void-Maske ``(H, W)`` uint8 in ``{0, 255}``.

    Returns:
        Neues ``uint8``-Array (contiguous), Shape wie ``sharp_window``.
    """
    out = sharp_window.copy()
    void = void_window == 255
    out[void] = filled[void]
    return np.ascontiguousarray(out)


def _apply_mirror_fill(
    image: np.ndarray,
    rotate_deg: float,
    *,
    pipeline: LamaSession,
) -> np.ndarray:
    """Voller ``mirror``-Pfad: Spiegel-Pad → Drehen → Füllen → Rück-Crop.

    Schritte (flacher Void, ``D ≤ _MIRROR_MAX_TRIANGLE_DEPTH_PX``):

    1. Original rundum ``BORDER_REFLECT_101``-padden (``M`` =
       :func:`_mirror_pad_margin`) — die Spiegelung ist maserungs-
       ausgerichtet und an der Faltachse C⁰-stetig.
    2. Gepaddetes Bild über ``_rotation_transform(expand=True)`` drehen
       (``BORDER_CONSTANT=0``, ``INTER_LANCZOS4``). Die Eck-Dreiecke des
       Original-Rechtecks liegen jetzt **innerhalb** echter gespiegelter
       Pixel → beidseitiger Kontext.
    3. :func:`compute_mirror_void_mask` markiert die ganzen Eck-Dreiecke
       (+ Saum-Dilatation), :func:`fill_rotation_voids` füllt sie über die
       Bestands-Raster-Tile-Schleife. LaMa regeneriert das ganze Dreieck —
       kein gespiegeltes Pixel überlebt (kein V).
    4. Rück-Crop auf das ``out_w × out_h``-Fenster → **deckungsgleich** zum
       ``lama``-Pfad-Output.

    **Tiefer Void** (``D > _MIRROR_MAX_TRIANGLE_DEPTH_PX``, groß×groß-Winkel-Fall): greift
    automatisch der Multi-Scale-Pfad. Statt direkt im scharfen Frame zu füllen (eine 512²-LaMa-Box
    hat dann keinen Platz mehr für beidseitigen Kontext → toter Block), wird das Original um
    :func:`_multiscale_zoom` ``s < 1`` runter-skaliert (``INTER_AREA``), per Rekursion durch den
    **flachen** ``mirror``-Pfad grob gefüllt (Void-Tiefe jetzt im Sweetspot, keine Drift), auf die
    Fenstergröße hoch-skaliert (``INTER_CUBIC``) und nur in den Void-Pixeln in den **scharfen**
    Frame zurückkomponiert (:func:`_composite_void_pixels`). S0 bleibt pixelscharf.
    Selbst-skalierend: ``s == 1`` ⇒ bit-identisch zum flachen Pfad. Beide Äste liefern dieselbe
    ``out_h × out_w``-Shape.

    Wird **nur** aus :func:`apply_prep` (``fill_mode='mirror'``,
    ``rotate_deg != 0``) gerufen; die Pipeline-Pflicht ist dort geprüft.

    Args:
        image: ``uint8``-RGB-Array ``(H, W, 3)``.
        rotate_deg: Rotationswinkel in Grad (endlich, != 0).
        pipeline: :class:`LamaSession`-Handle.

    Returns:
        ``uint8``-RGB-Array ``(out_h, out_w, 3)`` (contiguous).
    """
    h, w = image.shape[:2]
    plan = _plan_mirror_fill(h, w, rotate_deg)

    # Gepaddeter gedrehter Voll-Auflösungs-Frame — für beide Äste nötig:
    # der flache Pfad füllt darin direkt, der Multi-Scale-Pfad nutzt ihn als
    # **scharfen** S0-Frame für das Komposit.
    padded = cv2.copyMakeBorder(
        image,
        top=plan.margin,
        bottom=plan.margin,
        left=plan.margin,
        right=plan.margin,
        borderType=cv2.BORDER_REFLECT_101,
    )
    rotated = cv2.warpAffine(
        padded,
        plan.matrix,
        (plan.padded_w, plan.padded_h),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    mask = compute_mirror_void_mask((h, w), rotate_deg)
    crop = (
        slice(plan.crop_y, plan.crop_y + plan.out_h),
        slice(plan.crop_x, plan.crop_x + plan.out_w),
    )

    if plan.triangle_depth <= _MIRROR_MAX_TRIANGLE_DEPTH_PX:
        # Flacher Void: beidseitiger Kontext passt in die 512²-Box → direkt im scharfen Frame
        # füllen, zurück-croppen.
        filled = fill_rotation_voids(rotated, mask, pipeline=pipeline)
        # Contiguous, damit der nachgelagerte Encoder keinen versteckten
        # View auf den großen Frame hält.
        return np.ascontiguousarray(filled[crop])

    # Tiefer Void: runter-skalieren bis die Void-Tiefe in den Sweetspot fällt, durch den
    # **flachen** mirror-Pfad grob füllen, hoch- skalieren, nur die Void-Pixel in den scharfen
    # S0-Frame komponieren.
    scale = _multiscale_zoom(plan.triangle_depth)
    small = cv2.resize(
        image,
        (max(1, round(w * scale)), max(1, round(h * scale))),
        interpolation=cv2.INTER_AREA,
    )
    # Rekursion: ``small`` hat Dreieck-Tiefe ≈ Sweetspot ≤ Schwelle → nimmt
    # garantiert den flachen Ast (kein zweiter Downscale, keine Endlos-
    # Rekursion). Liefert den groben Bounding-Box-Fill in Klein-Auflösung.
    filled_small = _apply_mirror_fill(small, rotate_deg, pipeline=pipeline)
    filled_up = cv2.resize(filled_small, (plan.out_w, plan.out_h), interpolation=cv2.INTER_CUBIC)
    sharp_window = rotated[crop]
    void_window = mask[crop]
    return _composite_void_pixels(sharp_window, filled_up, void_window)


# --- Quilting-Eckenfüller (quilting) ------------------------------


def _apply_quilting_fill(
    image: np.ndarray,
    rotate_deg: float,
    *,
    seed: int = 0,
    progress_callback: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """Voller ``quilting``-Pfad: Spiegel-Pad → Void-Rückdrehen → Quilting → Warp → Crop.

    Schritte:

    1. Original rundum ``BORDER_REFLECT_101``-padden (M =
       :func:`_mirror_pad_margin`, geteilt mit ``mirror``).
    2. Die ``mirror``-Void-Maske (gedrehter gepaddeter Frame) um **-Winkel**
       zurück-drehen → die Eck-Dreiecke werden achsen-parallele Keil-Bänder
       entlang der S0-Kanten. Nur die Maske wird gedreht (``INTER_NEAREST``),
       das Bild bleibt scharf 1×.
    3. Die Bänder per :func:`_quilt_fill_canonical` mit echten Patches aus dem
       scharfen Original füllen (vom S0-Rand nach außen wachsend, Min-Cut-
       Naht). Patch-Quelle ist das **voll-aufgeloeste** Original — kein
       Downscale, alle echten Adern.
    4. Das Komposit vorwärts drehen (``INTER_LANCZOS4``) und auf das
       ``lama``/``mirror``-deckungsgleiche ``out_w × out_h``-Fenster croppen.

    Wird **nur** aus :func:`apply_prep` (``fill_mode='quilting'``,
    ``rotate_deg != 0``) gerufen. Anders als ``lama``/``mirror`` **ohne**
    Pipeline.

    Args:
        Reicht 1:1 an :func:`_quilt_fill_canonical` durch; ohne Pixel-Effekt.

    Returns:
        ``uint8``-RGB-Array ``(out_h, out_w, 3)`` (contiguous), deckungsgleich
        zum ``lama``/``mirror``-Pfad.
    """
    h, w = image.shape[:2]
    patch_px, overlap_px = _quilt_patch_params(h, w)
    source = np.ascontiguousarray(image)  # Patch-Quelle = scharfes Original
    plan = _plan_mirror_fill(h, w, rotate_deg)
    m = plan.margin
    padded = cv2.copyMakeBorder(image, m, m, m, m, borderType=cv2.BORDER_REFLECT_101)

    # Void-Maske (gedrehter gepaddeter Frame) zurück in die gerade Lage drehen.
    void_pad = compute_mirror_void_mask((h, w), rotate_deg)
    inv = cv2.invertAffineTransform(plan.matrix)
    void_canonical = cv2.warpAffine(
        void_pad,
        inv,
        (w + 2 * m, h + 2 * m),
        flags=cv2.INTER_NEAREST,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=0,
    )

    composite = _quilt_fill_canonical(
        padded,
        void_canonical,
        source,
        margin=m,
        orig_h=h,
        orig_w=w,
        patch_px=patch_px,
        overlap_px=overlap_px,
        seed=seed,
        progress_callback=progress_callback,
    )

    # Komposit (echtes S0 + Quilting, per Min-Cut verzahnt) vorwärts drehen
    # und auf das ``lama``/``mirror``-deckungsgleiche Fenster croppen.
    out_full = cv2.warpAffine(
        composite,
        plan.matrix,
        (plan.padded_w, plan.padded_h),
        flags=cv2.INTER_LANCZOS4,
        borderMode=cv2.BORDER_CONSTANT,
        borderValue=(0, 0, 0),
    )
    return np.ascontiguousarray(
        out_full[plan.crop_y : plan.crop_y + plan.out_h, plan.crop_x : plan.crop_x + plan.out_w]
    )
