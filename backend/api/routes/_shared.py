"""Gemeinsame Bausteine der Bild-Routen.

Uploads, Parameter, Master-Dateien und rechenintensive Arbeit laufen für
alle Routen durch dieselben Funktionen. Größenlimits, Fehlerbehandlung und
Aufräumen gelten damit überall gleich.
"""

from __future__ import annotations

import asyncio
import json
import math
import re
import shutil
import uuid
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import UploadFile
from pydantic import BaseModel, ValidationError

from backend.api.budget import SOURCE_BYTES_PER_PX, SYNC_WAIT_S, get_budget
from backend.api.schemas.tiles import CellTransform
from backend.api.workspace import mark_used, masters_dir, temp_dir
from backend.core.tile_compose import MAX_COMPOSITE_PX, CellSpec
from backend.utils.atomic_io import write_text_atomic
from backend.utils.image_io import InvalidImageError, load_image, read_image_size, save_image

COMPOSITE_BYTES_PER_PX = 60
"""Kacheln: Komposit, Masken und Suchkarten der Patch-Auswahl."""

HEX_ID_PATTERN = re.compile(r"^[0-9a-f]{32}\Z")
"""UUID4-hex. Alles andere wird abgelehnt, bevor ein Pfad daraus entsteht."""

_heavy_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="heavy")
"""Eigener Pool für lange Rechnungen. Kurze Datei-Zugriffe (Standard-Pool)
und Thumbnails warten dadurch nie auf ein laufendes Komposit."""


async def run_heavy[T](fn: Callable[..., T], *args: Any, **kwargs: Any) -> T:
    """Führt ``fn`` im Pool für lange Rechnungen aus."""
    loop = asyncio.get_running_loop()
    return await loop.run_in_executor(_heavy_pool, lambda: fn(*args, **kwargs))


# --- Parameter --------------------------------------------------------------


def _reject_constant(name: str) -> float:
    raise ValueError(f"params enthält keinen endlichen Zahlenwert: {name}")


def _finite_float(text: str) -> float:
    value = float(text)
    if not math.isfinite(value):
        raise ValueError(f"params enthält keinen endlichen Zahlenwert: {text}")
    return value


def parse_params[M: BaseModel](raw: str, model: type[M]) -> M:
    """Liest das ``params``-Formularfeld. Fehler werden zu ``ValueError`` (400).

    ``NaN`` und ``Infinity`` sind kein gültiges JSON, Python akzeptiert sie
    aber — hier werden sie abgelehnt, ebenso Überläufe wie ``1e999``.
    """
    try:
        payload = json.loads(raw, parse_constant=_reject_constant, parse_float=_finite_float)
    except json.JSONDecodeError as exc:
        raise ValueError(f"params ist kein gültiges JSON: {exc.msg}") from exc
    except RecursionError as exc:
        raise ValueError("params ist zu tief verschachtelt.") from exc
    try:
        return model.model_validate(payload)
    except ValidationError as exc:
        details = "; ".join(
            f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
        )
        raise ValueError(f"params verletzt Schema: {details}") from exc


# --- Bilder -----------------------------------------------------------------


async def store_upload(file: UploadFile, dest: Path) -> None:
    """Schreibt den Upload nach ``dest`` und schließt ihn."""

    def _copy() -> None:
        with dest.open("wb") as handle:
            shutil.copyfileobj(file.file, handle, 1024 * 1024)

    try:
        await asyncio.to_thread(_copy)
    finally:
        await file.close()


def source_size(path: Path) -> tuple[int, int]:
    """``(Breite, Höhe)`` aus dem Header; ungültige Bilder → ``ValueError``."""
    try:
        return read_image_size(path)
    except InvalidImageError as exc:
        raise ValueError(f"source-Bild ungültig: {exc.reason}") from exc


def load_source(path: Path) -> np.ndarray:
    """Lädt ein Quellbild; ungültige Bilder → ``ValueError``."""
    try:
        return load_image(path)
    except InvalidImageError as exc:
        raise ValueError(f"source-Bild ungültig: {exc.reason}") from exc


