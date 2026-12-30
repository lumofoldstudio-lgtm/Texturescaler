"""Image-Quilting-Kern (Efros & Freeman 2001).

Pure Pipeline-Funktionen ohne File-IO, FastAPI- oder Logger-Abhängigkeiten.
Erzeugt aus einer kleinen Sample-Textur ein nahtloses Ziel-Bild beliebiger
Größe — deterministisch über einen Seed.

Stand:

* :class:`QuiltError` — Fehlerklasse für Algorithmus-Fehler.
* :func:`seed_for_tile` — plattformstabile, deterministische Seed-Ableitung pro Tile-Position.
  Voraussetzung für den Tile-Mode.
* :func:`default_patch_px` — Default-Patch-Größe in Pixeln aus DPI.
* :func:`default_overlap_px` — Default-Überlappung als ``patch_px // 4``.
* :func:`compute_n_rows` — Anzahl Patch-Reihen für ein Ziel; Public, damit die CLI ihre tqdm-Bar
  mit ``total=n_rows`` initialisieren kann, ohne die Step-Math zu duplizieren.
* :func:`_compute_l2_overlap` / :func:`_select_patch` — private Helfer für die L2-basierte
  Patch-Auswahl mit Tolerance-Sampling.
* :class:`PatchMatcher` — bit-identische, schnellere Variante der
  Distance-Map für viele Patches aus derselben Quelle.
* :func:`_min_cut_vertical` / :func:`_min_cut_horizontal` —
  Dynamische Programme für den minimalen Schnitt in der Überlappungs-
  Region. An Ecken werden beide Cuts per logischem AND kombiniert
  (Konvention: konservativer Schnitt, alte Pixel dominieren in der Ecke).
* :func:`_apply_min_cut` — wendet die Min-Cut-Maske an und kopiert nur
  jene Patch-Pixel ins Canvas, in denen der neue Patch „gewinnt".
* :func:`quilt` — End-to-End-Pipeline mit Min-Cut-Übergängen.
"""

from __future__ import annotations

import math
import os
import threading
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from typing import Literal, NamedTuple

import cv2
import numpy as np

from backend.core import OperationCancelledError

CM_PER_INCH = 2.54
"""Konstante für die Patch-cm→px-Umrechnung (konsistent zu ``backend.utils.units``)."""

DEFAULT_PATCH_CM = 6.0
"""Default-Patch-Kantenlänge in Zentimetern (trifft typische Stein-/Marmor-Skala)."""

DEFAULT_OVERLAP_DIVISOR = 4
"""Default-Heuristik: ``overlap_px = patch_px // DEFAULT_OVERLAP_DIVISOR``.

Wert lebt hier statt in :mod:`backend.cli.defaults`, weil die Heuristik algorithmisch ist
(Überlappung skaliert mit Patch-Größe, nicht mit User-Settings).
"""


class QuiltError(Exception):
    """Algorithmus-Fehler im Quilting-Kern (z. B. ``patch_px > Source-Größe``)."""


def seed_for_tile(seed: int, tile_x: int, tile_y: int) -> int:
    """Leite einen plattformstabilen Tile-Seed aus Basis-Seed und Position ab.

    Verwendet :class:`numpy.random.SeedSequence` mit ``spawn_key`` — NumPy-garantiert stabil über
    Plattformen, NumPy-Versionen und Prozesse. Wird auch im Single-Tile-Pfad (``tile_x = tile_y =
    0``) aufgerufen, damit der Tile-Mode bestehende Goldens nicht bricht.

    Args:
        seed: Basis-Seed, vom Aufrufer (CLI/API) durchgereicht.
        tile_x: x-Index des Tiles im Tile-Mode (0 im Single-Tile-Pfad).
        tile_y: y-Index des Tiles im Tile-Mode (0 im Single-Tile-Pfad).

    Returns:
        Ein 32-Bit-Integer, geeignet als Eingabe für
        :func:`numpy.random.default_rng`.
    """
    ss = np.random.SeedSequence(entropy=seed, spawn_key=(tile_x, tile_y))
    return int(ss.generate_state(1, dtype=np.uint32)[0])


