"""Modell-Lifecycle für die LaMa-Onnx-Inpainting-Pipeline.

Einzige Stelle in der Codebase, die Modell-Gewichte aus dem Netz lädt
und im lokalen Cache (``~/.texturescaler/models/``) verwaltet. Lazy-Load:
beim allerersten Aufruf wird das fertige LaMa-Onnx-FP32-Bundle resume-fähig
heruntergeladen und gepinnt. Folgeläufe laden direkt aus dem Bundle.

LaMa = **L**arge **Ma**sk inpainting, Apache-2.0-Modell von Samsung
Research, speziell für große rechteckige Masken-Regionen trainiert.

Architektur-Vertrag:

- **Leaf-Modul.** Importiert nichts aus ``backend/core/`` oder
  ``backend/api/``. Wird von Core nur über ein
  :class:`backend.core.lama_filler.LamaSession`-konformes Handle benutzt;
  Core kennt weder Download-Pfad noch Cache-Pfad.
- **Einzige Stelle** in der Codebase, an der ``huggingface_hub`` und
  ``onnxruntime`` importiert werden dürfen (per ``import-linter`` im
  Rest des Pakets verboten).
- **Heavy-Imports stehen *innerhalb* der Helper-Funktionen** — das
  Modul-Loading bleibt leichtgewichtig (wichtig für Unit-Tests, die alle
  externen Calls mocken, und für Pakete, die nur ``units`` oder
  ``image_io`` brauchen).

- **Modell-Variante:** ``big-lama`` als Default, vorgefertigtes Onnx-FP32-Bundle aus
  :data:`LAMA_ONNX_REPO`. Apache-2.0-Quelle (siehe :func:`_verify_apache_license_hf`).
- **Quelle:** ``advimman/lama`` (im ursprünglichen Plan referenziert) existiert auf Hugging Face
  nicht; es ist ein GitHub-Repo. Der ursprüngliche Self-Conversion-Pfad über
  ``optimum.exporters.onnx.main_export`` wäre ohnehin gestolpert, weil LaMa kein
  Diffusers-/transformers-Modell ist und ``task="inpainting"`` strukturell nicht passt.
- **Quantisierung:** FP32 zuerst.
- **Erstlauf-Budget:** 30–60 s auf CPU (Onnx-Download ~200 MB, keine
  Konvertierung mehr). Folgeläufe < 5 s (Cache-Hit + SHA-Check).
- **Lizenz-Check vor Pin:** Beim Erstlauf wird die Repo-Card-Metadata
  via :func:`huggingface_hub.HfApi.model_info` geprüft (``apache-2.0``
  als ``card_data.license``); bei Mismatch → klare
  :class:`ModelNotAvailableError`. Substring-Fallback gegen ein lokales
  ``LICENSE`` bleibt als zweite Defensive (für offline-pre-seeded
  Caches).

Install-Vertrag: Der AI-Pfad lebt im optional-extra ``ai`` von
``pyproject.toml``. Erstinstallation::

    pip install -e ".[dev,ai]"

Wer ``backend.cli.model_download`` ohne diese Extra aufruft, sieht einen
``ModuleNotFoundError: No module named 'huggingface_hub'`` (bzw. analog
für ``onnxruntime``) — kein Klartext-Wrapper, weil die Lib-Imports
lazy in den Funktions-Bodies liegen und ein präventiver
ImportError-Check den ``model_store``-Modul-Load schwergewichtig machen
würde (siehe „Heavy-Imports stehen *innerhalb* der Helper-Funktionen").

Test-Strategie: Die Seam-Funktionen (``_download_onnx_bundle``,
``_verify_apache_license_hf``, ``_load_onnx_pipeline``) werden in
Unit-Tests via ``monkeypatch`` durch Fakes ersetzt.
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

# --- Pinning + Pfade ---------------------------------------------------------

#: Wurzel des lokalen Modell-Caches. Per Default unter ``~/.texturescaler``,
#: damit das Modell nicht im Projekt-Verzeichnis liegt und zwischen Klones
#: geteilt werden kann.
DEFAULT_CACHE_DIR: Path = Path.home() / ".texturescaler" / "models"

#: Sub-Verzeichnisname für das **Onnx-FP32-Bundle** im Cache.
#: Vollständiger Pfad pro Lauf: ``<cache_dir>/<BUNDLE_SUBDIR>/<LAMA_ONNX_FILE>``.
BUNDLE_SUBDIR: str = "lama-onnx-fp32"

#: HuggingFace-Repo des vorgefertigten Onnx-Bundles. ``Carve/LaMa-ONNX`` ist der etablierte
#: Apache-2.0-Mirror der ``big-lama``-Gewichte (Carve ist eine Background-Removal-Plattform, kein
#: Hobby-Mirror). Fallback-Quellen bei Qualitätsproblemen: ``opencv/inpainting_lama`` (eigene
#: Lizenz-Verifikation nötig).
LAMA_ONNX_REPO: str = "Carve/LaMa-ONNX"

#: Konkreter HF-Commit-Hash für Reproduzierbarkeit. Gepinnt nach dem erfolgreichen Erstlauf gegen
#: ``Carve/LaMa-ONNX``. ``None`` würde HF auf „HEAD"-Fallback zwingen, was Repo-Updates direkt
#: durchschlägt — der Pin macht den Bundle-SHA-Pin überhaupt erst stabil.
LAMA_ONNX_COMMIT: str | None = "c3c0c9e468934d62e79c329e35d82dd09ff8c444"

#: Dateiname der Onnx-FP32-Variante im Repo.
LAMA_ONNX_FILE: str = "lama_fp32.onnx"

#: SHA256 des heruntergeladenen Onnx-Bundles. Gepinnt nach dem erfolgreichen Erstlauf gegen
#: ``Carve/LaMa-ONNX@c3c0c9e4`` (~200 MB ``lama_fp32.onnx``). Bei jedem Cache-Hit und nach jedem
#: Re-Download wird die SHA hart gegen diesen Pin geprüft; bei Mismatch →
#: :class:`ModelNotAvailableError`.
LAMA_ONNX_FP32_BUNDLE_SHA256: str | None = (
    "a15b53b2e4e98f798c719061ef13b2957de351808726e842633406660aa53504"
)


#: Typ-Alias für den Klartext-Progress-Callback. Argumente:
#: ``(fraction in [0.0, 1.0], message: str)``.
ProgressCallback = Callable[[float, str], None]


class ModelNotAvailableError(Exception):
    """Modell ist weder im Cache vorhanden noch (nach-)konvertierbar.

    Typische Auslöser:

    - Cache leer **und** Netzwerk offline (Erstlauf nicht möglich).
    - Cache-Bundle vorhanden, aber Bundle-SHA stimmt nicht mit dem Pin
      :data:`LAMA_ONNX_FP32_BUNDLE_SHA256` überein (korrupter Cache).
    - HF-Repo-Card-Metadata zeigt eine andere Lizenz als ``apache-2.0``.

    Die Fehlermeldung ist immer Klartext-Deutsch und enthält den
    konkreten Cache-Pfad sowie einen ausführbaren Reparatur-Hinweis
    (typischerweise „Bundle löschen, ``python -m backend.cli.model_download``
    erneut ausführen").
    """


# --- Public API: Pipeline laden ---------------------------------------------


def load_lama_pipeline(
    progress_cb: ProgressCallback | None = None,
    *,
    cache_dir: Path = DEFAULT_CACHE_DIR,
) -> Any:
    """Lazy-Load der LaMa-Onnx-FP32-Inpainting-Pipeline.

    Mehrstufiger Flow:

    1. **Cache-Hit.** Wenn ``cache_dir / BUNDLE_SUBDIR`` existiert
       und die Bundle-SHA256 dem Pin entspricht (sofern gepinnt) → direkt
       laden. Bei korruptem Bundle: :class:`ModelNotAvailableError`.
    2. **Cache-Miss → Lizenz-Check.** Vor dem Download wird die Repo-
       Lizenz via HF-API geprüft (``card_data.license == "apache-2.0"``).
       Bei Mismatch oder Netzwerk-Problem → :class:`ModelNotAvailableError`.
    3. **Download.** Das einzelne Onnx-File (:data:`LAMA_ONNX_FILE`) wird
       via :func:`huggingface_hub.hf_hub_download` resume-fähig in
       ``cache_dir / BUNDLE_SUBDIR / LAMA_ONNX_FILE`` gelegt
       (``progress_cb(…, 'Schritt 1/1: Modell-Download')``).
    4. **SHA-Check / -Pin.** Bundle-SHA berechnen; bei gesetztem Pin
       hart prüfen, bei ``None``-Pin: SHA via
       :func:`_log_first_build_sha` ausgeben (zur manuellen
       Pin-Übernahme).
    5. **Pipeline-Load.** Onnx-Inferenz-Session aus Bundle laden,
       als :class:`backend.core.lama_filler.LamaSession`-konformes
       Handle zurückgeben.

    Args:
        progress_cb: Optionaler Klartext-Fortschritts-Callback der Form ``(fraction, message)``.
            ``fraction`` ist ein globaler Fortschritt in ``[0.0, 1.0]``. Bei Cache-Hit wird der
            Callback **nicht** aufgerufen — der Aufrufer sollte vorher selbst „lade aus Cache"
            anzeigen. cache_dir: Wurzel des lokalen Caches. Default ``~/.texturescaler/models/``.
            In Tests via ``tmp_path`` ersetzbar.

    Returns:
        Eine geladene Pipeline, die das
        :class:`backend.core.lama_filler.LamaSession`-Protocol erfüllt
        (Methode ``infer(image, mask) -> np.ndarray``). Der Rückgabetyp
        ist ``Any``, weil ``onnxruntime`` nicht im Modul-Top importiert
        wird.

    Raises:
        ModelNotAvailableError: Cache korrupt, Lizenz nicht Apache 2.0,
            oder Erstlauf scheitert (typisch: offline + leerer Cache,
            Disk voll, HF-Repo nicht erreichbar).
    """
    bundle_dir = cache_dir / BUNDLE_SUBDIR

    # --- Schritt 1: Cache-Hit-Pfad -------------------------------------------
    if _bundle_is_present(bundle_dir):
        actual_sha = _compute_bundle_sha256(bundle_dir)
        if _bundle_sha_pinned():
            if actual_sha != LAMA_ONNX_FP32_BUNDLE_SHA256:
                raise ModelNotAvailableError(
                    f"Cache-Bundle in {bundle_dir} hat SHA "
                    f"{actual_sha[:12]}…, erwartet laut Pin: "
                    f"{LAMA_ONNX_FP32_BUNDLE_SHA256[:12]}…. "
                    f"Bundle bitte löschen und neu konvertieren: "
                    f"`python -m backend.cli.model_download`."
                )
        else:
            logger.warning(
                "Pin nicht gesetzt — Bundle-Cache wird ohne "
                "Integritätsprüfung geladen. Aktuelle Bundle-SHA: %s",
                actual_sha,
            )
        return _load_onnx_pipeline(bundle_dir)

    # Schritt 2: Lizenz-Check ---------------------------------------- Vor dem Download:
    # HF-Card-Metadata prüfen. Verhindert, dass wir 200 MB ziehen und dann verwerfen, wenn die
    # Lizenz aus dem Apache-2.0-Rahmen fällt (z. B. nach einem Repo-Maintenance-Wechsel).
    cache_dir.mkdir(parents=True, exist_ok=True)
    try:
        _verify_apache_license_hf(LAMA_ONNX_REPO)
    except ModelNotAvailableError:
        raise
    except Exception as exc:
        # Netz-/API-Probleme melden wir als nicht-verfügbar; der User soll
        # Connectivity prüfen können, statt einen rohen Stacktrace zu sehen.
        raise ModelNotAvailableError(
            f"Lizenz-Verifikation für {LAMA_ONNX_REPO} fehlgeschlagen "
            f"({type(exc).__name__}: {exc}). Bei Offline-Erstlauf: erst mit "
            f"Internet `python -m backend.cli.model_download` ausführen, "
            f"dann offline weiterarbeiten."
        ) from exc

    # --- Schritt 3: Onnx-Download -------------------------------------------
    try:
        _download_onnx_bundle(
            repo_id=LAMA_ONNX_REPO,
            filename=LAMA_ONNX_FILE,
            revision=LAMA_ONNX_COMMIT,
            dest=bundle_dir,
            progress_cb=_label_progress(progress_cb, label="Schritt 1/1: Modell-Download"),
        )
    except Exception as exc:
        raise ModelNotAvailableError(
            f"Onnx-Bundle-Download fehlgeschlagen "
            f"({type(exc).__name__}: {exc}). "
            f"Bei Offline-Erstlauf: erst mit Internet "
            f"`python -m backend.cli.model_download` ausführen, dann "
            f"offline weiterarbeiten. Cache-Pfad: {cache_dir}."
        ) from exc

    # --- Schritt 4: Bundle-SHA prüfen oder pinnen ----------------------------
    actual_sha = _compute_bundle_sha256(bundle_dir)
    if _bundle_sha_pinned():
        if actual_sha != LAMA_ONNX_FP32_BUNDLE_SHA256:
            assert LAMA_ONNX_FP32_BUNDLE_SHA256 is not None  # für mypy
            raise ModelNotAvailableError(
                f"Neu geladenes Bundle hat SHA {actual_sha[:12]}…, "
                f"erwartet laut Pin: "
                f"{LAMA_ONNX_FP32_BUNDLE_SHA256[:12]}…. Pin im Code "
                f"stimmt nicht mit der HF-Repo-Variante überein — "
                f"vermutlich Repo-Update. Pin neu setzen oder "
                f"LAMA_ONNX_COMMIT auf den vorherigen Commit-Hash fixieren."
            )
    else:
        _log_first_build_sha(actual_sha)

    # --- Schritt 5: Pipeline aus Bundle laden --------------------------------
    return _load_onnx_pipeline(bundle_dir)


# --- Seam-Helfer: externe Lib-Calls (in Tests gemockt) ----------------------


def _download_onnx_bundle(
    *,
    repo_id: str,
    filename: str,
    revision: str | None,
    dest: Path,
    progress_cb: Callable[[float], None] | None = None,
) -> None:
    """Resume-fähiger Download eines einzelnen Onnx-Files via ``huggingface_hub``.

    Wir umgehen bewusst ``hf_hub_download(local_dir=…)`` und kopieren die
    Datei stattdessen aus dem HF-Default-Cache nach ``dest`` — so bleibt
    das Bundle-Verzeichnis layout-sauber (genau eine Datei), und die
    deterministische SHA-Berechnung in :func:`_compute_bundle_sha256`
    wird nicht durch HF-interne ``.cache/``-Subdirs zerschossen.

    ``hf_hub`` selbst meldet Datei-Fortschritt über ``tqdm`` an stderr;
    wir geben ``progress_cb`` nach Abschluss einen abschließenden
    1.0-Tick — die feingranulare Fortschrittsmeldung an die UI/CLI läuft
    direkt über das HF-Logging.

    In Unit-Tests via ``monkeypatch.setattr`` durch Fake ersetzt.
    """
    import shutil

    from huggingface_hub import hf_hub_download

    dest.mkdir(parents=True, exist_ok=True)
    downloaded_path = hf_hub_download(
        repo_id=repo_id,
        filename=filename,
        revision=revision,
    )
    shutil.copy2(downloaded_path, dest / filename)
    if progress_cb is not None:
        progress_cb(1.0)


def _verify_apache_license_hf(repo_id: str) -> None:
    """Prüft via HF-API, dass das Repo Apache 2.0 ausweist.

    Liest ``card_data.license`` aus :func:`huggingface_hub.HfApi.model_info`;
    erwartet exakt ``apache-2.0`` (HF-Standard-Slug). Bei Mismatch oder
    fehlendem License-Feld: :class:`ModelNotAvailableError` mit
    Klartext-Hinweis auf das tatsächliche Feld.

    Netz-/API-Fehler propagieren als generische ``Exception`` nach oben
    und werden im Aufrufer (:func:`load_lama_pipeline`) zu einer
    :class:`ModelNotAvailableError` mit „Connectivity prüfen"-Hinweis
    eingepackt.

    In Unit-Tests via ``monkeypatch.setattr`` durch Fake ersetzt.
    """
    from huggingface_hub import HfApi

    api = HfApi()
    info = api.model_info(repo_id)
    license_id = ""
    if info.card_data is not None:
        license_id = (info.card_data.license or "").strip()
    normalized = license_id.lower().replace(" ", "-")
    if normalized not in ("apache-2.0", "apache-2"):
        raise ModelNotAvailableError(
            f"HF-Repo {repo_id} hat Lizenz {license_id!r}, erwartet "
            f"'apache-2.0'. Repo wechseln oder Lizenz manuell "
            f"in backend/utils/model_store.py bestätigen."
        )


def _verify_apache_license(snapshot_dir: Path) -> None:
    """Offline-Fallback: prüft, dass ``snapshot_dir`` eine Apache-2.0-LICENSE
    enthält (Defensive für pre-seeded Caches).

    Wird im normalen ``load_lama_pipeline``-Flow **nicht** mehr aufgerufen
    — der HF-Card-Metadata-Check ist die Hauptverteidigung. Bleibt
    erhalten, weil pre-seeded Caches (manuell ins ``BUNDLE_SUBDIR``
    kopiertes Bundle ohne Internet) ein gültiger Anwendungsfall sind und
    in Zukunft per CLI-Option ``--verify-offline`` aktivierbar werden
    sollen.

    Heuristik bewusst grob (Substring-Match auf „Apache License"+„2.0"
    bzw. „Apache-2.0"), weil Lizenz-Dateien stilistisch variieren.
    """
    candidates = ["LICENSE", "LICENSE.txt", "LICENSE.md", "license", "license.txt"]
    license_file: Path | None = None
    for name in candidates:
        candidate = snapshot_dir / name
        if candidate.is_file():
            license_file = candidate
            break
    if license_file is None:
        raise ModelNotAvailableError(
            f"Snapshot in {snapshot_dir} enthält keine LICENSE-Datei. "
            f"Verlangt ist Apache 2.0 — Repo bitte prüfen oder Variante "
            f"in backend/utils/model_store.py wechseln."
        )
    text = license_file.read_text(encoding="utf-8", errors="replace").lower()
    if "apache" not in text or "2.0" not in text:
        raise ModelNotAvailableError(
            f"LICENSE in {license_file} ist nicht Apache 2.0 "
            f"(erste 200 Zeichen: {text[:200]!r}). Verlangt ist "
            f"Apache 2.0; alternative Varianten wie 'saic-mdal/lama' "
            f"(CC-BY-NC) sind nicht freigegeben. Repo wechseln oder "
            f"Lizenz manuell bestätigen."
        )


def _load_onnx_pipeline(bundle_dir: Path) -> Any:
    """Lädt die Onnx-Inferenz-Session aus dem Bundle-Cache.

    Wrappt die :class:`onnxruntime.InferenceSession` in ein dünnes
    Adapter-Objekt, das das :class:`backend.core.lama_filler.LamaSession`-
    Protocol erfüllt (Methode ``infer(image, mask) -> np.ndarray``).

    BFCArena deaktivieren — verhindert aggressives Vorallokieren (mehrere
    GB Overhead auf 8 GB RAM-Systemen). Mem-Pattern ebenfalls aus, damit
    ORT nur exakt den benötigten Speicher anfordert.

    In Unit-Tests via ``monkeypatch.setattr`` durch Fake ersetzt.
    """
    import onnxruntime as ort

    onnx_files = sorted(bundle_dir.rglob("*.onnx"))
    if not onnx_files:
        raise ModelNotAvailableError(
            f"Kein *.onnx im Bundle {bundle_dir} gefunden — Cache ist "
            f"unvollständig. Bundle löschen und "
            f"`python -m backend.cli.model_download` erneut ausführen."
        )

    opts = ort.SessionOptions()
    opts.enable_cpu_mem_arena = False
    opts.enable_mem_pattern = False

    session = ort.InferenceSession(str(onnx_files[0]), sess_options=opts)
    return _OnnxLamaAdapter(session)


class _OnnxLamaAdapter:
    """Adapter zwischen :class:`onnxruntime.InferenceSession` und
    :class:`backend.core.lama_filler.LamaSession`.

    Tensor-Vertrag:

    - **Input** ``image``: ``(1, 3, 512, 512) float32`` mit Werten in
      ``[0, 1]``.
    - **Input** ``mask``: ``(1, 1, 512, 512) float32`` mit ``1.0`` =
      „fülle diesen Pixel", ``0.0`` = „unverändert lassen".
    - **Output**: ``(1, 3, 512, 512) float32`` direkt im ``[0, 255]``-
      Wertebereich (**nicht** in ``[0, 1]`` — der Modell-Decoder
      multipliziert intern bereits mit 255).

    Wir mappen das auf die Lama-Filler-Konvention (``uint8 HWC RGB``):
    Output wird per ``clip(0, 255).astype(uint8)`` ohne weitere
    Skalierung in den ``uint8``-Raum übernommen.

    **Hinweis:** Falls eine andere LaMa-Variante ([0, 1]-Output statt
    [0, 255]) geladen wird, muss die Skalierung hier angepasst werden
    — der Sanity-Suite-Mean/Std-Diff-Test bricht in dem Fall trennscharf
    (Drift im Faktor 255).
    """

    def __init__(self, session: Any) -> None:
        import numpy as np

        self._session = session
        self._np = np
        inputs = session.get_inputs()
        input_names = [inp.name for inp in inputs]
        self._image_name = next(
            (n for n in input_names if "image" in n.lower() or "img" in n.lower()),
            input_names[0],
        )
        self._mask_name = next(
            (n for n in input_names if "mask" in n.lower()),
            input_names[-1] if len(input_names) > 1 else input_names[0],
        )

    def infer(self, image: Any, mask: Any) -> Any:
        np = self._np
        img_chw = image.transpose(2, 0, 1).astype(np.float32) / 255.0
        img_in = img_chw[np.newaxis, ...]
        mask_in = (mask.astype(np.float32) / 255.0)[np.newaxis, np.newaxis, ...]
        outputs = self._session.run(
            None,
            {self._image_name: img_in, self._mask_name: mask_in},
        )
        out = outputs[0]
        # Output ist bereits in [0, 255] (Modell-Decoder multipliziert intern).
        # Kein erneutes ×255 — sonst whitewash durch Clip.
        out_hwc = out[0].transpose(1, 2, 0)
        out_hwc = np.clip(out_hwc, 0, 255).astype(np.uint8)
        return out_hwc


# --- Cache- und SHA-Helfer ---------------------------------------------------


def _bundle_is_present(bundle_dir: Path) -> bool:
    """Bundle gilt als vorhanden, wenn das Verzeichnis existiert und
    mindestens eine ``*.onnx``-Datei enthält (Marker-Datei des
    Onnx-Layouts).
    """
    if not bundle_dir.is_dir():
        return False
    return any(bundle_dir.rglob("*.onnx"))


def _bundle_sha_pinned() -> bool:
    """``True`` sobald :data:`LAMA_ONNX_FP32_BUNDLE_SHA256` mit einem
    echten Hex-String belegt wurde. ``None`` heißt: kein Pin gesetzt →
    keine Integritätsprüfung, nur Logging der berechneten SHA."""
    return LAMA_ONNX_FP32_BUNDLE_SHA256 is not None


def _compute_bundle_sha256(bundle_dir: Path) -> str:
    """SHA256 über alle Bundle-Dateien in deterministischer Reihenfolge.

    Algorithmus:

    - Alle Dateien unter ``bundle_dir`` rekursiv einsammeln, nach
      POSIX-Pfad relativ zu ``bundle_dir`` sortieren (deterministisch
      über OSes hinweg).
    - Pro Datei: zuerst den relativen Pfad-String + ``\\0``-Separator
      in den Hasher füttern, dann den Datei-Inhalt in 1-MiB-Chunks.

    Die Pfad-Beimischung schützt gegen umsortierte Dateien
    (verhindert SHA-Kollision bei reinem Datei-Verschieben).
    """
    hasher = hashlib.sha256()
    files = sorted(
        (p for p in bundle_dir.rglob("*") if p.is_file()),
        key=lambda p: p.relative_to(bundle_dir).as_posix(),
    )
    for path in files:
        rel = path.relative_to(bundle_dir).as_posix()
        hasher.update(rel.encode("utf-8"))
        hasher.update(b"\0")
        with path.open("rb") as fp:
            for chunk in iter(lambda: fp.read(1 << 20), b""):
                hasher.update(chunk)
    return hasher.hexdigest()


# --- Progress-Wrapping + Logging --------------------------------------------


def _label_progress(
    outer: ProgressCallback | None,
    *,
    label: str,
) -> Callable[[float], None] | None:
    """Wandelt eine phasen-interne Fraction (0..1) in einen globalen
    Fortschritt mit Klartext-Phase-Label.

    Werte außerhalb ``[0, 1]`` werden geclampt.

    Rückgabe ``None``, wenn kein äußerer Callback gesetzt ist — Aufrufer
    können den Rückgabewert dann ohne Null-Check weiterreichen.
    """
    if outer is None:
        return None

    def _wrap(fraction: float) -> None:
        clamped = max(0.0, min(1.0, fraction))
        outer(clamped, label)

    return _wrap


def _log_first_build_sha(sha: str) -> None:
    """Loggt die berechnete Bundle-SHA für die manuelle Pin-Übernahme.

    Geht über stdlib-``logging`` (kein ``print``), damit Test-Code mit
    ``caplog`` greifen kann und CI-Logging-Konfigurationen die Meldung
    sauber einsammeln.
    """
    logger.warning(
        "Erst-Build erfolgreich. Bundle-SHA256 = %s. "
        "Bitte LAMA_ONNX_FP32_BUNDLE_SHA256 in backend/utils/model_store.py "
        "auf diesen Wert pinnen, damit zukünftige Läufe die Cache-Integrität "
        "prüfen können.",
        sha,
    )
