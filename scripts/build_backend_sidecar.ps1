<#
.SYNOPSIS
    Baut das Backend mit PyInstaller und legt es dort ab, wo Tauri es erwartet.

.DESCRIPTION
    Erzeugt aus ``backend/main.py`` ein --onedir-Bundle nach
    ``texturescaler-backend.spec`` und verschiebt es nach
    ``src-tauri/binaries/texturescaler-backend/``. ``tauri.conf.json`` nimmt
    den Ordner als Ressource ins MSI auf.

    Bricht vorher ab, wenn PyInstaller oder onnxruntime fehlen oder die
    installierten Pakete nicht zu ``requirements/runtime.txt`` passen.

.NOTES
    Vor ``npm run tauri build`` von Hand aufrufen.

.EXAMPLE
    powershell -ExecutionPolicy Bypass -File scripts/build_backend_sidecar.ps1
#>

[CmdletBinding()]
param()

# Wir setzen $ErrorActionPreference bewusst NICHT auf "Stop".
# PyInstaller schreibt INFO-Logs nach stderr, und PowerShell 5.1
# wandelt jede stderr-Zeile in einen NativeCommandError-Record -- das
# wuerde mit "Stop" beim ersten Log abbrechen. Stattdessen pruefen
# wir $LASTEXITCODE explizit und werfen mit ``throw`` bei Misserfolg.

# 1) Vor-Pruefung: PyInstaller vorhanden?
Write-Host "[1/4] Pruefe PyInstaller-Installation..."
& python -m pip show pyinstaller > $null 2>&1
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller fehlt. Installation: pip install -e .[dev]"
}

# 2) Vor-Pruefung: [ai]-Extras (onnxruntime) vorhanden?
# Sidecar startet auch ohne onnxruntime, aber die KI-Funktionen im MSI
# waeren dann kaputt. Lieber hier abbrechen.
Write-Host "[2/4] Pruefe [ai]-Extras (onnxruntime)..."
& python -c "import onnxruntime" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "[ai]-Extras fehlen (onnxruntime). Installation: pip install -e .[dev,ai]"
}

# Die eingebauten Pakete muessen den geprueften Versionen entsprechen.
Write-Host "      Vergleiche Pakete mit requirements/runtime.txt..."
$drift = & python -c @"
import importlib.metadata as m, re
text = open('requirements/runtime.txt', encoding='utf-8').read()
for name, version, rest in re.findall(r'^([\w.-]+)==([^ ;]+)(.*)`$', text, re.M):
    try:
        found = m.version(name)
    except m.PackageNotFoundError:
        found = None if ';' in rest else 'fehlt'
    if found and found != version:
        print(f'{name}: {found}, erwartet {version}')
"@
if ($LASTEXITCODE -ne 0 -or $drift) {
    throw "Pakete weichen ab. Installation: pip install --require-hashes -r requirements/dev.txt`n$($drift -join "`n")"
}

# 3) PyInstaller-Lauf. stderr ist NICHT umgeleitet -- PyInstaller
# schreibt INFO-Logs dorthin, die wollen wir lesbar haben; Exit-Code
# bleibt aussagekraeftig.
Write-Host "[3/4] PyInstaller-Lauf (--onedir, spec-driven)..."
& pyinstaller --noconfirm --clean texturescaler-backend.spec
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller fehlgeschlagen (Exit $LASTEXITCODE)."
}

# 4) Move nach src-tauri/binaries/texturescaler-backend/.
# Tauri zieht den Inhalt ueber bundle.resources ins MSI; die Rust-Seite
# (backend.rs) loest die Binary relativ zu app.path().resource_dir() auf.
$src = "dist/texturescaler-backend"
$dst = "src-tauri/binaries/texturescaler-backend"

if (-not (Test-Path $src)) {
    throw "PyInstaller-Output fehlt unter $src."
}

Write-Host "[4/4] Verschiebe $src -> $dst ..."
if (Test-Path $dst) {
    Remove-Item -Recurse -Force $dst
}
$parent = Split-Path $dst -Parent
if (-not (Test-Path $parent)) {
    New-Item -ItemType Directory -Force -Path $parent | Out-Null
}
Move-Item $src $dst

Write-Host "Sidecar-Build OK -> $dst"