def default_patch_px(dpi: int, *, patch_cm: float = DEFAULT_PATCH_CM) -> int:
    """Default-Patch-Kantenlänge in Pixeln für eine gegebene Ziel-DPI.

    Hält die Patch-Größe in Zentimetern fixiert (Default: 6 cm) und rechnet
    sie pro Aufruf in Pixel um. Konsistent zur Rundungs-Strategie aus
    :func:`backend.utils.units.cm_to_px` (``round(cm * dpi / 2.54)``).

    Aufrufer entscheidet, ob er diese Heuristik nutzt oder einen User-Wert durchreicht.
    :func:`quilt` selbst kennt keine cm-Welt und bekommt ``patch_px`` als Pflicht-Parameter.

    Args:
        dpi: Ziel-Auflösung des Outputs in dots per inch (> 0).
        patch_cm: Patch-Kantenlänge in Zentimetern (> 0).

    Returns:
        Patch-Kantenlänge in Pixeln, gerundet.

    Raises:
        ValueError: ``dpi <= 0`` oder ``patch_cm <= 0``.
    """
    if dpi <= 0:
        raise ValueError(f"dpi muss > 0 sein, war {dpi}")
    if patch_cm <= 0:
        raise ValueError(f"patch_cm muss > 0 sein, war {patch_cm}")
    return round(patch_cm * dpi / CM_PER_INCH)


