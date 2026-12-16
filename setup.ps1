# Webcam Effects Hub - one-click setup for Windows (double-click setup.bat).
# Installs what is missing (Python 3.14, OBS Studio's virtual camera), downloads the apps,
# creates one environment per app, adds a Desktop shortcut and runs a health check.
$ErrorActionPreference = 'Stop'
Set-Location $PSScriptRoot

function Say($text)  { Write-Host "[setup] $text" -ForegroundColor Cyan }
function Refresh-Path {
    $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
}
function Find-Python {
    foreach ($version in '3.14', '3.13') {
        try {
            $found = & py "-$version" -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $found) { return ($found | Select-Object -First 1).Trim() }
        } catch { }
    }
    foreach ($candidate in "$env:LOCALAPPDATA\Programs\Python\Python314\python.exe", "$env:LOCALAPPDATA\Programs\Python\Python313\python.exe") {
        if (Test-Path $candidate) { return $candidate }
    }
    return $null
}
function Install-WithWinget($id, $name) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "$name is missing and winget is not available on this PC. Install $name by hand and run setup.bat again."
    }
    Say "Installing $name with winget (a Windows permission prompt may appear)..."
    winget install -e --id $id --silent --accept-package-agreements --accept-source-agreements
    Refresh-Path
}

$python = Find-Python
if (-not $python) {
    Install-WithWinget 'Python.Python.3.14' 'Python 3.14'
    $python = Find-Python
    if (-not $python) { throw 'Python was installed but is not visible yet. Close this window and run setup.bat again.' }
}
Say "Python: $python"

& $python hub.py obs | Out-Null
if ($LASTEXITCODE -ne 0) {
    Install-WithWinget 'OBSProject.OBSStudio' 'OBS Studio (provides the OBS Virtual Camera)'
    & $python hub.py obs | Out-Null
    if ($LASTEXITCODE -ne 0) {
        Write-Host '[setup] OBS Virtual Camera is still not registered. Open OBS Studio once, then run setup.bat again.' -ForegroundColor Yellow
    }
}

& $python hub.py install @args
exit $LASTEXITCODE
