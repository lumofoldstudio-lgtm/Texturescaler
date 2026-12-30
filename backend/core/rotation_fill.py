"""Geteilter Image-Quilting-Eckenfüller in kanonischer Lage.

Pure-Function-Modul ohne File-IO, ohne FastAPI- oder Logger-Bezug — wie der Rest von
:mod:`backend.core`. Enthält die **geometrie-agnostische** Quilting-Maschinerie, die ursprünglich
in :mod:`backend.core.prep` entstand und in dieses geteilte Modul gehoben wurde, damit der
Per-Kachel-Void-Füller (:mod:`backend.core.tile_compose`) sie wiederverwenden kann, **ohne den
Min-Cut-DP-Code zu duplizieren**.

Kern-Idee: Eine Void-Maske liegt in **kanonischer Lage** vor (achsen-parallele
Keil-Bänder entlang der vier Kanten eines S0-Rechtecks, Void außen, gültige
Pixel innen). :func:`_quilt_fill_canonical` füllt die vier Kanten nacheinander
über gespiegelte/transponierte Views, indem es echte Patches aus einer scharfen
``source`` per L2-Match wählt und per Min-Cut (Efros & Freeman) verzahnt.

Beide Aufrufer präsentieren ihre je eigene Geometrie in dieser kanonischen
Form:

* :mod:`backend.core.prep` (``fill_mode='quilting'``) dreht die Rotations-Void-
  Maske um ``-Winkel`` in die gerade Lage zurück.
* :mod:`backend.core.tile_compose` dreht die generische Per-Zellen-Void-Maske (Zoom + Fein-Winkel)
  über die inverse Zell-Matrix zurück.

Die Maskenquelle ändert sich also, die Patch-Platzierungs-Primitiven bleiben identisch.
``prep.py`` re-exportiert die Symbole, damit dessen Bestands-Tests (Imports aus
``backend.core.prep``) unverändert grün bleiben — das Verhalten ist bit-identisch zur
Implementierung.

Schichten-Vertrag: Pure-NumPy/cv2, keine Pydantic-Modelle, kein File-IO, kein Logging.
Patch-Primitive (L2-Match, Min-Cut, Seed-Ableitung) kommen aus :mod:`backend.core.quilting`.
"""

from __future__ import annotations

from collections.abc import Callable

import cv2
import numpy as np

from backend.core.quilting import (
    PatchMatcher,
    _min_cut_horizontal,
    _min_cut_vertical,
    _select_patch,
    seed_for_tile,
)

#: Ziel-Patch-Kantenlänge (px) für den Quilting-Eckenfüller. Wert aus dem belegten
#: Diagnose-Prototyp: 256 px trägt auf den realen Marmoren
#: (min(H,W) >= 640) volle echte Adern. Bei kleineren Bildern adaptiv heruntergezogen
#: (:func:`_quilt_patch_params`).
_QUILT_PATCH_PX: int = 256

#: Untere Patch-Schranke (px). Verhindert degenerierte Mini-Patches bei sehr kleinen Eingaben
#: (Tests/Edge-Cases); ``matchTemplate`` braucht eine Source strikt größer als das Template.
_QUILT_MIN_PATCH_PX: int = 16

#: Overlap-Anteil der Patch-Kantenlänge (``patch_px // 4``, wie der ``quilting.py``-Default
#: ``DEFAULT_OVERLAP_DIVISOR``). Gibt dem Min-Cut genug Spielraum, um an die echten Adern
#: anzuschliessen.
_QUILT_OVERLAP_DIVISOR: int = 4

#: Hard-Cap auf die L2-Kandidaten-Menge (Determinismus-/Speicher-Schutz). Identisch zum
#: ``quilting.quilt``-Default.
_QUILT_NUM_CANDIDATES: int = 50

#: L2-Toleranz für das Patch-Sampling. Hält die Füllung un-repetitiv. Identisch zum
#: ``quilting.quilt``-Default.
_QUILT_TOLERANCE: float = 0.1


