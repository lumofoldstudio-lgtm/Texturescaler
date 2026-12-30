"""CLI-Helper, der den LaMa-Modell-Cache vorab füllt.

Dünner Wrapper um :func:`backend.utils.model_store.load_lama_pipeline`: ruft das Lazy-Build einmal
explizit auf (Lizenz-Check → Onnx-Download → SHA-Pin), gibt Klartext-Fortschritt nach stderr aus
und verwirft das Pipeline-Objekt sofort wieder. Sinn der Übung ist, den 30–60-s-Erstlauf
**außerhalb** eines echten Generierungs-Laufs zu erledigen, damit man später ``--filler=lama`` ohne
Wartezeit ausführen kann (Folgeläufe < 5 s, weil das Bundle dann gecacht ist).

Schicht: ``backend.cli`` — importiert ausschließlich stdlib und
:mod:`backend.utils.model_store`. **Kein** direkter
``huggingface_hub``-/``onnxruntime``-Import (per ``import-linter`` ist
das in der CLI- wie in der Core-Schicht ohnehin verboten; der Lifecycle
liegt einzig in :mod:`backend.utils.model_store`).

Exit-Codes:

* **0** Modell-Bundle ist im Cache und lädt.
* **2** :class:`~backend.utils.model_store.ModelNotAvailableError`
  (kein Netz beim Erstlauf, Cache korrupt, Download gescheitert,
  Lizenz-Mismatch).
"""

from __future__ import annotations

import argparse
import io
import sys
from pathlib import Path

from backend.utils.model_store import (
    DEFAULT_CACHE_DIR,
    ModelNotAvailableError,
    load_lama_pipeline,
)

_EXIT_OK = 0
_EXIT_IO = 2


def _ai_progress_cb(fraction: float, message: str) -> None:
    """Klartext-Progress-Zeile nach stderr.

    Bewusst **kein** tqdm-Wrap: :func:`load_lama_pipeline` lädt das
    Onnx-Bundle via ``huggingface_hub``, und ``huggingface_hub`` rendert
    seine eigenen tqdm-Sub-Bars an stderr. Ein zusätzliches Outer-tqdm
    würde übereinander rendern und die Lesbarkeit kosten.
    """
    percent = max(0.0, min(1.0, fraction)) * 100.0
    print(f"AI-Lade [{percent:5.1f} %] {message}", file=sys.stderr, flush=True)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m backend.cli.model_download",
        description=(
            "Lädt das LaMa-Onnx-FP32-Inpainting-Bundle in den lokalen Cache. "
            "Erstlauf 30–60 s auf CPU (Onnx-Download ~200 MB, keine "
            "Konvertierung mehr); Folgeläufe < 5 s (Cache-Hit + SHA-Check)."
        ),
        epilog=(
            "exit codes:\n"
            "  0  Bundle liegt im Cache und ist ladbar.\n"
            "  2  Modell konnte nicht beschafft werden (kein Netz, Cache korrupt,\n"
            "     Download gescheitert, Lizenz-Mismatch -- siehe Fehlermeldung)."
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=DEFAULT_CACHE_DIR,
        help=(f"Wurzel des lokalen Modell-Caches (Default: {DEFAULT_CACHE_DIR})."),
    )
    return parser


def _ensure_utf8(stream: io.TextIOWrapper) -> io.TextIOWrapper:
    """UTF-8 auf dem Stream erzwingen; HF-Logs nutzen Unicode."""
    enc = (stream.encoding or "").lower()
    if hasattr(stream, "buffer") and enc not in ("utf-8", "utf8"):
        return io.TextIOWrapper(
            stream.buffer, encoding="utf-8", errors="replace", line_buffering=True
        )
    return stream


def main(argv: list[str] | None = None) -> int:
    """Entry-Point. Lädt die Pipeline einmal und verwirft sie sofort.

    Rückgabe ist der Exit-Code; wird von ``__main__``-Block an ``sys.exit``
    weitergereicht. Diese Trennung erlaubt es Unit-Tests, ``main()`` mit
    ``argv=[]`` zu rufen, ohne ``SystemExit`` einzufangen.
    """
    sys.stdout = _ensure_utf8(sys.stdout)
    sys.stderr = _ensure_utf8(sys.stderr)
    args = _build_parser().parse_args(argv)
    try:
        load_lama_pipeline(progress_cb=_ai_progress_cb, cache_dir=args.cache_dir)
    except ModelNotAvailableError as exc:
        print(f"ERROR: {exc}", file=sys.stderr, flush=True)
        return _EXIT_IO
    print(
        f"OK: LaMa-Bundle liegt in {args.cache_dir} und ist ladbar.",
        file=sys.stderr,
        flush=True,
    )
    return _EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
