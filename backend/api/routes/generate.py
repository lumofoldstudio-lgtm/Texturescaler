"""``POST /api/v1/generate`` — Source → Quilt → Output.

Pipeline-Split + Direct-Drop-Rückkehr: ``/generate`` ist eine reine **Source → Quilt → Output**-
Pipeline. Eingabe ist eine beliebige Source-Datei (Foto vom Laufwerk; PNG/JPG/TIFF/WebP). Es findet
**keine** LaMa-Vorbehandlung statt — die Naht-Entfernung ist ein eigenständiger Composer-Pfad
unter ``POST /api/v1/compose`` und wirkt nicht in Generieren hinein. ``source_cm`` ist ein Tupel
``(width_cm, height_cm)``, weil Source-Fotos i. d. R. nicht quadratisch sind (60×40-cm-Fliese,
Brett-Scan mit langem Aspekt).

Multipart-Body:

* ``source`` (Pflicht, ``image/*``) — beliebige Source-Datei.
* ``params`` (Pflicht, ``application/json`` als Form-String) — alle
  Pipeline-Parameter (siehe :class:`backend.api.schemas.generate.GenerateRequest`).

* ``seam_mask``-Multipart-Feld (Composer-Pfad ist tot — kein Pre-Quilting-Seam-Blend mehr in
  Generieren).
* ``compose_mode``-Routing-Verzweigung (Option-A) — der Pipeline-Split macht den Flag obsolet.
* LaMa-Pipeline-Aufruf in ``run_generate_job`` — LaMa läuft jetzt
  ausschließlich in ``/compose``.
* ``dpi``-Parameter — Output-Pixel-Dichte = Source-Pixel-Dichte
  (``src_px / source_cm``).

Worker-Flow (:func:`run_generate_job`):

1. Source-Datei laden (``backend.utils.image_io.load_image``); ETag aus ``params_json +
   source_bytes`` berechnen.
2. Pixel-Dichte aus der Source ableiten — pro Achse, weil ``source_cm``
   ein Tupel ist. Ein geometrisch-mittlerer Skalar deckt die quadrat-
   patch-Äquivalenz ab (``quilt()`` arbeitet mit quadratischen
   Patches in Pixeln).
3. :func:`backend.core.quilting.quilt` skaliert die Source-Kachel auf
   ``target_cm × px_per_cm`` Pixel — mit ``progress_callback`` (in die
   WebSocket-Queue) und ``cancel_token`` (vom Pool injiziert).
4. Result als PNG, Preview (Längsseite 2048) als JPEG schreiben;
   Pfade über :meth:`JobRegistry.mark_paths` an die Registry melden.
5. :func:`emit_done` setzt das Final-Event.

Verzeichnis-Layout: der Endpoint legt für jeden Lauf ein eigenes
Verzeichnis im Arbeitsordner der Instanz an (:mod:`backend.api.workspace`)
und übergibt es mit dem Submit an die Registry, die es bei Fehler, Abbruch
oder Ablauf löscht.

Größenprüfung: :func:`plan_generate` rechnet Pixel, Patches und
Speicherbedarf aus dem Bild-Header aus. Zu große Aufträge lehnt schon der
Endpoint ab, mit berechneten Maßen und einem Vorschlag, der noch passt.

Schicht-Hinweis: Dieses Modul lebt in :mod:`backend.api` und darf :mod:`backend.core` und
:mod:`backend.utils` importieren.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
import shutil
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Annotated, NamedTuple

from fastapi import APIRouter, File, Form, Request, UploadFile

from backend.api.budget import (
    RESULT_BYTES_PER_PX,
    ResourceLimitError,
    format_gib,
    get_budget,
)
from backend.api.jobs import emit_done, emit_progress, get_registry
from backend.api.routes._shared import load_source, parse_params, source_size, store_upload
from backend.api.schemas.compose import MAX_SOURCE_CM, MIN_SOURCE_CM
from backend.api.schemas.generate import GenerateRequest, GenerateResponse
from backend.api.schemas.jobs import ServerEvent
from backend.api.workspace import new_dir
from backend.core import OperationCancelledError
from backend.core.preview import make_preview
from backend.core.quilting import (
    default_overlap_px,
    estimate_quilt,
    estimate_search_bytes,
    quilt,
)
from backend.utils.image_io import save_image

logger = logging.getLogger(__name__)

router = APIRouter(tags=["generate"])

_RESULT_FILENAME = "result.png"
_PREVIEW_FILENAME = "preview.jpg"
_SOURCE_TEMP_FILENAME = "source.bin"

_CANVAS_BYTES_PER_PX = 3
"""Canvas während der Patch-Suche. Danach zählt ``RESULT_BYTES_PER_PX``."""

MAX_PATCHES = 250_000
"""Obergrenze der Patch-Suchen je Auftrag. Darüber liefe er tagelang."""


# --- Planung ----------------------------------------------------------------


class GeneratePlan(NamedTuple):
    """Pixel-Geometrie eines Auftrags und sein geschätzter Speicherbedarf."""

    target_h_px: int
    target_w_px: int
    patch_px: int
    overlap_px: int
    need_bytes: int


def plan_generate(width_px: int, height_px: int, params: GenerateRequest) -> GeneratePlan:
    """Rechnet cm in Pixel um und prüft den Umfang, ohne etwas anzulegen.

    Output-Pixel-Dichte = Source-Pixel-Dichte, pro Achse (``source_cm`` ist
    ein Tupel). Der geometrisch gemittelte Skalar dient nur dem quadratischen
    Patch — so zeigt ein 6-cm-Patch auch im Output 6 cm Material.

    Raises:
        ResourceLimitError: Auftrag passt nicht auf diesen Rechner.
    """
    px_per_cm_w = width_px / params.source_cm[0]
    px_per_cm_h = height_px / params.source_cm[1]
    target_w_px = max(1, round(params.target_cm[0] * px_per_cm_w))
    target_h_px = max(1, round(params.target_cm[1] * px_per_cm_h))
    patch_px = round(params.patch_cm * math.sqrt(px_per_cm_w * px_per_cm_h))
    overlap_px = default_overlap_px(patch_px)

    estimate = estimate_quilt((target_h_px, target_w_px), patch_px, overlap_px)
    source_px = width_px * height_px
    search_bytes = estimate_search_bytes((height_px, width_px), max(1, patch_px))
    # Zwei Phasen, deren Speicher sich nicht überlappt: suchen und speichern.
    phases = [
        (search_bytes, estimate.canvas_px * _CANVAS_BYTES_PER_PX),
        (source_px * 3, estimate.canvas_px * RESULT_BYTES_PER_PX),
    ]
    need = max(fixed + growing for fixed, growing in phases)
    budget = get_budget().total

    if need > budget or estimate.n_patches > MAX_PATCHES:
        message = (
            f"Das Ergebnis wäre {target_w_px} × {target_h_px} px groß und bräuchte rund "
            f"{format_gib(need)} Arbeitsspeicher und {estimate.n_patches} Patches. "
            f"Möglich sind auf diesem Rechner {format_gib(budget)} und {MAX_PATCHES} Patches."
        )
        # Beide Größen wachsen mit der Fläche; 5 % Reserve für den
        # Überstand der letzten Patch-Reihe.
        area_share = min(
            *(max(0, budget - fixed) / growing for fixed, growing in phases),
            MAX_PATCHES / estimate.n_patches,
        )
        scale = math.sqrt(area_share * 0.95)
        width_cm, height_cm = (math.floor(side * scale) for side in params.target_cm)
        if width_cm >= 1 and height_cm >= 1:
            message += f" Passen würden zum Beispiel {width_cm} × {height_cm} cm."
        else:
            message += " Bitte das Quellbild verkleinern."
        raise ResourceLimitError(message)
    return GeneratePlan(target_h_px, target_w_px, patch_px, overlap_px, need)


def _etag(source_path: Path, params: GenerateRequest) -> str:
    """SHA-256 über ``params_json + source_bytes``, blockweise."""
    params_json = json.dumps(params.model_dump(mode="json"), sort_keys=True)
    digest = hashlib.sha256(params_json.encode("utf-8"))
    with source_path.open("rb") as handle:
        while block := handle.read(1024 * 1024):
            digest.update(block)
    return digest.hexdigest()


# --- Worker -----------------------------------------------------------------


def run_generate_job(
    source_path: Path,
    params: GenerateRequest,
    job_dir: Path,
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Pipeline-Worker für ``POST /generate``.

    Läuft im :class:`concurrent.futures.ThreadPoolExecutor` der
    :class:`backend.api.jobs.JobRegistry`. Die Argumente ``job_id``,
    ``progress_cb`` und ``cancel_token`` werden vom Pool injiziert;
    ``source_path``/``params``/``job_dir`` reicht der Endpoint-Handler
    durch.

    Exceptions, die nicht :class:`backend.core.OperationCancelledError`
    sind, landen im Pool-Wrapper als ``ErrorEvent`` mit
    :class:`ProblemDetail` (Status 500).
    """
    result_path = job_dir / _RESULT_FILENAME
    preview_path = job_dir / _PREVIEW_FILENAME

    get_registry().set_etag(job_id, _etag(source_path, params))
    plan = plan_generate(*source_size(source_path), params)

    # Reservieren, bevor das Bild dekodiert wird. Wartet, solange andere
    # Aufträge den Speicher belegen.
    with get_budget().reserve(plan.need_bytes, "Der Auftrag", cancel_token=cancel_token):
        _render(source_path, params, plan, result_path, preview_path, progress_cb, cancel_token)

    registry = get_registry()
    registry.mark_paths(
        job_id,
        job_dir=job_dir,
        paths={"result": result_path, "preview": preview_path},
    )
    emit_done(
        progress_cb,
        registry,
        job_id,
        preview_url=f"/api/v1/preview/{job_id}",
        result_url=f"/api/v1/download/{job_id}",
    )