async def process_upload[T](
    file: UploadFile,
    work: Callable[[np.ndarray], T],
    *,
    extra_bytes: int,
    what: str,
) -> T:
    """Prüft, lädt und verarbeitet einen Upload unter Speicher-Reservierung.

    ``work`` läuft samt Dekodieren und Speichern des Ergebnisses in einem
    Worker-Thread, der Event-Loop bleibt frei. ``extra_bytes`` ist der
    geschätzte Bedarf über das Quellbild hinaus.
    """
    with temp_dir("upload-") as folder:
        path = folder / "source.bin"
        await store_upload(file, path)

        def _run() -> T:
            width, height = source_size(path)
            need = width * height * SOURCE_BYTES_PER_PX + extra_bytes
            with get_budget().reserve(need, what, timeout_s=SYNC_WAIT_S):
                return work(load_source(path))

        return await run_heavy(_run)


def sanitize_filename(filename: str | None) -> str:
    """Basisname ohne Pfad-Anteile (Windows- und POSIX-Trenner)."""
    if not filename:
        return "sample"
    return re.split(r"[\\/]", filename)[-1] or "sample"


# --- Kacheln ----------------------------------------------------------------


def resize_to_tile(image: np.ndarray, target_h: int, target_w: int) -> np.ndarray:
    """Resamplet auf ``(target_h, target_w)``: Lanczos hoch, Area herunter.

    Bei gemischter Skalierung gewinnt Lanczos — Upscale-Artefakte sind
    sichtbarer als Downscale-Glätte.
    """
    h, w = image.shape[:2]
    if (h, w) == (target_h, target_w):
        return image.copy()
    interp = cv2.INTER_LANCZOS4 if (target_h > h or target_w > w) else cv2.INTER_AREA
    return cv2.resize(image, (target_w, target_h), interpolation=interp)


def to_cell_spec(cell: CellTransform) -> CellSpec:
    """API-Schema → Core-Typ (der Core kennt kein Pydantic)."""
    return CellSpec(
        row=cell.row,
        col=cell.col,
        rot90=cell.rot90,
        flip_x=cell.flip_x,
        flip_y=cell.flip_y,
        zoom=cell.zoom,
        fine_angle_deg=cell.fine_angle_deg,
    )


def check_composite(grid: list[CellTransform], tile_h_px: int, tile_w_px: int) -> int:
    """Prüft die Komposit-Maße, bevor etwas geladen wird.

    Liefert den geschätzten Speicherbedarf in Bytes.
    """
    height = (max((c.row for c in grid), default=0) + 1) * tile_h_px
    width = (max((c.col for c in grid), default=0) + 1) * tile_w_px
    if height > MAX_COMPOSITE_PX or width > MAX_COMPOSITE_PX:
        raise ValueError(
            f"Komposit {width} × {height} px überschreitet das "
            f"{MAX_COMPOSITE_PX}-px-Limit pro Achse. Kleinere Kachel oder "
            "weniger Zellen wählen."
        )
    return height * width * COMPOSITE_BYTES_PER_PX


# --- Master-Dateien ---------------------------------------------------------


def new_id() -> str:
    return uuid.uuid4().hex


def now_iso() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def master_paths(master_id: str) -> tuple[Path, Path]:
    """Liefert ``(png_path, json_path)`` für eine geprüfte Master-ID."""
    base = masters_dir() / master_id
    return base / "master.png", base / "master.json"


def persist_master(master: np.ndarray, metadata: BaseModel) -> None:
    """Schreibt Bild, dann Metadaten.

    Die JSON-Datei ist die Freigabe: Existiert sie, ist das Bild vollständig.
    """
    png_path, json_path = master_paths(metadata.master_id)
    png_path.parent.mkdir(parents=True, exist_ok=True)
    save_image(master, png_path)
    write_text_atomic(
        json_path, json.dumps(metadata.model_dump(mode="json"), indent=2, sort_keys=True)
    )
    mark_used(png_path.parent)