def default_overlap_px(patch_px: int) -> int:
    """Default-Überlappungs-Breite in Pixeln aus der Patch-Kantenlänge.

    Hält ``overlap_px = patch_px // DEFAULT_OVERLAP_DIVISOR``, garantiert aber
    mindestens 1 Pixel — sonst wäre :func:`quilt` für sehr kleine Patches
    nicht aufrufbar (``overlap_px > 0`` ist Constraint). Gibt ``patch_px=4`` →
    ``1``, ``patch_px=128`` → ``32``, ``patch_px=600`` → ``150``.

    Args:
        patch_px: Patch-Kantenlänge in Pixeln (> 0).

    Returns:
        Überlappungs-Breite in Pixeln, ``>= 1``.

    Raises:
        ValueError: ``patch_px <= 0``.
    """
    if patch_px <= 0:
        raise ValueError(f"patch_px muss > 0 sein, war {patch_px}")
    return max(1, patch_px // DEFAULT_OVERLAP_DIVISOR)


class QuiltEstimate(NamedTuple):
    """Umfang eines :func:`quilt`-Laufs, berechnet ohne etwas anzulegen."""

    n_patches: int
    canvas_px: int
    """Pixel des Canvas inklusive Überstand der letzten Reihe und Spalte."""


def estimate_quilt(target_px: tuple[int, int], patch_px: int, overlap_px: int) -> QuiltEstimate:
    """Schätzt Patch-Anzahl und Canvas-Größe für ``target_px`` ``(H, W)``.

    Für ungültige Geometrie (``patch_px <= overlap_px``) zählt der kleinste
    Schritt von 1 px; die eigentliche Fehlermeldung kommt aus :func:`quilt`.
    """
    step = max(1, patch_px - overlap_px)
    counts = [max(1, math.ceil((side - patch_px) / step) + 1) for side in target_px]
    height, width = ((count - 1) * step + patch_px for count in counts)
    return QuiltEstimate(n_patches=counts[0] * counts[1], canvas_px=height * width)


def compute_n_rows(target_px: tuple[int, int], patch_px: int, overlap_px: int) -> int:
    """Anzahl Patch-Reihen, die :func:`quilt` für ``target_px`` plant.

    Spiegelt 1:1 die Logik aus :func:`quilt` (``step = patch_px - overlap_px``, Aufrundung auf
    vollständige Patches, Mindestens 1 Reihe). Public, damit die CLI den tqdm-Progress-Bar mit
    ``total=n_rows`` initialisieren kann, ohne die Berechnung doppelt zu pflegen — Drift zwischen
    CLI-Bar und tatsächlichem Reihen-Lauf wäre sonst leicht zu übersehen.

    Args:
        target_px: Ziel-Größe als ``(height_px, width_px)`` (analog zu
            :func:`quilt`).
        patch_px: Patch-Kantenlänge in Pixeln (> ``overlap_px``).
        overlap_px: Überlappungs-Breite in Pixeln (> 0).

    Returns:
        Anzahl Patch-Reihen, ``>= 1``.

    Raises:
        QuiltError: Constraints aus :func:`quilt` verletzt (``target_px`` nicht
            positiv, ``overlap_px <= 0``, ``patch_px <= overlap_px``).
    """
    target_h, _ = target_px
    if target_h <= 0:
        raise QuiltError(f"target_px muss positive Höhe haben, war {target_px}")
    if overlap_px <= 0:
        raise QuiltError(f"overlap_px muss > 0 sein, war {overlap_px}")
    if patch_px <= overlap_px:
        raise QuiltError(
            f"patch_px muss > overlap_px sein, war patch_px={patch_px}, overlap_px={overlap_px}"
        )
    step = patch_px - overlap_px
    return max(1, math.ceil((target_h - patch_px) / step) + 1)


def _compute_l2_overlap(
    source: np.ndarray,
    ref: np.ndarray,
    mask: np.ndarray,
) -> np.ndarray:
    """Berechne eine L2-Distance-Map zwischen ``ref`` und allen Patch-Positionen in ``source``.

    Wrappt :func:`cv2.matchTemplate` mit ``TM_SQDIFF`` und einer Maske, die
    den nicht-überlappenden Teil von ``ref`` ausblendet. Ergebnis ist die
    Summe der quadrierten Differenzen über die Maskenpixel — Pixel mit
    ``mask == 0`` tragen nichts bei.

    Args:
        source: Sample-Textur, ``uint8`` mit Shape ``(H, W, 3)``.
        ref: Patch-Schablone, ``uint8`` mit Shape ``(patch_px, patch_px, 3)``.
            Gültige Pixel stehen nur dort, wo ``mask`` nicht 0 ist; der Rest
            darf beliebig sein.
        mask: Single-Channel-Maske, ``uint8`` mit Shape ``(patch_px, patch_px)``.
            ``1`` markiert die Überlappungs-Region (z. B. linker Streifen,
            oberer Streifen, oder beides bei Eck-Patches), ``0`` den Rest.

    Returns:
        ``float32``-Array mit Shape ``(H - patch_px + 1, W - patch_px + 1)``;
        Eintrag ``[y, x]`` ist die maskierte L2-Distanz, wenn die Patch-
        Schablone an der Quellposition ``(y, x)`` (oben-links) angesetzt wird.
    """
    return cv2.matchTemplate(source, ref, cv2.TM_SQDIFF, mask=mask)


def _search_threads() -> int:
    return min(8, max(1, (os.cpu_count() or 1) - 1))


_search_pool = ThreadPoolExecutor(max_workers=_search_threads(), thread_name_prefix="patch-search")
"""Gemeinsam für alle Läufe, damit parallele Jobs nicht mehr Threads als Kerne starten."""


def _dft_axis(template: int, positions: int) -> tuple[int, int]:
    """Blocklänge und FFT-Länge einer Achse, wie ``cv2.matchTemplate`` sie wählt."""
    block = min(max(round(template * 4.5), 256 - template + 1), positions)
    size = max(cv2.getOptimalDFTSize(block + template - 1), 2)
    return min(size - template + 1, positions), size


def estimate_search_bytes(source_shape: tuple[int, int], patch_px: int) -> int:
    """Speicherspitze der Patch-Suche in einer ``(H, W)``-Quelle, ohne sie anzulegen.

    Zu den FFT-Puffern (je Thread einer, dazu drei für den Patch) kommen je
    Quellpixel die Quelle selbst, Kanal-Ergebnisse, Masken-Terme und Suchkarte.
    """
    positions = [max(1, side - patch_px + 1) for side in source_shape]
    (block_h, dft_h), (block_w, dft_w) = (_dft_axis(patch_px, count) for count in positions)
    parts = 3 * math.ceil(positions[0] / block_h) * math.ceil(positions[1] / block_w)
    buffers = min(parts, _search_threads()) + 3
    return buffers * dft_h * dft_w * 8 + source_shape[0] * source_shape[1] * 35


class _BlockCorrelator:
    """Korrelation vieler gleich großer Patches mit einer Quelle.

    Bildet den FFT-Weg von ``cv2.matchTemplate(..., TM_CCORR)`` nach: gleiche
    Blöcke, gleiche FFT-Größen, gleiche Summenfolge der Kanäle, ``float64``.
    Das Ergebnis ist dadurch bit-gleich. Schneller ist es, weil die Blöcke
    parallel laufen. Die transformierte Quelle aufzuheben brachte nur rund
    10 %, kostete aber mehr als doppelt so viel Speicher.
    """

    def __init__(self, source: np.ndarray, template_shape: tuple[int, int]) -> None:
        self.template_shape = template_shape
        self._source = source
        t_h, t_w = template_shape
        self._rows, self._cols = source.shape[0] - t_h + 1, source.shape[1] - t_w + 1
        self._block_h, dft_h = _dft_axis(t_h, self._rows)
        self._block_w, dft_w = _dft_axis(t_w, self._cols)
        self._dft_shape = (dft_h, dft_w)
        self._buffers: list[np.ndarray] = []
        self._blocks = [
            (y, x)
            for y in range(0, self._rows, self._block_h)
            for x in range(0, self._cols, self._block_w)
        ]
        self._parts = [(y, x, channel) for y, x in self._blocks for channel in range(3)]

    def _take_buffer(self) -> np.ndarray:
        """Gebrauchter oder neuer FFT-Puffer; neue Speicherseiten sind hier teuer."""
        try:
            return self._buffers.pop()
        except IndexError:
            return np.empty(self._dft_shape, dtype=np.float64)

    def _forward(self, values: np.ndarray, *, squared: bool = False) -> np.ndarray:
        padded = self._take_buffer()
        padded.fill(0.0)
        region = padded[: values.shape[0], : values.shape[1]]
        region[:] = values
        if squared:
            region *= region
        return cv2.dft(padded, dst=padded, nonzeroRows=values.shape[0])

    def _source_spectrum(self, part: tuple[int, int, int], *, squared: bool = False) -> np.ndarray:
        y, x, channel = part
        bottom = y + self._block_h + self.template_shape[0] - 1
        right = x + self._block_w + self.template_shape[1] - 1
        return self._forward(self._source[y:bottom, x:right, channel], squared=squared)

    def correlate(self, template: np.ndarray, *, squared: bool = False) -> np.ndarray:
        """``matchTemplate(source, template, TM_CCORR)``, mit ``squared`` für ``source²``."""
        channels = [template[:, :, channel] for channel in range(3)]
        template_spectra = list(_search_pool.map(self._forward, channels))

        def correlate_block(part: tuple[int, int, int]) -> np.ndarray:
            y, x, channel = part
            height = min(self._block_h, self._rows - y)
            width = min(self._block_w, self._cols - x)
            work = self._source_spectrum(part, squared=squared)
            cv2.mulSpectrums(work, template_spectra[channel], 0, c=work, conjB=True)
            cv2.dft(work, dst=work, flags=cv2.DFT_INVERSE | cv2.DFT_SCALE, nonzeroRows=height)
            values = work[:height, :width].astype(np.float32)
            self._buffers.append(work)
            return values

        planes = _search_pool.map(correlate_block, self._parts)
        result = np.empty((self._rows, self._cols), dtype=np.float32)
        for y, x in self._blocks:
            total = next(planes)
            total = cv2.add(total, next(planes), dst=total)
            total = cv2.add(total, next(planes), dst=total)
            result[y : y + total.shape[0], x : x + total.shape[1]] = total
        self._buffers.extend(template_spectra)
        return result


class PatchMatcher:
    """Bit-identische, deutlich schnellere Variante von :func:`_compute_l2_overlap`.

    ``cv2.matchTemplate`` zerlegt ``Σ M·(I - T)²`` intern in
    ``Σ M·I² - 2·Σ I·(M·T) + Σ (M·T)²`` und rechnet alles bei jedem Aufruf neu.
    Der erste Term hängt nur von Quelle und Maske ab und wird hier pro Maske
    einmal berechnet; ein Lauf nutzt höchstens eine Handvoll. Die
    Korrelationen übernimmt :class:`_BlockCorrelator`.

    Dass jedes Bit gleich bleibt, prüft ``test_quilting_matcher.py`` gegen
    :func:`_compute_l2_overlap`. Der Test schlägt an, falls ein neues OpenCV
    intern anders rechnet. Eine Instanz gehört zu genau einer Quelle und einem
    Lauf; die Quelle darf sich währenddessen nicht ändern.
    """

    def __init__(self, source: np.ndarray) -> None:
        self._source = source
        self._terms: dict[tuple[tuple[int, ...], bytes], tuple[np.ndarray, np.ndarray]] = {}
        self._correlator: _BlockCorrelator | None = None

    def _mask_terms(
        self, mask: np.ndarray, correlator: _BlockCorrelator
    ) -> tuple[np.ndarray, np.ndarray]:
        key = (mask.shape, mask.tobytes())
        cached = self._terms.get(key)
        if cached is None:
            weights = cv2.merge([(mask > 0).astype(np.float32)] * 3)
            cached = (weights, correlator.correlate(weights, squared=True))
            self._terms[key] = cached
        return cached

    def distances(self, ref: np.ndarray, mask: np.ndarray) -> np.ndarray:
        """Distance-Map wie :func:`_compute_l2_overlap` für die Quelle der Instanz."""
        shape = (ref.shape[0], ref.shape[1])
        correlator = self._correlator
        if correlator is None or correlator.template_shape != shape:
            correlator = _BlockCorrelator(self._source, shape)
            self._correlator = correlator
        weights, energy = self._mask_terms(mask, correlator)
        weighted_ref = ref.astype(np.float32) * weights
        cross = correlator.correlate(weighted_ref)
        ref_energy = cv2.norm(weighted_ref, cv2.NORM_L2SQR)
        return cv2.addWeighted(cross, -2.0, energy, 1.0, ref_energy, dst=cross)


def _select_patch(
    distances: np.ndarray,
    num_candidates: int,
    tolerance: float,
    rng: np.random.Generator,
) -> tuple[int, int]:
    """Wähle deterministisch eine Patch-Position aus einer Distance-Map.

    Tolerance-basiertes Sampling nach Efros & Freeman: alle Positionen mit
    ``distances <= (1 + tolerance) * min_d`` sind akzeptabel. Übersteigt die
    akzeptable Menge ``num_candidates``, werden die ``num_candidates``
    distanz-niedrigsten Positionen behalten (Stable-Sort, Tiebreak nach
    Raster-Reihenfolge — schützt vor Speicher-Blow-up und garantiert
    Determinismus auch bei Distanz-Gleichständen). Aus der Restmenge zieht
    ``rng`` uniform.

    Args:
        distances: Distance-Map aus :func:`_compute_l2_overlap`, beliebige
            2-D-Shape, beliebiger Float-Typ. Muss mindestens ein Element
            haben.
        num_candidates: Hard-Cap auf die akzeptable Menge (≥ 1).
        tolerance: Relative Distanz-Toleranz (≥ 0).
        rng: Vom Aufrufer durchgereichter NumPy-Generator —
            **niemals** über ``np.random`` gehen, sonst bricht Determinismus.

    Returns:
        Position ``(y, x)`` in der Distance-Map.
    """
    flat = distances.ravel()
    min_d = float(flat.min())
    # ``cv2.matchTemplate`` mit ``TM_SQDIFF`` + Maske kann auf praktisch
    # identischen Patches schwach-negative Werte zurückgeben (SIMD-Round-off
    # in der ``Σ(diff²·mask)``-Akkumulation). Mathematisch sind das Nullen.
    # ``max(min_d, 0)`` stellt sicher, dass das Tolerance-Fenster diese
    # Positionen einschließt — sonst wäre ``threshold = (1+τ)·(-ε)`` *unter*
    # ``min_d`` und accept_idx leer.
    threshold = (1.0 + tolerance) * max(min_d, 0.0)
    accept_idx = np.flatnonzero(flat <= threshold)
    if accept_idx.size > num_candidates:
        # Erst per Partition auf die k kleinsten Werte (plus Gleichstände an
        # der Grenze) eindampfen, dann nur diesen Rest stabil sortieren. Die
        # Auswahl samt Reihenfolge ist identisch zum Voll-Sort — nur günstiger,
        # wenn auf homogenen Quellen fast jede Position akzeptabel ist.
        values = flat[accept_idx]
        kth = np.partition(values, num_candidates - 1)[num_candidates - 1]
        near = np.flatnonzero(values <= kth)
        order = np.argsort(values[near], kind="stable")[:num_candidates]
        accept_idx = accept_idx[near[order]]
    chosen = int(rng.choice(accept_idx))
    y, x = divmod(chosen, distances.shape[1])
    return y, x


def _min_cut_vertical(error: np.ndarray) -> np.ndarray:
    """Berechne einen vertikalen Min-Cost-Cut durch ``error`` (Efros & Freeman, Sec. 2.1).

    DP von oben nach unten: ``E[r, c] = error[r, c] + min(E[r-1, c-1],
    E[r-1, c], E[r-1, c+1])``. Backtrack vom ``argmin(E[-1])`` aufwärts;
    ``np.argmin`` ist stabil (Tiebreak nach niedrigstem Index), damit der
    Cut bei konstanten Fehler-Surfaces deterministisch in Spalte 0 liegt.

    Args:
        error: ``(H, W)`` Float-Array mit den summierten Quadrat-Fehlern
            zwischen alter Region und neuer Patch-Region — typischerweise
            der **linke** Überlappungs-Streifen (``W = overlap_px``).
            Mindestens ``H >= 1`` und ``W >= 1`` (vom Aufrufer garantiert).

    Returns:
        ``(H, W)`` Bool-Maske: ``True`` wo der **neue Patch gewinnt**
        (rechts vom Cut, inkl. Cut-Spalte), ``False`` wo der alte Pixel
        bleibt.
    """
    h, w = error.shape
    # float64 vermeidet float32-Genauigkeitsverlust bei großen Quadrat-Summen
    # (bei 60 cm × 60 cm @ 300 dpi und uint8-Diff² kann ein Streifen jenseits
    # 2³² addieren — wir wollen das DP unabhängig von Sample-Skala halten).
    e = error.astype(np.float64)
    cum = np.empty_like(e)
    cum[0] = e[0]
    for r in range(1, h):
        prev = cum[r - 1]
        left = np.empty(w, dtype=np.float64)
        left[0] = np.inf
        left[1:] = prev[:-1]
        right = np.empty(w, dtype=np.float64)
        right[-1] = np.inf
        right[:-1] = prev[1:]
        cum[r] = e[r] + np.minimum(np.minimum(left, prev), right)

    seam = np.empty(h, dtype=np.int64)
    seam[h - 1] = int(np.argmin(cum[h - 1]))
    for r in range(h - 2, -1, -1):
        c = int(seam[r + 1])
        lo = max(0, c - 1)
        hi = min(w, c + 2)
        seam[r] = lo + int(np.argmin(cum[r, lo:hi]))

    cols = np.arange(w)
    return cols[None, :] >= seam[:, None]


def _min_cut_horizontal(error: np.ndarray) -> np.ndarray:
    """Berechne einen horizontalen Min-Cost-Cut durch ``error`` — Transposed-Wrapper.

    Verwendet :func:`_min_cut_vertical` auf der Transponierten und dreht das
    Ergebnis zurück. Semantik: der Cut läuft links→rechts, eine Zeile pro
    Spalte.

    Args:
        error: ``(H, W)`` Float-Array — typischerweise der **obere**
            Überlappungs-Streifen (``H = overlap_px``).

    Returns:
        ``(H, W)`` Bool-Maske: ``True`` wo der neue Patch gewinnt (unter dem
        Cut, inkl. Cut-Zeile).
    """
    return _min_cut_vertical(error.T).T


def _apply_min_cut(
    out: np.ndarray,
    patch: np.ndarray,
    y: int,
    x: int,
    overlap_px: int,
) -> None:
    """Setze ``patch`` per Min-Cut-Maske in ``out`` an Position ``(y, x)`` ein.

    Ablauf:

    1. Pixelweiser Quadrat-Fehler ``err = sum_c (region - patch)²`` über die
       gesamte Patch-Größe.
    2. Bei vorhandener linker Überlappung: vertikaler Cut über
       ``err[:, :overlap_px]``.
    3. Bei vorhandener oberer Überlappung: horizontaler Cut über
       ``err[:overlap_px, :]``.
    4. **Eck-Logik:** in der Top-Left-Ecke werden beide Masken per logischem AND kombiniert — der
       neue Patch gewinnt nur dort, wo *beide* Cuts ihn akzeptieren. Das produziert einen leicht
       konservativen Schnitt (alte Pixel dominieren in der Ecke), vermeidet aber den
       Doppelnaht-Effekt eines reinen OR.
    5. Patch-Pixel werden per :func:`numpy.copyto` mit ``where``-Maske
       ins Canvas kopiert; der Rest bleibt unverändert.

    Args:
        out: Mutable Canvas, ``uint8`` mit Shape ``(H, W, 3)``. Wird in-place
            modifiziert.
        patch: Quell-Patch, ``uint8`` mit Shape ``(patch_px, patch_px, 3)``.
        y: Ziel-Zeile in ``out`` (oben).
        x: Ziel-Spalte in ``out`` (links).
        overlap_px: Breite der Überlappungsregion. ``y == 0`` deaktiviert die
            obere Überlappung, ``x == 0`` die linke; bei ``y == 0 and x == 0``
            wird der Patch hart kopiert.
    """
    patch_px = patch.shape[0]
    has_left = x > 0
    has_top = y > 0

    if not has_left and not has_top:
        out[y : y + patch_px, x : x + patch_px] = patch
        return

    region = out[y : y + patch_px, x : x + patch_px]
    diff = region.astype(np.float32) - patch.astype(np.float32)
    err = np.einsum("ijk,ijk->ij", diff, diff)

    wins_new = np.ones((patch_px, patch_px), dtype=bool)
    if has_left:
        wins_new[:, :overlap_px] = _min_cut_vertical(err[:, :overlap_px])
    if has_top:
        # &= deckt drei Fälle in einem Rutsch ab:
        #   - Top-Strip non-corner: wins_new war True -> wird hmask
        #   - Ecke bei has_left: wins_new war vmask -> wird vmask AND hmask
        #   - Ecke ohne has_left: wins_new war True -> wird hmask
        wins_new[:overlap_px, :] &= _min_cut_horizontal(err[:overlap_px, :])

    np.copyto(
        out[y : y + patch_px, x : x + patch_px],
        patch,
        where=wins_new[..., None],
    )


def quilt(
    source: np.ndarray,
    target_px: tuple[int, int],
    *,
    patch_px: int,
    overlap_px: int,
    num_candidates: int = 50,
    tolerance: float = 0.1,
    seed: int = 0,
    min_cut_mode: Literal["exact"] = "exact",
    progress_callback: Callable[[int, int], None] | None = None,
    cancel_token: threading.Event | None = None,
) -> np.ndarray:
    """Erzeuge ein quasi-nahtloses Bild der Größe ``target_px`` aus ``source``.

    Implementiert den End-to-End-Pfad nach Efros & Freeman: Erster Patch zufällig aus der Quelle,
    weitere Patches per L2-Tolerance-Sampling über die Überlappungs-Region, Übergänge per
    Min-Cut-DP entlang der Überlappungs-Naht. Patches werden zeilenweise links→rechts, dann
    oben→unten platziert; eine interne Canvas absorbiert Step-Aufrundung, das Ergebnis wird auf
    ``target_px`` gecropped.

    Determinismus läuft ausschließlich über
    ``np.random.default_rng(seed_for_tile(seed, 0, 0))`` — derselbe RNG
    bedient sowohl die zufällige Erstpatch-Wahl als auch ``_select_patch``.

    Args:
        source: Sample-Textur als ``uint8``-RGB-Array, Shape ``(H, W, 3)``. target_px: Ziel-Größe
        als ``(height_px, width_px)``. patch_px: Kantenlänge eines Patches in Pixeln. Muss ``>
        overlap_px`` und ``<= min(source.shape[:2])`` sein. overlap_px: Überlappungs-Breite (> 0)
        zwischen benachbarten Patches. num_candidates: Hard-Cap auf die Kandidaten-Menge
        (Determinismus-/ Speicher-Schutz). tolerance: Distance-Toleranz für die Patch-Auswahl
        (``distances <= (1 + tolerance) * min_d``). seed: Basis-Seed für die deterministische
        Patch-Auswahl. min_cut_mode: Reservierter Schalter für künftige Min-Cut-Varianten; aktuell
        nur ``"exact"``. progress_callback: Optionaler Hook, der **nach** jeder fertig platzierten
        Patch-Reihe einmal als ``progress_callback(rows_done, n_rows)`` aufgerufen wird. ``None``
        (Default) deaktiviert den Hook komplett — Determinismus und bestehende Goldens bleiben
        bit-identisch, weil der Algorithmus selbst nichts tut. Erlaubt der CLI eine tqdm-Bar zu
        treiben, ohne dass Core eine UX-Library importieren muss; dieselbe Schnittstelle eignet
        sich später für FastAPI-WebSocket-Events und Tile-Mode-Resume. cancel_token: Optionales
        ``threading.Event`` für kooperativen Abbruch. Geprüft (a) am Anfang jeder Patch-Iteration —
        schützt die 1-s-Cancel-Latenz auch bei teuren ``_compute_l2_overlap`` +
        ``_select_patch``-Kombinationen (Sekunden-Bereich bei großen Sources) — und (b) nach dem
        ``progress_callback``-Aufruf am Reihen-Ende. ``None`` (Default) deaktiviert den Cancel-Pfad
        komplett, alte CLIs ändern sich nicht.

    Returns:
        Ein ``uint8``-RGB-Array mit Shape ``(target_px[0], target_px[1], 3)``.

    Raises:
        ValueError: ``source`` hat falsches dtype oder falsche Shape.
        QuiltError: Geometrie-Constraints verletzt (``target_px`` nicht
            positiv, ``overlap_px <= 0``, ``patch_px <= overlap_px`` oder
            ``patch_px`` größer als die Quelle).
        OperationCancelledError: ``cancel_token`` wurde während des Laufs
            gesetzt; der Abbruch erfolgt am nächsten Poll-Punkt (siehe
            Beschreibung von ``cancel_token``).
    """
    if source.dtype != np.uint8:
        raise ValueError(f"source.dtype muss np.uint8 sein, war {source.dtype}")
    if source.ndim != 3 or source.shape[2] != 3:
        raise ValueError(f"source muss Shape (H, W, 3) haben, war {source.shape}")

    target_h, target_w = target_px
    if target_h <= 0 or target_w <= 0:
        raise QuiltError(f"target_px muss positive Maße haben, war {target_px}")
    if overlap_px <= 0:
        raise QuiltError(f"overlap_px muss > 0 sein, war {overlap_px}")
    if patch_px <= overlap_px:
        raise QuiltError(
            f"patch_px muss > overlap_px sein, war patch_px={patch_px}, overlap_px={overlap_px}"
        )
    src_h, src_w = source.shape[:2]
    if patch_px > min(src_h, src_w):
        raise QuiltError(f"patch_px {patch_px} überschreitet Source-Maße {(src_h, src_w)}")

    step = patch_px - overlap_px
    n_rows = max(1, math.ceil((target_h - patch_px) / step) + 1)
    n_cols = max(1, math.ceil((target_w - patch_px) / step) + 1)
    canvas_h = (n_rows - 1) * step + patch_px
    canvas_w = (n_cols - 1) * step + patch_px
    canvas = np.zeros((canvas_h, canvas_w, 3), dtype=np.uint8)

    rng = np.random.default_rng(seed_for_tile(seed, 0, 0))
    y_max = src_h - patch_px
    x_max = src_w - patch_px
    matcher = PatchMatcher(source)

    for j in range(n_rows):
        for i in range(n_cols):
            if cancel_token is not None and cancel_token.is_set():
                raise OperationCancelledError(f"Quilting abgebrochen vor Patch (row={j}, col={i}).")
            cy = j * step
            cx = i * step
            if i == 0 and j == 0:
                sy = int(rng.integers(0, y_max + 1))
                sx = int(rng.integers(0, x_max + 1))
            else:
                ref = canvas[cy : cy + patch_px, cx : cx + patch_px].copy()
                mask = np.zeros((patch_px, patch_px), dtype=np.uint8)
                if i > 0:
                    mask[:, :overlap_px] = 1
                if j > 0:
                    mask[:overlap_px, :] = 1
                distances = matcher.distances(ref, mask)
                sy, sx = _select_patch(distances, num_candidates, tolerance, rng)
            patch = source[sy : sy + patch_px, sx : sx + patch_px]
            _apply_min_cut(canvas, patch, cy, cx, overlap_px)
        if progress_callback is not None:
            progress_callback(j + 1, n_rows)
        if cancel_token is not None and cancel_token.is_set():
            raise OperationCancelledError(f"Quilting abgebrochen nach Reihe {j + 1}/{n_rows}.")

    if (canvas_h, canvas_w) == (target_h, target_w):
        return canvas
    return canvas[:target_h, :target_w].copy()
