"""Offset-Methodik für die nahtlose Master-Kachel.

Pure Pipeline-Funktionen ohne File-IO, Pipeline- oder Logger-Abhängigkeiten.
Erzeugt aus einem Sample-Bild durch zyklische Halbbild-Verschiebung
(``np.roll`` um H/2 und W/2) einen Zustand, in dem die ehemals nahtfreien
Innenkanten als außenliegende Kanten weiterleben — die problematischen
Außenkanten des Originals landen dafür als Naht-Kreuz in der Bildmitte
und werden anschließend per Inpainting gefüllt (siehe
:mod:`backend.core.lama_filler`).

Stand:

* :class:`OffsetError` — Fehlerklasse für ungültige Maskenparameter
  und Hyperparameter (Aspekt-, Pixel-, Seam-Range-Verstöße).
* :func:`compute_offset_mask` — Boolean-uint8-Maske mit Naht-Kreuz in
  der Bildmitte. ``255`` markiert Pixel, die vom Filler ersetzt werden,
  ``0`` markiert Pixel, die bit-identisch erhalten bleiben müssen.
* :func:`apply_offset` — ``np.roll(image, shift=(+H/2, +W/2))``.
* :func:`undo_offset` — ``np.roll(image, shift=(-H/2, -W/2))``. Inverse
  zu :func:`apply_offset` für beliebige Bild-Dimensionen.
* :func:`generate_seamless_tile` — Orchestrator: Validierung →
  Resampling → Offset → Maske → LaMa-Filler → undo_offset. Pipeline-
  Handle wird von außen injiziert (siehe :class:`backend.core.lama_filler.LamaSession`).

Tile-Seamlessness ist rotationsinvariant.
"""

from __future__ import annotations

import logging

import cv2
import numpy as np

from backend.core.lama_filler import LamaSession, fill_with_lama

logger = logging.getLogger(__name__)

DEFAULT_SEAM_WIDTH_PCT = 0.08
"""Default-Naht-Breite als Anteil der jeweiligen Bildkantenlänge (8%).

Bei 1024² resultiert das in einem Kreuz von ca. 82 px Breite und einem
Mask-Anteil von ca. 15.4% der Pixel; ca. 84.6% bleiben bit-identisch.
"""

MIN_SEAM_WIDTH_PCT = 0.04
"""Untere Grenze (4%) — schmaler liefert LaMa zu wenig Kontext."""

MAX_SEAM_WIDTH_PCT = 0.15
"""Obere Grenze (15%) — darüber bleibt zu wenig Originalmaterial erhalten."""

MIN_SEAM_WIDTH_PX = 8
"""Untere Pixel-Grenze für die Pixel-Override-Variante in
:func:`compute_offset_mask` und :func:`generate_seamless_tile`.

Wert ist absichtlich kleiner als ``round(MIN_SEAM_WIDTH_PCT * MIN_SIDE_PX)``
(= 21 px bei 512²) — der pct-Pfad bleibt als Fallback im Schema, die
Pixel-Variante macht aber ihre eigene Range auf, damit auch sehr schmale
Naht-Streifen testbar bleiben."""

MAX_SEAM_WIDTH_PX = 128
"""Obere Pixel-Grenze für die Pixel-Override-Variante. ``128`` = ein
Viertel der 512²-Master-Kantenlänge; analog
:data:`MAX_SEAM_WIDTH_PCT` × 512 ≈ 77 px ist die Pixel-Variante etwas
großzügiger nach oben, weil der Composer-User pro Achse eine bewusste
Wahl trifft (anders als die symmetrische pct-Variante)."""

DEFAULT_SEAM_WIDTH_PX = 41
"""Default-Naht-Breite in Pixeln für die Pixel-Override-Variante.
``round(DEFAULT_SEAM_WIDTH_PCT * MIN_SIDE_PX) = round(0.08 * 512) = 41``."""