def _render(
    source_path: Path,
    params: GenerateRequest,
    plan: GeneratePlan,
    result_path: Path,
    preview_path: Path,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    # Beliebige Source-Aspekte erlaubt — kein Quadrat-Check. Verantwortung für Nahtlosigkeit liegt
    # beim User (Quilting ist gegen leichte Naht-Wiederholungen tolerant).
    source = load_source(source_path)

    # Cancel-Check zwischen den Phasen — quilt() pollt selbst, aber so
    # spart ein bereits-cancelter Job zumindest die Quilt-Setup-Kosten.
    if cancel_token.is_set():
        raise OperationCancelledError("vor Quilting abgebrochen")

    def _quilt_progress(rows_done: int, n_rows: int) -> None:
        emit_progress(progress_cb, current=rows_done, total=n_rows, phase="quilting")

    result = quilt(
        source,
        target_px=(plan.target_h_px, plan.target_w_px),
        patch_px=plan.patch_px,
        overlap_px=plan.overlap_px,
        num_candidates=params.num_candidates,
        tolerance=params.tolerance,
        seed=params.seed,
        progress_callback=_quilt_progress,
        cancel_token=cancel_token,
    )

    save_image(result, result_path)
    save_image(make_preview(result), preview_path, quality=85)


# --- Endpoint ---------------------------------------------------------------


@router.post("/generate", response_model=GenerateResponse, status_code=202)
async def post_generate(
    _request: Request,
    source: Annotated[UploadFile, File(description="Source-Foto/-Textur.")],
    params: Annotated[str, Form(description="GenerateRequest als JSON-String.")],
) -> GenerateResponse:
    """Startet einen Pipeline-Job und liefert ``job_id`` + Stream-URLs.

    Eingehende ``params`` werden als JSON-String geparst; ungültige
    Payloads heben den ``ValueError``-Pfad, der zentrale Handler in
    :mod:`backend.main` mappt sie auf ``400 /errors/invalid-request``
    (RFC 7807).
    """
    parsed = parse_params(params, GenerateRequest)

    # target_cm > 0 (Pydantic validiert Tupel-Komponenten nicht per
    # ``Field``-Constraint, daher hier nochmal explizit).
    if parsed.target_cm[0] <= 0 or parsed.target_cm[1] <= 0:
        raise ValueError(f"target_cm-Komponenten müssen > 0 sein, war {parsed.target_cm}")

    # source_cm pro Achse in den Bounds — Tupel-Komponenten, Field(ge/le)
    # greift hier nicht.
    for axis_idx, axis_name in enumerate(("width", "height")):
        v = parsed.source_cm[axis_idx]
        if not (MIN_SOURCE_CM <= v <= MAX_SOURCE_CM):
            raise ValueError(
                f"source_cm.{axis_name} muss zwischen {MIN_SOURCE_CM} und "
                f"{MAX_SOURCE_CM} cm liegen, war {v}"
            )

    job_dir = new_dir("jobs", "job-")
    source_path = job_dir / _SOURCE_TEMP_FILENAME
    try:
        await store_upload(source, source_path)
        # Vor dem Einreihen prüfen, damit der Nutzer die Absage sofort sieht.
        plan_generate(*source_size(source_path), parsed)
    except BaseException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise

    job_id = get_registry().submit(run_generate_job, source_path, parsed, job_dir, workdir=job_dir)

    return GenerateResponse(
        job_id=job_id,
        preview_url=f"/api/v1/preview/{job_id}",
        download_url=f"/api/v1/download/{job_id}",
        websocket_url=f"/api/v1/progress/{job_id}",
    )
