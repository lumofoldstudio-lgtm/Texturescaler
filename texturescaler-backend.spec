# PyInstaller-Spec für das Backend. Aufruf nur über
# ``scripts/build_backend_sidecar.ps1``; das Skript prüft die Pakete und
# verschiebt das Ergebnis nach ``src-tauri/binaries/``.
#
# --onedir statt --onefile: --onefile entpackt bei jedem Start in ein
# Temp-Verzeichnis und kostet dabei 2 bis 4 Sekunden.
#
# ``console=True`` ist Absicht: Die App liest ``BACKEND_READY`` von stdout
# und startet das Backend ohne sichtbares Fenster.

block_cipher = None

a = Analysis(
    ["backend/main.py"],
    pathex=["."],
    binaries=[],
    datas=[],
    # Uvicorn lädt diese Submodule per importlib zur Laufzeit; PyInstaller
    # sieht sie ohne expliziten Hint nicht und das Bundle wirft beim Start
    # ``ModuleNotFoundError``. Liste ist konservativ aus den uvicorn-
    # Default-Konfigurationen (loop=auto, http=auto, ws=auto, lifespan=on).
    hiddenimports=[
        "uvicorn.logging",
        "uvicorn.loops",
        "uvicorn.loops.auto",
        "uvicorn.protocols",
        "uvicorn.protocols.http",
        "uvicorn.protocols.http.auto",
        "uvicorn.protocols.websockets",
        "uvicorn.protocols.websockets.auto",
        "uvicorn.lifespan",
        "uvicorn.lifespan.on",
    ],
    hookspath=[],
    runtime_hooks=[],
    # Nur für Tests und Entwicklung, im Backend ungenutzt.
    excludes=["tkinter", "matplotlib", "IPython"],
    cipher=block_cipher,
    noarchive=False,
)

# ``direct_url.json`` enthält den lokalen Ordner des Bauenden und gehört nicht
# ins Paket. Die Version liest das Backend aus ``METADATA``.
a.datas = [d for d in a.datas if not d[0].endswith("direct_url.json")]

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name="texturescaler-backend",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=True,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name="texturescaler-backend",
)