# Konsequenz:
# - ``MASTER_PX`` ist **fix auf 512**; ``MIN_SIDE_PX = MAX_SIDE_PX = 512``.
# - ``_compute_target_size`` resamplet hart auf ``(512, 512)`` — Aspekt-Information geht verloren,
#   bei der CSS-Tiling-Anzeige im Frontend wird das Material aber wieder unverzerrt repetiert.
# - Aspekt-erhaltendes Resampling mit Reflection-Padding ist eine eigene spätere Erweiterung
#   (Material-Identität für extrem rechteckige Samples).

MIN_SIDE_PX: int = 512
"""Untere Pixel-Grenze für jede Master-Tile-Seite. Gleich :data:`MAX_SIDE_PX` — das
Carve/LaMa-Onnx-Modell hat fixe 512×512-Input-Dimensionen, andere Werte würden zur Inferenz-Zeit
mit ``onnxruntime.InvalidArgument`` brechen."""

MAX_SIDE_PX: int = 512
"""Obere Pixel-Grenze für die Längsseite der Master-Tile."""

MAX_ASPECT: float = 6.0
"""Maximaler Aspekt ``max(w/h, h/w)``. Samples darüber werden
mit Klartext-:class:`OffsetError` abgewiesen. Bei Aspekt ≤ 6 wird der Sample hart auf 512×512
resampelt."""

MULTIPLE_OF: int = 64
"""Pixel-Quantum für Master-Tile-Seiten — historisch Constraint für ``apply_offset ∘ apply_offset =
id``."""

DEFAULT_MASTER_PX: int = 512
"""Default-Längsseite der Master-Kachel."""


class OffsetError(ValueError):
    """Ungültiger Parameter für die Offset-Mechanik (z. B. Nahtbreite
    außerhalb ``[MIN_SEAM_WIDTH_PCT, MAX_SEAM_WIDTH_PCT]``).
    """


def compute_offset_mask(
    shape: tuple[int, int],
    seam_width_pct: float = DEFAULT_SEAM_WIDTH_PCT,
    *,
    seam_width_px: tuple[int, int] | None = None,
) -> np.ndarray:
    """Erzeuge die Naht-Kreuz-Maske für die offset-verschobene Bildmitte.

    Die Maske besteht aus einem horizontalen und einem vertikalen Streifen,
    die sich in der Bildmitte kreuzen. Genau diese Pixel werden vom Filler
    (LaMa, Quilting, cv2.inpaint) ersetzt — der Rest des offset-verschobenen
    Bildes bleibt bit-identisch zum Original.

    Zwei Eingabe-Pfade:

    * ``seam_width_pct`` (Default 8%) — symmetrisch, derselbe Anteil für H
      und W. Bestehender Pfad für Tiles/TilesQ/CLI.
    * ``seam_width_px=(sw_y, sw_x)`` — direkte Pixel-Vorgabe pro Achse, überschreibt
      ``seam_width_pct``. Wird vom Composer-Pfad (V2) genutzt, der zwei unabhängige Pixel-Slider
      exponiert (Holzmaserung vs. Steinfugen brauchen oft asymmetrisches Fade).

    :param shape: ``(height, width)`` des Bildes in Pixeln. Beide
        Dimensionen müssen ≥ 16 sein, damit die Naht überhaupt ein
        sinnvolles Pixel-Budget hat.
    :param seam_width_pct: Anteil der jeweiligen Kantenlänge für die
        Naht-Breite. Default 8% (:data:`DEFAULT_SEAM_WIDTH_PCT`).
        Wertebereich ``[MIN_SEAM_WIDTH_PCT, MAX_SEAM_WIDTH_PCT]``.
        Ignoriert, wenn ``seam_width_px`` gesetzt ist.
    :param seam_width_px: optionales Pixel-Override ``(sw_y, sw_x)``.
        Beide Werte müssen positiv und kleiner als die halbe jeweilige
        Achsen-Länge sein. Range-Validierung gegen
        ``[MIN_SEAM_WIDTH_PX, MAX_SEAM_WIDTH_PX]`` macht der Aufrufer
        (Schema-Schicht) — hier nur Geometrie-Sanity, damit auch
        Tests/CLI mit kleinen Test-Bildern den Pfad nutzen können.
    :returns: ``uint8``-Array ``(H, W)`` mit ``255`` an Naht-Kreuz-
        Positionen, ``0`` außerhalb.
    :raises OffsetError: bei ungültiger ``shape``, ungültigem
        ``seam_width_pct`` oder ungültigem ``seam_width_px``.
    """
    if len(shape) != 2:
        raise OffsetError(f"shape muss (H, W) sein, erhalten: {shape!r}")
    h, w = shape
    if h < 16 or w < 16:
        raise OffsetError(f"shape muss in beiden Achsen >= 16 px sein, erhalten: ({h}, {w})")

    if seam_width_px is not None:
        if len(seam_width_px) != 2:
            raise OffsetError(f"seam_width_px muss (sw_y, sw_x) sein, erhalten: {seam_width_px!r}")
        sw_y, sw_x = seam_width_px
        if sw_y < 1 or sw_x < 1:
            raise OffsetError(f"seam_width_px-Komponenten müssen >= 1 sein, war {seam_width_px!r}")
        if sw_y >= h or sw_x >= w:
            raise OffsetError(
                f"seam_width_px={seam_width_px!r} muss kleiner als shape={shape!r} sein."
            )
    else:
        if not (MIN_SEAM_WIDTH_PCT <= seam_width_pct <= MAX_SEAM_WIDTH_PCT):
            raise OffsetError(
                f"seam_width_pct={seam_width_pct} liegt außerhalb "
                f"[{MIN_SEAM_WIDTH_PCT}, {MAX_SEAM_WIDTH_PCT}]"
            )
        sw_y = max(int(round(h * seam_width_pct)), 1)
        sw_x = max(int(round(w * seam_width_pct)), 1)

    mask = np.zeros((h, w), dtype=np.uint8)
    y0 = h // 2 - sw_y // 2
    y1 = y0 + sw_y
    x0 = w // 2 - sw_x // 2
    x1 = x0 + sw_x
    mask[y0:y1, :] = 255
    mask[:, x0:x1] = 255
    return mask


