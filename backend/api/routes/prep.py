"""``POST /api/v1/prep`` — Library-Prep-Endpoint.

Pipeline:

1. Multipart-Body parsen: ``source`` (UploadFile) + ``params``
   (JSON-codierte :class:`backend.api.schemas.library.PrepOperations`).
2. Identity-Pfad: wenn ``rotate_deg == 0.0``, **das Original-Upload-Blob** als PNG-Stream
   zurückgeben (bei ``rotate_deg == 0`` gibt es keine Voids, der ``fill_voids``-Modus ist also
   irrelevant). Frontend-seitig kommt das gar nicht erst hier an (Identity-Bypass in
   :file:`src/lib/sendToHandlers.ts`), aber der Backend-Bypass ist billig und schützt vor
   versehentlichen Doppel-Round-Trips.
3. Wenn ``fill_voids in ("lama", "mirror")`` **und** ``rotate_deg != 0.0``, die LaMa-Pipeline lazy
   laden (Modul-globaler Cache + Lock) und an :func:`apply_prep` durchreichen. ``"mirror"`` nutzt
   dieselbe Pipeline, füllt aber beidseitig (Spiegel-Pad vor der Rotation). Bei ``rotate_deg ==
   0.0`` wird die Pipeline absichtlich **nicht** geladen — keine Voids zu füllen, also keine
   Inferenz nötig (Identity-Bypass schonungsvoll bei nicht-installiertem Modell).
4. Else: Bild in Temp-Datei streamen → :func:`backend.utils.image_io.load_image`
   → :func:`backend.core.prep.apply_prep` mit rotate →
   PNG-Encode via :func:`backend.utils.image_io.save_image` →
   ``FileResponse``.

Fail-Closed bei fehlendem LaMa-Modell: ein :class:`~backend.api.lama.LamaUnavailableError` aus der
gemeinsamen Sitzung wird zu HTTP 503 mit Klartext-Hinweis auf ``python -m
backend.cli.model_download``. Konsistent zum CLI-Vertrag — der Endpoint lädt nie selbst herunter.

Schicht-Hinweis: dieses Modul lebt in :mod:`backend.api.routes`, ruft
:mod:`backend.core.prep` (Pure-Funktion) und :mod:`backend.utils.image_io`
(File-IO).

Additiver ``source_path``-Form-Parameter: ist er gesetzt, lädt der Endpoint die Originaldatei in
voller Auflösung von der Platte statt des Upload-Blobs. Dieser Pfad ist User-controlled, deshalb
gilt hier der **gleiche Path-Traversal-Schutz wie beim ``/thumbnail``-Endpoint**:
:func:`_resolve_library_source_path` prüft aktive Library-Wurzel, ``is_relative_to``,
Suffix-Whitelist und ``is_file()``. Der Upload-Blob-Pfad (ohne ``source_path``) bleibt unverändert
und braucht keinen Traversal-Schutz (Bytes kommen aus dem Multipart-Body).
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Annotated

import numpy as np
from fastapi import APIRouter, File, Form, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from backend.api.budget import SYNC_WAIT_S, get_budget
from backend.api.grants import grants
from backend.api.jobs import emit_done, emit_progress, get_registry
from backend.api.lama import LAMA_BYTES, get_lama
from backend.api.routes._shared import (
    load_source,
    parse_params,
    run_heavy,
    source_size,
    store_upload,
)
from backend.api.routes.library import get_active_library_root
from backend.api.routes.thumbnails import (
    _SUPPORTED_SUFFIXES,
    UnsupportedThumbnailSuffixError,
)
from backend.api.schemas.generate import GenerateResponse
from backend.api.schemas.jobs import ServerEvent
from backend.api.schemas.library import PrepOperations, PrepSaveResponse
from backend.api.workspace import new_dir, temp_dir
from backend.core import OperationCancelledError
from backend.core.prep import CropRect, apply_prep
from backend.core.preview import make_preview
from backend.utils.image_io import SUPPORTED_SAVE_SUFFIXES, save_image

logger = logging.getLogger(__name__)

router = APIRouter(tags=["prep"])

_PREP_MEDIA_TYPE = "image/png"

#: Datei-Endung → ``Content-Type`` für den Identity-Byte-Passthrough.
#: Der Identity-Pfad reicht die Original-Bytes 1:1 durch, ohne sie neu zu
#: encoden — das ``Content-Type`` muss daher das *tatsächliche* Format
#: spiegeln. Eine JPG/TIFF-Library-Datei als ``image/png`` zu etikettieren
#: ist falsch (strikte Decoder verweigern, Speichern landet unter ``.png``,
#: Re-Uploads geraten durcheinander). Deckt dieselbe Suffix-Whitelist wie
#: :data:`SUPPORTED_SAVE_SUFFIXES` / ``_SUPPORTED_SUFFIXES`` ab.
_SUFFIX_TO_MEDIA_TYPE: dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".tif": "image/tiff",
    ".tiff": "image/tiff",
    ".bmp": "image/bmp",
    ".webp": "image/webp",
}


def _media_type_for_suffix(suffix: str) -> str:
    """Media-Type aus einer Datei-Endung (mit Punkt, case-insensitiv).

    Fallback auf :data:`_PREP_MEDIA_TYPE` für den durch die Suffix-Whitelist
    eigentlich ausgeschlossenen Unbekannt-Fall.
    """
    return _SUFFIX_TO_MEDIA_TYPE.get(suffix.lower(), _PREP_MEDIA_TYPE)


def _media_type_for_upload(source: UploadFile) -> str:
    """Identity-Media-Type für einen Upload-Blob.

    Primär aus der ``filename``-Endung (deckt die Suffix-Whitelist ab);
    sonst ein vom Client deklariertes ``image/*``-``content_type``; sonst
    der PNG-Fallback.
    """
    suffix = Path(source.filename or "").suffix.lower()
    if suffix in _SUFFIX_TO_MEDIA_TYPE:
        return _SUFFIX_TO_MEDIA_TYPE[suffix]
    if source.content_type and source.content_type.startswith("image/"):
        return source.content_type
    return _PREP_MEDIA_TYPE


def _resolve_library_source_path(source_path: str) -> Path:
    """Validiert ``source_path`` gegen die aktive Library-Wurzel.

    Spiegelt den Path-Traversal-Schutz aus :func:`backend.api.routes.thumbnails.get_thumbnail` 1:1:
    aktive Wurzel vorhanden → ``Path.resolve()`` → ``is_relative_to(root)`` → Suffix-Whitelist →
    ``is_file()``. Erst nach allen Checks darf der Aufrufer :func:`load_image` aufrufen.

    Raises:
        ValueError: keine Library geöffnet, oder Pfad außerhalb der
            Wurzel.
        UnsupportedThumbnailSuffixError: Suffix nicht in der Bild-
            Whitelist (gemappt auf 400).
        FileNotFoundError: Datei existiert nicht (gemappt auf 404).
    """
    root = get_active_library_root()
    if root is None:
        raise ValueError("Keine Library geöffnet. Bitte zuerst POST /library/open aufrufen.")
    resolved = Path(source_path).resolve()
    if not resolved.is_relative_to(root):
        raise ValueError(
            f"Pfad ``{source_path}`` liegt nicht innerhalb der aktiven Library-Wurzel."
        )
    if resolved.suffix.lower() not in _SUPPORTED_SUFFIXES:
        raise UnsupportedThumbnailSuffixError(
            f"Suffix ``{resolved.suffix}`` ist kein unterstütztes Bildformat."
        )
    if not resolved.is_file():
        raise FileNotFoundError(f"Bilddatei nicht gefunden: {source_path}")
    return resolved


_ORIENT_BYTES_PER_PX = 20
"""Laden, Vierteldrehung, Spiegelung und Speichern, je Quell-Pixel."""

_ROTATE_BYTES_PER_PX = {"reflect": 20, "lama": 35, "quilting": 80, "mirror": 100}
"""Freie Drehung je Füllmodus, gemessen bei 45° (größte Leinwand) plus Reserve."""


def _needs_lama(ops: PrepOperations) -> bool:
    return ops.fill_voids in ("lama", "mirror") and ops.rotate_deg != 0.0


def _prep_bytes(width: int, height: int, ops: PrepOperations | None) -> int:
    """Schätzt den Spitzenbedarf. ``ops=None``: nur laden und speichern."""
    if ops is not None and ops.rotate_deg != 0.0:
        per_px = _ROTATE_BYTES_PER_PX[ops.fill_voids]
    else:
        per_px = _ORIENT_BYTES_PER_PX
    model = LAMA_BYTES if ops is not None and _needs_lama(ops) else 0
    return width * height * per_px + model


def _convert(
    source: Path,
    target: Path,
    ops: PrepOperations | None,
) -> None:
    """Lädt ``source``, wendet ``ops`` an und speichert nach ``target``.

    Läuft im Worker-Thread, unter Speicher-Reservierung.
    """
    need = _prep_bytes(*source_size(source), ops)
    with get_budget().reserve(need, "Die Bearbeitung", timeout_s=SYNC_WAIT_S):
        image = load_source(source)
        save_image(image if ops is None else _render_prep_ops(image, ops), target)


async def _source_file(source: UploadFile | None, source_path: str | None, folder: Path) -> Path:
    """Liefert die Quelldatei: Library-Original oder nach ``folder`` geladener Upload.

    ``source_path`` hat Vorrang; ein zusätzlich geschickter Upload wird nur
    geschlossen.
    """
    if source_path is not None:
        if source is not None:
            await source.close()
        return _resolve_library_source_path(source_path)
    if source is None:
        raise ValueError("Entweder source (Upload) oder source_path muss gesetzt sein.")
    path = folder / "source.bin"
    await store_upload(source, path)
    return path


def _render_prep_ops(
    image: np.ndarray,
    ops: PrepOperations,
    progress_callback: Callable[[int, int], None] | None = None,
) -> np.ndarray:
    """Rendert ``image`` mit den ``PrepOperations`` voll-aufloesend.

    Bündelt den Render-Kern, den ``/prep`` und ``/prep-save`` teilen: die gemeinsame LaMa-Sitzung
    nur holen, wenn ``lama``/``mirror`` **und** echte Rotation anliegen (``quilting``/``reflect``
    brauchen keine Pipeline), Pydantic-``CropRect`` → Core-``CropRect`` mappen, dann
    :func:`apply_prep`. Der Identity-/Byte-Passthrough bleibt Sache der Aufrufer — diese Funktion
    rendert immer.

    ``progress_callback`` reicht einen ``(done, total)``-Fortschritts-Callback an
    :func:`apply_prep` durch — wirkt nur im ``quilting``-Pfad (Job-basiertes ``/prep-fill``).
    ``None`` = kein Reporting (so rufen ``/prep`` + ``/prep-save`` weiterhin auf, bit-identisch).
    """
    needs_lama = _needs_lama(ops)
    lama_pipeline = get_lama() if needs_lama else None

    # Pydantic-CropRect → Core-CropRect. ``None`` bleibt ``None`` (kein Crop).
    crop = (
        CropRect(ops.crop.x, ops.crop.y, ops.crop.w, ops.crop.h) if ops.crop is not None else None
    )

    apply_start = time.perf_counter()
    rendered = apply_prep(
        image,
        rotate_deg=ops.rotate_deg,
        rotate_quarter=ops.rotate_quarter,
        flip_h=ops.flip_h,
        flip_v=ops.flip_v,
        fill_mode=ops.fill_voids,
        lama_pipeline=lama_pipeline,
        crop=crop,
        progress_callback=progress_callback,
    )
    if needs_lama:
        logger.info(
            "prep: LaMa-Eckenfüller in %.2f s (Bild %dx%d, rotate %.2f deg)",
            time.perf_counter() - apply_start,
            image.shape[1],
            image.shape[0],
            ops.rotate_deg,
        )
    return rendered


@router.post("/prep")
async def post_prep(
    params: Annotated[
        str,
        Form(description="PrepOperations als JSON-String."),
    ],
    source: Annotated[
        UploadFile | None,
        File(description="Bilddatei (PNG/JPEG/...). Optional, wenn source_path gesetzt."),
    ] = None,
    source_path: Annotated[
        str | None,
        Form(
            description=(
                "Absoluter Pfad einer Library-Datei (innerhalb der aktiven "
                "Library-Wurzel). Wenn gesetzt, wird die Originaldatei in voller "
                "Auflösung von der Platte geladen statt des Upload-Blobs."
            )
        ),
    ] = None,
) -> FileResponse:
    """Rendert die Quelle mit Rotation und streamt PNG.

    Zwei Quell-Pfade (mindestens einer Pflicht, sonst ``ValueError`` →
    400):

    * **``source_path``** — lädt die Originaldatei in voller Auflösung von der Platte.
      Library-Wurzel-validiert (:func:`_resolve_library_source_path`). Hat Vorrang, wenn beide
      gesetzt sind.
    * **``source``** (Upload-Blob) — der bestehende Pfad (Abwärtskompatibilität).

    Identity-Pfad (``rotate_deg == 0.0``): Original-Bytes werden 1:1 zurückgeschickt —
    Bit-Identität. Beim ``source_path``-Pfad sind das
    die Datei-Bytes von der Platte.
    """
    ops = parse_params(params, PrepOperations)

    # Identity nur, wenn AUCH keine verlustfreie Ausricht-Op anliegt. Sonst würde der
    # Byte-Passthrough unten ``rotate_quarter``/ ``flip_h``/``flip_v`` stillschweigend verschlucken
    # (Resultat == Original, obwohl gedreht/gespiegelt sein sollte).
    is_identity = (
        ops.rotate_deg == 0.0
        and ops.rotate_quarter == 0
        and not ops.flip_h
        and not ops.flip_v
        and ops.crop is None
    )

    # Der Ordner lebt, bis die Antwort übertragen ist.
    folder = new_dir("tmp", "prep-")
    cleanup = BackgroundTask(shutil.rmtree, folder, ignore_errors=True)
    try:
        path = await _source_file(source, source_path, folder)
        if is_identity:
            # Original-Bytes 1:1 durchreichen (Bit-Identität). Content-Type
            # aus der echten Endung — die Library hält nicht nur PNG.
            media_type = (
                _media_type_for_suffix(path.suffix)
                if source_path is not None or source is None
                else _media_type_for_upload(source)
            )
            return FileResponse(path, media_type=media_type, background=cleanup)

        result = folder / "result.png"
        await run_heavy(_convert, path, result, ops)
        return FileResponse(result, media_type=_PREP_MEDIA_TYPE, background=cleanup)
    except BaseException:
        shutil.rmtree(folder, ignore_errors=True)
        raise


# --- Job-basierter Füll-Render mit Fortschritt ------------

_PREP_FILL_RESULT_FILENAME = "result.png"
_PREP_FILL_PREVIEW_FILENAME = "preview.jpg"


def run_prep_fill_job(
    source_file_path: Path,
    ops: PrepOperations,
    job_dir: Path,
    *,
    job_id: str,
    progress_cb: Callable[[ServerEvent], None],
    cancel_token: threading.Event,
) -> None:
    """Worker für ``POST /prep-fill``.

    Läuft im ``ThreadPoolExecutor`` der :class:`JobRegistry`; ``job_id``,
    ``progress_cb`` und ``cancel_token`` injiziert der Pool. Lädt die Quelle,
    rendert die Prep-Ops voll-aufloesend (mit ``(done, total)``-Fortschritt im
    ``quilting``-Pfad → ``ProgressEvent`` ``phase='quilting-fill'``), schreibt
    Result-PNG + JPEG-Preview und meldet :func:`emit_done`.

    Cancel: ein bereits **vor** dem Start gesetztes Token bricht sofort ab. Ein mitten im
    Quilting-Füllen ausgelöster Cancel wird — wie beim bisherigen synchronen ``/prep`` — nicht
    hart unterbrochen; das Resultat wird Client- seitig per Render-Token verworfen.
    """
    if cancel_token.is_set():
        raise OperationCancelledError("vor Füll-Render abgebrochen")

    result_path = job_dir / _PREP_FILL_RESULT_FILENAME
    preview_path = job_dir / _PREP_FILL_PREVIEW_FILENAME

    def _on_progress(done: int, total: int) -> None:
        emit_progress(progress_cb, current=done, total=total, phase="quilting-fill")

    need = _prep_bytes(*source_size(source_file_path), ops)
    with get_budget().reserve(need, "Das Füllen", cancel_token=cancel_token):
        rendered = _render_prep_ops(
            load_source(source_file_path), ops, progress_callback=_on_progress
        )
        save_image(rendered, result_path)
        save_image(make_preview(rendered), preview_path, quality=85)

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


@router.post("/prep-fill", response_model=GenerateResponse, status_code=202)
async def post_prep_fill(
    params: Annotated[str, Form(description="PrepOperations als JSON-String.")],
    source: Annotated[
        UploadFile | None,
        File(description="Bilddatei. Optional, wenn source_path gesetzt."),
    ] = None,
    source_path: Annotated[
        str | None,
        Form(description="Absoluter Library-Pfad (innerhalb der aktiven Wurzel)."),
    ] = None,
) -> GenerateResponse:
    """Startet einen Job-basierten Füll-Render und liefert Job-/Stream-URLs.

    Gleiche Quell-Semantik wie ``/prep`` (``source_path`` ODER Upload-Blob),
    rendert aber **asynchron** im Job-Pool und meldet echten Fortschritt über
    den WebSocket ``/api/v1/progress/{job_id}`` — anders als ``/prep`` (synchron,
    kein Fortschritt). Das voll-aufloesende Resultat-PNG holt der Client nach
    dem ``done``-Frame über ``download_url``.

    Gedacht für den langlaufenden ``fill_voids='quilting'``-Render der
    Bibliotheks-Prep-Zone („Lücken füllen (Q)"). Andere Füll-Modi laufen
    ebenfalls (ohne Zeilen-Fortschritt).
    """
    ops = parse_params(params, PrepOperations)

    # Eine Library-Datei wird direkt gelesen (keine Kopie) und liegt nie im
    # Job-Ordner — die Registry darf sie nicht mit aufräumen.
    job_dir = new_dir("jobs", "prepfill-")
    try:
        path = await _source_file(source, source_path, job_dir)
        get_budget().check(_prep_bytes(*source_size(path), ops), "Das Füllen")
    except BaseException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise

    job_id = get_registry().submit(run_prep_fill_job, path, ops, job_dir, workdir=job_dir)
    return GenerateResponse(
        job_id=job_id,
        preview_url=f"/api/v1/preview/{job_id}",
        download_url=f"/api/v1/download/{job_id}",
        websocket_url=f"/api/v1/progress/{job_id}",
    )


def _validate_save_suffix(save_path: str) -> Path:
    """Validiert die Ziel-Endung **vor** einem teuren Render.

    ``save_path`` ist ein **frei gewählter** Pfad (Save-Dialog) — anders als
    ``source_path`` NICHT auf die Library-Wurzel beschränkt. Dass der Nutzer
    ihn wirklich bestätigt hat, prüft :mod:`backend.api.grants` vor dem
    Schreiben. Hier geht es nur darum, dass die Endung von :func:`save_image`
    geschrieben werden kann — sonst ein sauberer 400 statt eines Crashs nach
    1–2 min Render.
    """
    target = Path(save_path)
    if target.suffix.lower() not in SUPPORTED_SAVE_SUFFIXES:
        supported = ", ".join(sorted(SUPPORTED_SAVE_SUFFIXES))
        raise ValueError(
            f"save_path hat keine schreibbare Bild-Endung "
            f"(''{target.suffix}''; unterstützt: {supported})."
        )
    return target


@router.post("/prep-save")
async def post_prep_save(
    save_path: Annotated[
        str,
        Form(description="Absoluter Ziel-Pfad (Save-Dialog). Format folgt der Endung."),
    ],
    params: Annotated[
        str | None,
        Form(
            description=(
                "PrepOperations als JSON-String. Pflicht, wenn ``rendered`` "
                "fehlt (dann rendert das Backend voll-aufloesend); bei "
                "``rendered``-Upload ignoriert."
            )
        ),
    ] = None,
    source: Annotated[
        UploadFile | None,
        File(description="Original-Bild-Upload (Alternative zu source_path)."),
    ] = None,
    source_path: Annotated[
        str | None,
        Form(
            description=(
                "Absoluter Pfad der Originaldatei (Library-Wurzel-validiert, "
                "Quelle für den Voll-Render, wenn ``rendered`` fehlt."
            )
        ),
    ] = None,
    rendered: Annotated[
        UploadFile | None,
        File(
            description=(
                "Optimierung: bereits gerenderte PNG-Bytes einer "
                "frischen KI/Quilting-Vorschau. Wenn gesetzt, schreibt der "
                "Endpoint sie nur durch (in die Ziel-Endung umkodiert) statt "
                "1–2 min neu zu rendern."
            )
        ),
    ] = None,
) -> PrepSaveResponse:
    """Rendert (oder übernimmt) das Prep-Resultat und **schreibt** es an ``save_path``.

    Zwei Bytes-Quellen:

    * **``rendered``-Upload** (Optimierung): die bereits voll- auflösend gerenderte
      KI/Quilting-Vorschau aus dem Frontend. Wird decodiert und in die Ziel-Endung umkodiert
      geschrieben — kein 1–2-min-Re-Render, kein Modell-Load.
    * **sonst**: voll-aufloesender Render aus ``params`` + Quelle
      (``source_path`` ODER ``source``-Upload), identisch zu ``/prep``.

    Das Ziel-Format folgt der ``save_path``-Endung (:func:`save_image`): „Speichern" überschreibt
    das Original und behält dessen Format, „Speichern unter…" nutzt die frei gewählte Endung.
    Antwort: geschriebener Pfad + Bytes-Größe.
    """
    target = _validate_save_suffix(save_path)
    ops: PrepOperations | None = None
    if rendered is None:
        if params is None:
            raise ValueError("Ohne ``rendered``-Upload ist ``params`` Pflicht.")
        ops = parse_params(params, PrepOperations)

    with temp_dir("save-") as folder:
        if rendered is not None:
            # Frische Vorschau-Bytes nur in die Ziel-Endung umkodieren.
            path = await _source_file(rendered, None, folder)
        else:
            path = await _source_file(source, source_path, folder)
        # Gilt genau einmal: Der Nutzer hat dieses Ziel im Dialog bestätigt.
        await asyncio.to_thread(grants.consume_write, target)
        # „Speichern unter…" darf in einen noch nicht existierenden Ordner zeigen.
        target.parent.mkdir(parents=True, exist_ok=True)
        await run_heavy(_convert, path, target, ops)
    return PrepSaveResponse(saved_path=str(target), bytes=target.stat().st_size)
