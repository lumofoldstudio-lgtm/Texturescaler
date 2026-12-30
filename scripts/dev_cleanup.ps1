<#
.SYNOPSIS
    Zeigt, wer die Dev-Ports 8000 (Python-Backend) und 5173 (Vite) belegt.
    Mit -Stop werden Prozesse DIESES Projektordners beendet.

.DESCRIPTION
    Im Dev-Modus laufen Backend und Vite unabhaengig von der App. Nach einem
    unsauberen Ende halten sie die Ports, und der naechste Start scheitert mit
    ``EADDRINUSE`` bzw. ``WinError 10048``.

    Ohne Schalter aendert das Script nichts. Mit -Stop beendet es einen
    Prozess nur, wenn beides stimmt:
      * er (oder der Prozess, der ihn gestartet hat) liegt in diesem Ordner,
      * seine Kommandozeile passt zur Rolle (backend.main bzw. vite).
    Alles andere wird nur angezeigt.

.EXAMPLE
    npm run cleanup
    npm run cleanup -- -Stop
#>
param([switch]$Stop)

$ErrorActionPreference = 'Stop'
$root = (Split-Path -Parent $PSScriptRoot).TrimEnd('\') + '\'

function Get-ProcessInfo {
    param([int]$Id)
    Get-CimInstance Win32_Process -Filter "ProcessId=$Id" -ErrorAction SilentlyContinue
}

function Get-RealParent {
    param($Process)
    $parent = Get-ProcessInfo -Id $Process.ParentProcessId
    # Windows vergibt Prozessnummern neu: Eltern muessen aelter sein.
    if ($null -ne $parent -and $parent.CreationDate -le $Process.CreationDate) { $parent }
}

function Test-InProject {
    param($Process)
    foreach ($text in @($Process.ExecutablePath, $Process.CommandLine)) {
        if ($text -and $text.IndexOf($root, [StringComparison]::OrdinalIgnoreCase) -ge 0) {
            return $true
        }
    }
    return $false
}

function Resolve-Port {
    param([int]$Port, [string]$Role, [string]$Pattern)

    $listeners = Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue |
        Select-Object -ExpandProperty OwningProcess -Unique
    if (-not $listeners) {
        Write-Host "[$Role] Port $Port ist frei."
        return
    }
    foreach ($id in $listeners) {
        $process = Get-ProcessInfo -Id $id
        if ($null -eq $process) { continue }
        Write-Host "[$Role] Port $Port belegt: PID $id, $($process.Name)"
        Write-Host "    $($process.CommandLine)"

        # Der venv-Starter ruft das eigentliche Python als Kindprozess auf.
        $parent = Get-RealParent -Process $process
        $own = (Test-InProject $process) -or ($null -ne $parent -and (Test-InProject $parent))
        if (-not $own -or $process.CommandLine -notmatch $Pattern) {
            Write-Host "    Gehoert nicht erkennbar zu diesem Projekt und bleibt unberuehrt."
            continue
        }
        if (-not $Stop) {
            Write-Host "    Gehoert zu diesem Projekt. Beenden mit: npm run cleanup -- -Stop"
            continue
        }
        $children = Get-CimInstance Win32_Process -Filter "ParentProcessId=$id" |
            Where-Object { $_.CreationDate -ge $process.CreationDate -and (Test-InProject $_) }
        foreach ($item in @($process) + @($children)) {
            Stop-Process -Id $item.ProcessId -Force -ErrorAction SilentlyContinue
            Write-Host "    Beendet: PID $($item.ProcessId), $($item.Name)"
        }
    }
}

Resolve-Port -Port 8000 -Role 'Backend' -Pattern 'backend\.main'
Resolve-Port -Port 5173 -Role 'Vite' -Pattern 'vite'