def apply_offset(image: np.ndarray) -> np.ndarray:
    """Verschiebe das Bild zyklisch um ``(H/2, W/2)``.

    Nach dem Aufruf liegen die ehemals außenliegenden Sample-Kanten als
    Kreuz in der Bildmitte; die neuen Außenkanten sind bereits nahtlos,
    weil sie aus benachbarten Innenpixeln des Originals stammen.

    :param image: NumPy-Array mit mindestens 2 Achsen. ``np.roll`` rollt
        ausschließlich entlang ``axis=(0, 1)``, sodass mehrkanalige
        Bilder ``(H, W, C)`` korrekt behandelt werden.
    :returns: Neues Array gleicher ``shape`` und ``dtype``.
    """
    h, w = image.shape[:2]
    return np.roll(image, shift=(h // 2, w // 2), axis=(0, 1))


def undo_offset(image: np.ndarray) -> np.ndarray:
    """Inverse zu :func:`apply_offset`.

    Für beliebige Dimensionen gilt ``undo_offset(apply_offset(x)) == x``
    (np.roll ist exakt invertierbar mit negativem Shift gleicher
    Magnitude). Für gerade ``H`` und ``W`` ist zusätzlich
    ``apply_offset(apply_offset(x)) == x``; bei ungeraden Dimensionen
    verbleibt eine Verschiebung um 1 Pixel.

    :param image: NumPy-Array mit mindestens 2 Achsen.
    :returns: Neues Array gleicher ``shape`` und ``dtype``.
    """
    h, w = image.shape[:2]
    return np.roll(image, shift=(-(h // 2), -(w // 2)), axis=(0, 1))


# --- Validierung (Orchestrator-Vorbedingung) -----------------------


def _validate_sample(sample: np.ndarray) -> None:
    """Sample muss ``uint8``-RGB ``(H, W, 3)`` mit ``H, W >= 1`` sein."""
    if not isinstance(sample, np.ndarray):
        raise OffsetError(f"sample muss numpy.ndarray sein, war {type(sample).__name__}")
    if sample.ndim != 3 or sample.shape[2] != 3:
        raise OffsetError(f"sample muss Shape (H, W, 3) haben, war {sample.shape}")
    if sample.dtype != np.uint8:
        raise OffsetError(f"sample muss dtype uint8 haben, war {sample.dtype}")
    if sample.shape[0] < 1 or sample.shape[1] < 1:
        raise OffsetError(f"sample muss in beiden Achsen >= 1 px sein, war {sample.shape[:2]}")


def _validate_source_cm(source_cm: tuple[float, float]) -> None:
    """``source_cm`` muss zwei positive Werte enthalten."""
    if len(source_cm) != 2:
        raise OffsetError(f"source_cm muss (width_cm, height_cm) sein, war {source_cm!r}")
    w_cm, h_cm = source_cm
    if w_cm <= 0 or h_cm <= 0:
        raise OffsetError(f"source_cm-Komponenten müssen > 0 sein, war {source_cm!r}")


def _validate_hyperparams(
    *,
    seam_width_pct: float,
    master_px: int,
    seed: int,
    seam_width_px: tuple[int, int] | None = None,
) -> None:
    """Hyperparameter-Plausibilitäts-Check.

    * ``seam_width_pct`` in ``[MIN_SEAM_WIDTH_PCT, MAX_SEAM_WIDTH_PCT]``
      (geprüft nur, wenn ``seam_width_px is None`` — sonst überschreibt
      die Pixel-Variante den Wert ohnehin).
    * ``seam_width_px``-Komponenten in
      ``[MIN_SEAM_WIDTH_PX, MAX_SEAM_WIDTH_PX]``, wenn gesetzt.
    * ``master_px`` in ``[MIN_SIDE_PX, MAX_SIDE_PX]`` (keine stille Clipping-Logik mehr; Aufrufer
      muss korrekten Wert übergeben).
    * ``seed`` muss ``int`` sein (V1.5 nutzt LaMa deterministisch, der
      Seed-Vertrag bleibt für API-Stabilität in der Signatur).
    """
    if seam_width_px is not None:
        if len(seam_width_px) != 2:
            raise OffsetError(f"seam_width_px muss (sw_y, sw_x) sein, erhalten: {seam_width_px!r}")
        sw_y, sw_x = seam_width_px
        if not (MIN_SEAM_WIDTH_PX <= sw_y <= MAX_SEAM_WIDTH_PX):
            raise OffsetError(
                f"seam_width_px[0]={sw_y} liegt außerhalb "
                f"[{MIN_SEAM_WIDTH_PX}, {MAX_SEAM_WIDTH_PX}]"
            )
        if not (MIN_SEAM_WIDTH_PX <= sw_x <= MAX_SEAM_WIDTH_PX):
            raise OffsetError(
                f"seam_width_px[1]={sw_x} liegt außerhalb "
                f"[{MIN_SEAM_WIDTH_PX}, {MAX_SEAM_WIDTH_PX}]"
            )
    elif not (MIN_SEAM_WIDTH_PCT <= seam_width_pct <= MAX_SEAM_WIDTH_PCT):
        raise OffsetError(
            f"seam_width_pct={seam_width_pct} liegt außerhalb "
            f"[{MIN_SEAM_WIDTH_PCT}, {MAX_SEAM_WIDTH_PCT}]"
        )
    if not (MIN_SIDE_PX <= master_px <= MAX_SIDE_PX):
        raise OffsetError(f"master_px={master_px} liegt außerhalb [{MIN_SIDE_PX}, {MAX_SIDE_PX}]")
    if not isinstance(seed, int) or isinstance(seed, bool):
        raise OffsetError(f"seed muss int sein, war {type(seed).__name__}")


# --- Resampling --------------------------------------------------------


def _round_to_multiple(value: float, base: int) -> int:
    """Rundet ``value`` auf das nächste ganzzahlige Vielfache von ``base``."""
    return int(round(value / base)) * base


def _clamp(value: int, lo: int, hi: int) -> int:
    """Klassischer ``min(hi, max(lo, value))``-Clamp."""
    return max(lo, min(hi, value))


def _compute_target_size(h_src: int, w_src: int, *, master_px: int) -> tuple[int, int]:
    """Berechnet ``(target_h, target_w)`` für das Resampling.

    Algorithmus:

    1. Aspekt = ``max(h, w) / min(h, w)`` — immer ``>= 1``.
    2. Wenn Aspekt > ``MAX_ASPECT`` (6:1): hart ablehnen mit
       :class:`OffsetError`.
    3. Ziel-Auflösung **fix** auf ``(MIN_SIDE_PX, MIN_SIDE_PX) = (512, 512)``
       — das Carve/LaMa-Onnx-Modell akzeptiert keine anderen Werte.
       ``master_px`` wird nur noch zur Konstanten-Validierung in
       :func:`_validate_hyperparams` verwendet, das Ergebnis hängt nicht
       mehr davon ab.

    Konsequenz: Aspekt-erhaltendes Resampling entfällt — ein 1:6-Brett-Sample wird auf 512×512
    quadratisch gestaucht.
    """
    long_side = max(h_src, w_src)
    short_side = min(h_src, w_src)
    aspect_long_short = long_side / short_side
    if aspect_long_short > MAX_ASPECT:
        raise OffsetError(
            f"Sample-Aspekt zu extrem "
            f"(max(w/h, h/w) = {aspect_long_short:.2f} > {MAX_ASPECT}). "
            f"Bitte croppen oder splitten, dann erneut versuchen."
        )

    # Hart 512×512. ``master_px`` ist Aufrufer-Vertrag, aber das Modell akzeptiert nur den
    # einen Wert.
    _ = master_px
    return MIN_SIDE_PX, MIN_SIDE_PX


def _resize_to_target(sample: np.ndarray, *, target_h: int, target_w: int) -> np.ndarray:
    """Resamplet das Sample auf die Ziel-Auflösung.

    Interpolationswahl analog :func:`backend.utils.image_io.resize_for_preview`:
    ``cv2.INTER_AREA`` beim Downscale, ``cv2.INTER_LANCZOS4`` beim
    Upscale. No-Op-Pfad bei exakter Übereinstimmung gibt eine echte
    Kopie zurück (kein cv2-Round-Trip).
    """
    src_h, src_w = sample.shape[:2]
    if src_h == target_h and src_w == target_w:
        return sample.copy()
    scale = (target_h * target_w) / (src_h * src_w)
    interp = cv2.INTER_AREA if scale < 1.0 else cv2.INTER_LANCZOS4
    return cv2.resize(sample, (target_w, target_h), interpolation=interp)


# --- Externe Seam-Maske -------------------------------------


def _validate_seam_mask(
    seam_mask: np.ndarray,
    *,
    expected_shape: tuple[int, int] | None = (MIN_SIDE_PX, MIN_SIDE_PX),
) -> None:
    """Validiert eine extern eingereichte Naht-Maske.

    Vertragsdetails:

    * :class:`numpy.ndarray` Pflicht.
    * ``ndim == 2`` — Graustufen, keine RGB-Maske.
    * ``dtype == np.uint8`` — analog ``fill_with_lama``-Vertrag.
    * Shape-Prüfung hängt von ``expected_shape`` ab:

      - ``expected_shape == (H, W)`` (Default): die Maske muss exakt diese Form haben. ``(512,
        512)`` entspricht dem Carve/LaMa-Onnx-Input.
      - ``expected_shape is None``: die Maske darf eine beliebige Komposition aus 512x512-Tiles
        sein — beide Achsen Vielfache von ``MIN_SIDE_PX``, ``min(H, W) >= MIN_SIDE_PX`` und
        ``max(H, W) <= 4096``. Die Tile-Wise-LaMa-Logik in
        :func:`backend.core.lama_canvas.fill_canvas_with_lama` zerlegt die Maske dann selbst in
        512x512-Crops.

    Werte-Validierung (Schwellwert bei 128) lebt in
    :func:`_binarize_seam_mask` und läuft erst danach — Shape/dtype-
    Fehler kommen früher und mit klarerem Hinweis.

    :raises OffsetError: bei Verletzung eines der Verträge.
    """
    if not isinstance(seam_mask, np.ndarray):
        raise OffsetError(f"seam_mask muss numpy.ndarray sein, war {type(seam_mask).__name__}")
    if seam_mask.ndim != 2:
        raise OffsetError(f"seam_mask muss Shape (H, W) (Graustufen) haben, war {seam_mask.shape}")
    if seam_mask.dtype != np.uint8:
        raise OffsetError(f"seam_mask muss dtype uint8 haben, war {seam_mask.dtype}")

    if expected_shape is not None:
        if seam_mask.shape != expected_shape:
            raise OffsetError(
                f"seam_mask muss Shape {expected_shape} haben "
                f"(Master-Auflösung des Carve/LaMa-Modells), war {seam_mask.shape}"
            )
        return

    # Composer-Pfad (Option-A): Vielfaches-von-MIN_SIDE_PX, <= 4096.
    h, w = seam_mask.shape
    if h % MIN_SIDE_PX != 0 or w % MIN_SIDE_PX != 0:
        raise OffsetError(
            f"seam_mask-Shape ({h}, {w}) muss in beiden Achsen Vielfaches "
            f"von {MIN_SIDE_PX} sein (Composer-Pfad)."
        )
    if h < MIN_SIDE_PX or w < MIN_SIDE_PX:
        raise OffsetError(
            f"seam_mask-Shape ({h}, {w}) ist kleiner als die LaMa-Tile-Größe "
            f"({MIN_SIDE_PX}x{MIN_SIDE_PX})."
        )
    if h > 4096 or w > 4096:
        raise OffsetError(
            f"seam_mask-Shape ({h}, {w}) überschreitet das Composer-Limit "
            f"(8x{MIN_SIDE_PX} = 4096 px je Achse)."
        )


def _binarize_seam_mask(seam_mask: np.ndarray) -> np.ndarray:
    """Binarisiert eine extern eingereichte Naht-Maske.

    Schwellwert **128**: Werte ``>= 128`` → ``255`` (füllen), Werte ``< 128`` → ``0`` (behalten).
    Stille Konvertierung, keine Warning — LaMa macht intern dasselbe, und Anti-Aliasing-PNGs aus
    dem Composer sollen ohne Lärm durchgehen.

    Nach der Schwelle: wenn **kein** Pixel zum Füllen übrig bleibt
    (``binarized.sum() == 0``), wird :class:`OffsetError` geworfen —
    LaMa auf einer No-Op-Maske würde stumm das Original zurückgeben,
    was den Aufrufer verwirrt.

    :returns: ``uint8``-Array gleicher Shape mit Werten ausschließlich in
        ``{0, 255}``.
    :raises OffsetError: wenn die Maske nach Schwellwert leer ist.
    """
    binarized = np.where(seam_mask >= 128, 255, 0).astype(np.uint8)
    if int(binarized.sum()) == 0:
        raise OffsetError("seam_mask ist nach Schwellwert 128 leer — kein Pixel zum Füllen.")
    return binarized


# --- Orchestrator -------------------------------------------------


def generate_seamless_tile(
    sample: np.ndarray,
    source_cm: tuple[float, float],
    *,
    pipeline: LamaSession,
    seed: int,
    seam_width_pct: float = DEFAULT_SEAM_WIDTH_PCT,
    seam_width_px: tuple[int, int] | None = None,
    master_px: int = DEFAULT_MASTER_PX,
    seam_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Erzeugt eine nahtlose Master-Kachel via Offset + LaMa-Inpainting.

    Vorgehen:

    1. Sample-, ``source_cm``- und Hyperparameter-Validierung.
    2. Resampling auf Master-Auflösung: Vielfaches von 64, Längsseite in ``[MIN_SIDE_PX,
       MAX_SIDE_PX]``, Aspekt-Cap 6:1.
    3. :func:`apply_offset` — zyklische Halbbild-Verschiebung.
    4. :func:`compute_offset_mask` — Naht-Kreuz-Maske im offset-Rahmen.
    5. :func:`backend.core.lama_filler.fill_with_lama` mit Tile-Strategie.
    6. :func:`undo_offset` — Output im natürlichen Sample-Rahmen.

    Pixel-Identität: Pixel **außerhalb** des un-offset-Naht-Kreuzes (d. h. im inneren Bildbereich
    des Outputs) sind bit-identisch zum resampleten Sample. Test-Property:

    .. code-block:: python

        mask_offset = compute_offset_mask(resampled.shape[:2])
        mask_edge   = undo_offset(mask_offset)
        assert np.array_equal(
            resampled[mask_edge == 0],
            output[mask_edge == 0],
        )

    :param sample: ``uint8``-Array ``(H, W, 3)`` RGB.
    :param source_cm: physische Sample-Größe ``(width_cm, height_cm)``.
        Wird im Algorithmus aktuell nicht verwendet, bleibt aber in der Signatur für
        API-Stabilität.
    :param pipeline: :class:`backend.core.lama_filler.LamaSession`- konformer Handle, vom Aufrufer
        (CLI / Tests) injiziert. :param seed: Integer-Seed. V1.5 nutzt LaMa deterministisch — der
        Seed ist Pflicht in der Signatur, aktuell aber ohne Wirkung auf die Pipeline-Inferenz.
        :param seam_width_pct: Naht-Breite. Default 8%. Wertebereich ``[MIN_SEAM_WIDTH_PCT,
        MAX_SEAM_WIDTH_PCT]``. Wird **ignoriert**, wenn ``seam_mask`` oder ``seam_width_px``
        gesetzt ist. :param seam_width_px: optionales Pixel-Override ``(sw_y, sw_x)`` für die
        Naht-Breite pro Achse (Composer). Wenn gesetzt, überschreibt ``seam_width_pct``. Wird
        ignoriert, wenn ``seam_mask`` gesetzt ist (externe Maske bringt eigene Geometrie). :param
        master_px: Master-Längsseite in Pixeln. Default 512. Wertebereich ``[MIN_SIDE_PX,
        MAX_SIDE_PX]``. :param seam_mask: optionale externe Binärmaske ``(512, 512)`` mit
        ``uint8``-Werten. ``255`` (bzw. ``>= 128`` nach Schwelle) markiert zu füllende Pixel, ``0``
        markiert zu erhaltende Pixel. Wenn gesetzt, wird die Offset-Mechanik **bypasst** — die
        Pipeline läuft als ``fill_with_lama(resized, binarize(seam_mask), pipeline)``,
        ``seam_width_pct`` wird ignoriert. Die Semantik (externe Maske ist im natürlichen
        Sample-Rahmen) erlaubt dem V2-Composer, Grid-Geometrie einzureichen, ohne dass die
        Offset-Logik die Maske verzerrt. :returns: Master-Kachel als ``uint8``-Array ``(target_h,
        target_w, 3)`` im natürlichen Sample-Rahmen (un-offset). :raises OffsetError: bei
        Verletzung der Eingabe-/Hyperparameter-Verträge (Shape/dtype, Aspekt, Seam-Range,
        Pixel-Range, ``seam_mask``-Shape/dtype, leere Maske nach Schwellwert).
    """
    _validate_sample(sample)
    _validate_source_cm(source_cm)
    _validate_hyperparams(
        seam_width_pct=seam_width_pct,
        master_px=master_px,
        seed=seed,
        seam_width_px=seam_width_px,
    )
    if seam_mask is not None:
        _validate_seam_mask(seam_mask)

    src_h, src_w = sample.shape[:2]
    target_h, target_w = _compute_target_size(src_h, src_w, master_px=master_px)
    resized = _resize_to_target(sample, target_h=target_h, target_w=target_w)

    if seam_mask is None:
        # Default-Pfad.
        offset_image = apply_offset(resized)
        mask = compute_offset_mask(
            offset_image.shape[:2],
            seam_width_pct=seam_width_pct,
            seam_width_px=seam_width_px,
        )
        filled = fill_with_lama(offset_image, mask, pipeline=pipeline)
        return undo_offset(filled)

    # Externe Maske, kein Offset-Roundtrip.
    if seam_width_pct != DEFAULT_SEAM_WIDTH_PCT or seam_width_px is not None:
        logger.debug(
            "seam_width_pct=%s / seam_width_px=%s ignoriert, weil seam_mask "
            "gesetzt ist (externe Maske definiert ihre Geometrie selbst).",
            seam_width_pct,
            seam_width_px,
        )
    binarized = _binarize_seam_mask(seam_mask)
    return fill_with_lama(resized, binarized, pipeline=pipeline)