def _quilt_patch_params(h: int, w: int) -> tuple[int, int]:
    """Bild-adaptive Patch- und Overlap-Kantenlänge (px) für den Quilting-Füller.

    Ziel ist ``_QUILT_PATCH_PX`` (256 px trägt auf realen Marmoren volle echte Adern), aber
    **strikt kleiner als die kürzeste Bildkante** —
    :func:`backend.core.quilting._compute_l2_overlap` (``cv2.matchTemplate``) braucht eine Source
    größer als das Template. Bei kleinen Bildern (Tests/Edge-Cases) wird auf
    ``_QUILT_MIN_PATCH_PX`` gezogen; falls die Bildkante selbst darunter liegt, hart auf ``short -
    1`` geklemmt.

    Args:
        h: Bildhöhe in Pixeln (> 0).
        w: Bildbreite in Pixeln (> 0).

    Returns:
        ``(patch_px, overlap_px)`` mit ``0 < overlap_px < patch_px`` und
        ``patch_px < min(h, w)``.
    """
    short = min(h, w)
    patch_px = max(_QUILT_MIN_PATCH_PX, min(_QUILT_PATCH_PX, short - 1))
    # Hart unter die Source klemmen (degenerierte Mini-Eingabe): matchTemplate
    # verlangt Template < Source.
    patch_px = min(patch_px, short - 1)
    overlap_px = min(max(1, patch_px // _QUILT_OVERLAP_DIVISOR), patch_px - 1)
    # Robustheits-Guard: bei winzigen Kanten (short <= 2) entartet die obige
    # Klemmung zu ``patch_px <= 1`` / ``overlap_px <= 0``. Mit so einem Patch
    # würde der nachgelagerte ``cv2.matchTemplate``/Min-Cut roh abstürzen
    # (HTTP 500). Stattdessen eine sprechende ``ValueError`` werfen — die
    # API-Schicht mappt sie auf 400 (Eingabe zu klein). In der Praxis kaum
    # erreichbar (echte Scans sind groß), aber sauberes Fehlerverhalten.
    if patch_px < 2 or overlap_px < 1:
        raise ValueError(
            f"Bild zu klein für den Quilting-Eckenfüller "
            f"(kürzeste Kante {short} px; mindestens 3 px nötig)."
        )
    return patch_px, overlap_px


def _quilting_x_positions(
    x_lo: int, x_hi: int, axis_len: int, patch_px: int, overlap_px: int
) -> list[int]:
    """Patch-Startspalten entlang einer Kante (letzter rechts-buendig).

    Schrittet mit ``patch_px - overlap_px`` von ``x_lo`` (ein Overlap nach links versetzt, für
    Kontext) bis ``x_hi``; hängt die rechts-buendige Endposition an. Alle auf ``[0, axis_len -
    patch_px]`` geklemmt und dedupliziert.
    """
    step = patch_px - overlap_px
    end = min(axis_len - patch_px, x_hi)
    xs: list[int] = []
    x = max(0, x_lo - overlap_px)
    while x < end:
        xs.append(x)
        x += step
    xs.append(max(0, end))
    return sorted({x for x in xs if 0 <= x <= axis_len - patch_px})


def _place_quilting_patch(
    canvas: np.ndarray,
    filledc: np.ndarray,
    patch: np.ndarray,
    y: int,
    x: int,
    *,
    overlap_px: int,
    has_left: bool,
    has_bottom: bool,
) -> None:
    """Setzt ``patch`` per Min-Cut (unten + links aktiv) in ``canvas`` ein.

    Schwester zu :func:`backend.core.quilting_filler._apply_strip_patch`, reduziert auf die zwei
    Seiten, die der Eck-Quilter braucht: **unten** (Richtung bekannte/ schon gefüllte Pixel) und
    **links** (Nachbar-Patch). Markiert die gewonnenen Pixel zusätzlich in ``filledc`` — daraus
    wird später komponiert, sodass die **Min-Cut-Naht** (auch die ins echte S0 reichende
    Unterkante) erhalten bleibt statt durch eine harte Void-Masken-Kante ersetzt zu werden.
    """
    p = patch.shape[0]
    region = canvas[y : y + p, x : x + p]
    diff = region.astype(np.float32) - patch.astype(np.float32)
    err = np.einsum("ijk,ijk->ij", diff, diff)
    wins = np.ones((p, p), dtype=bool)
    if has_left:
        wins[:, :overlap_px] &= _min_cut_vertical(err[:, :overlap_px])
    if has_bottom:
        bot = err[-overlap_px:, :][::-1, :]
        wins[-overlap_px:, :] &= _min_cut_horizontal(bot)[::-1, :]
    np.copyto(canvas[y : y + p, x : x + p], patch, where=wins[..., None])
    sub = filledc[y : y + p, x : x + p]
    sub[wins] = True


def _quilt_edge_positions(
    voidc: np.ndarray,
    seam_row: int,
    x_lo: int,
    x_hi: int,
    wc: int,
    *,
    patch_px: int,
    overlap_px: int,
) -> tuple[list[int], list[int]]:
    """Patch-Reihen (``py``) + Patch-Spalten (``px``) einer kanonischen Kante.

    Die Geometrie-Berechnung aus :func:`_quilt_canon_edge` herausgezogen, damit der Füller UND die
    Progress-Vorzählung (:func:`_quilt_fill_canonical`) **exakt dieselbe** Patch-Geometrie sehen
    (sonst driften ``done`` und ``total`` auseinander). Liefert zwei leere Listen, wenn die Kante
    keinen Void hat. Rein geometrisch — kein ``matchTemplate``/Min-Cut, also bit-neutral zum
    Bestand.
    """
    band = voidc[:seam_row] == 255
    if not band.any():
        return [], []
    col_has = band.any(axis=0)
    first_void = np.argmax(band, axis=0)  # erste Void-Zeile je Spalte
    depths = np.where(col_has, seam_row - first_void, 0)
    maxdep = int(depths.max())
    if maxdep <= 0:
        return [], []

    step = patch_px - overlap_px
    py_positions: list[int] = []
    py = seam_row - patch_px + overlap_px  # untere Box: Unterkante auf S0
    top_limit = seam_row - maxdep
    while True:
        py_positions.append(py)
        if py <= top_limit - overlap_px:
            break
        py -= step
    x_positions = _quilting_x_positions(x_lo, x_hi, wc, patch_px, overlap_px)
    return py_positions, x_positions


def _quilt_canon_edge(
    workc: np.ndarray,
    voidc: np.ndarray,
    filledc: np.ndarray,
    seam_row: int,
    source: np.ndarray,
    matcher: PatchMatcher,
    edge_idx: int,
    x_lo: int,
    x_hi: int,
    *,
    patch_px: int,
    overlap_px: int,
    seed: int,
    on_patch: Callable[[], None] | None = None,
) -> int:
    """Füllt EINE Kante in kanonischer Lage (Void oben, S0 darunter) per Quilting.

    ``workc``/``voidc``/``filledc`` sind (ggf. gespiegelte/ transponierte) **Views** der
    Basis-Buffer, sodass Schreiben propagiert; der Aufrufer präsentiert jede der vier Kanten in
    derselben kanonischen Orientierung. Der Void liegt in Zeilen ``< seam_row``; Patches wachsen
    von ``seam_row`` aufwärts. Jeder Patch überlappt **unten** (bekannte Pixel) und **links**
    (Nachbar-Patch) → hat immer echten Kontext zum Anschliessen. Patch-Wahl per L2-Match
    (:class:`PatchMatcher` + :func:`_select_patch`), Naht per Min-Cut.

    Returns:
        Anzahl platzierter Patches (0, wenn die Kante keinen Void hat).
    """
    hc, wc = workc.shape[:2]
    py_positions, x_positions = _quilt_edge_positions(
        voidc, seam_row, x_lo, x_hi, wc, patch_px=patch_px, overlap_px=overlap_px
    )
    if not py_positions:
        return 0
    n = 0
    for j, py in enumerate(py_positions):
        # Fortschritt pro (py, px)-Box ticken, BEVOR übersprungen wird (out-of-bounds-Reihe oder
        # void-leere Box), damit die Summe der Ticks exakt der Vorzählung ``len(py) * len(x)``
        # entspricht. Der Tick hat keinen Pixel-Effekt — die Quilting-Ausgabe bleibt bit-identisch
        # (RNG-Erzeugung + -Verbrauch pro gültiger Reihe unverändert).
        row_valid = not (py < 0 or py + patch_px > hc)
        rng = np.random.default_rng(seed_for_tile(seed, edge_idx, j)) if row_valid else None
        for i, px in enumerate(x_positions):
            if on_patch is not None:
                on_patch()
            if rng is None:
                continue
            if not (voidc[py : py + patch_px, px : px + patch_px] == 255).any():
                continue
            ref = np.ascontiguousarray(workc[py : py + patch_px, px : px + patch_px])
            has_left = i > 0
            mm = np.zeros((patch_px, patch_px), dtype=np.uint8)
            mm[-overlap_px:, :] = 1
            if has_left:
                mm[:, :overlap_px] = 1
            dist = matcher.distances(ref, mm)
            sy, sx = _select_patch(dist, _QUILT_NUM_CANDIDATES, _QUILT_TOLERANCE, rng)
            patch = source[sy : sy + patch_px, sx : sx + patch_px]
            _place_quilting_patch(
                workc,
                filledc,
                patch,
                py,
                px,
                overlap_px=overlap_px,
                has_left=has_left,
                has_bottom=True,
            )
            n += 1
    return n


def _quilt_fill_canonical(
    padded: np.ndarray,
    void_canonical: np.ndarray,
    source: np.ndarray,
    *,
    margin: int,
    orig_h: int,
    orig_w: int,
    patch_px: int,
    overlap_px: int,
    seed: int,
    filled_out: np.ndarray | None = None,
    progress_callback: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """Füllt die achsen-parallelen Void-Bänder im UNgedrehten gepaddeten Frame.

    Der Kern des Quilting-Eckenfüllers, **cv2-versions-stabil**: nur ``matchTemplate`` +
    Min-Cut-DP + Hard-Copy, kein ``INTER_LANCZOS4``-Warp. Damit ist genau dieses Komposit
    golden-hash-faehig, während der nachgelagerte Vorwärts-Warp
    beim Aufrufer der bekannten Lanczos-Versions-Drift unterliegt.

    Arbeitet auf einem ``patch_px``-breiten ``BORDER_REFLECT_101``-Rand um
    ``padded``, damit randnahe Patches gültigen Kontext haben. Füllt die vier
    S0-Kanten nacheinander (oben/unten/links/rechts) über gespiegelte/
    transponierte Views; nach jeder Kante werden die **nicht** vom Min-Cut
    gewonnenen Pixel auf pristine S0 zurückgesetzt, sodass die nächste Kante
    sauber ankert UND die Min-Cut-Naht erhalten bleibt.

    Args:
        padded: scharfes, spiegel-gepaddetes Original ``(orig_h+2M, orig_w+2M, 3)``.
        void_canonical: Void-Maske im selben (ungedrehten) Frame, ``{0, 255}``. source:
        Patch-Quelle = scharfes Original ``(orig_h, orig_w, 3)``. margin: Spiegel-Pad-Rand M (px).
        orig_h / orig_w: Original-Bildmasse (px). patch_px / overlap_px: Quilting-Patch-Geometrie.
        seed: Basis-Seed (:func:`seed_for_tile` pro Kante/Patch-Reihe). filled_out: Optionaler
        bool-Out-Buffer deckungsgleich zu ``padded`` (Shape ``(orig_h+2M, orig_w+2M)``). Wird,
        falls gegeben, mit der **Min-Cut-gewonnenen Region** befüllt — also Void **plus** dem in
        S0 reichenden Naht-Streifen. Aufrufer, die nur in den gewonnenen Pixeln komponieren wollen
        (Per-Zellen-Füller), erhalten so die weiche Naht statt einer harten Void-Masken-Kante.
        ``total`` ist die **vorab** gezählte Patch-Box-Anzahl über alle vier Kanten (geometrisch,
        vor dem Füllen); ``done`` zählt je verarbeiteter Box hoch (auch übersprungene — die
        Summe trifft ``total`` exakt). ``None`` (Default) lässt den Pfad ohne Reporting laufen.
        Hat keinen Pixel-Effekt (Golden-Hash bleibt stabil).

    Returns:
        Komposit (echtes S0 + Quilting-Füllung, per Min-Cut verzahnt),
        ``uint8``-Array deckungsgleich zu ``padded``.
    """
    h_pad, w_pad = padded.shape[:2]
    pad = patch_px
    work = cv2.copyMakeBorder(padded, pad, pad, pad, pad, borderType=cv2.BORDER_REFLECT_101)
    void = cv2.copyMakeBorder(
        void_canonical, pad, pad, pad, pad, borderType=cv2.BORDER_CONSTANT, value=0
    )
    base = work.copy()
    hc0, wc0 = work.shape[:2]
    filled = np.zeros((hc0, wc0), dtype=bool)  # vom Min-Cut gewonnene Pixel

    m = margin
    top_e, bot_e = pad + m, pad + m + orig_h
    left_e, right_e = pad + m, pad + m + orig_w
    work_t = work.swapaxes(0, 1)
    void_t = void.swapaxes(0, 1)
    filled_t = filled.swapaxes(0, 1)
    edges = [
        ("top", work, void, filled, top_e, left_e, right_e),
        ("bottom", work[::-1], void[::-1], filled[::-1], hc0 - 1 - bot_e, left_e, right_e),
        ("left", work_t, void_t, filled_t, left_e, top_e, bot_e),
        ("right", work_t[::-1], void_t[::-1], filled_t[::-1], wc0 - 1 - right_e, top_e, bot_e),
    ]
    # Fortschritt vorab zählen: die Patch-Box-Geometrie hängt nur an der (konstanten) Void-Maske,
    # nicht am Füll-Fortschritt, also liefert ein billiger Vorlauf über dieselbe Helfer-Geometrie
    # die ``total``-Box-Anzahl. Nur wenn ein Callback gesetzt ist (sonst keine Kosten).
    on_patch: Callable[[], None] | None = None
    if progress_callback is not None:
        total = 0
        for _name, wv, vv, _fv, seam, xlo, xhi in edges:
            wc_v = wv.shape[1]
            py_pos, x_pos = _quilt_edge_positions(
                vv, seam, xlo, xhi, wc_v, patch_px=patch_px, overlap_px=overlap_px
            )
            total += len(py_pos) * len(x_pos)
        done = 0

        def _tick() -> None:
            nonlocal done
            done += 1
            # ``total`` ist hier > 0 (mind. eine Box, sonst gäbe es keine
            # Voids zu füllen); der Guard schützt dennoch defensiv.
            if total > 0:
                progress_callback(done, total)

        on_patch = _tick

    matcher = PatchMatcher(source)
    for idx, (_name, wv, vv, fv, seam, xlo, xhi) in enumerate(edges):
        _quilt_canon_edge(
            wv,
            vv,
            fv,
            seam,
            source,
            matcher,
            idx,
            xlo,
            xhi,
            patch_px=patch_px,
            overlap_px=overlap_px,
            seed=seed,
            on_patch=on_patch,
        )
        # Nur gewonnene Pixel behalten, Rest zu pristine S0 zurücksetzen.
        work[~filled] = base[~filled]

    if filled_out is not None:
        np.copyto(filled_out, filled[pad : pad + h_pad, pad : pad + w_pad])
    return work[pad : pad + h_pad, pad : pad + w_pad]
