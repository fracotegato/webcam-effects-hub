# One-line installer:
#   irm https://raw.githubusercontent.com/fracotegato/webcam-effects-hub/main/install.ps1 | iex
# Gets the hub (git clone if git exists, otherwise a zip download) and runs setup.ps1.
param([string]$Dir = (Join-Path $HOME 'webcam-effects-hub'))
$ErrorActionPreference = 'Stop'
$repo = 'https://github.com/fracotegato/webcam-effects-hub'

if (Test-Path (Join-Path $Dir 'setup.ps1')) {
    Write-Host "[install] Already in $Dir - updating."
    if ((Test-Path (Join-Path $Dir '.git')) -and (Get-Command git -ErrorAction SilentlyContinue)) {
        git -C $Dir pull --ff-only
        git -C $Dir submodule update --init --recursive
    }
} elseif (Get-Command git -ErrorAction SilentlyContinue) {
    Write-Host "[install] Cloning into $Dir ..."
    git clone --recurse-submodules "$repo.git" $Dir
} else {
    Write-Host "[install] git not found - downloading the zip into $Dir ..."
    $tmp = Join-Path ([IO.Path]::GetTempPath()) ("hub-" + [guid]::NewGuid())
    New-Item -ItemType Directory -Path $tmp | Out-Null
    Invoke-WebRequest "$repo/archive/refs/heads/main.zip" -OutFile (Join-Path $tmp 'hub.zip')
    Expand-Archive (Join-Path $tmp 'hub.zip') -DestinationPath $tmp
    Move-Item (Join-Path $tmp 'webcam-effects-hub-main') $Dir
    Remove-Item $tmp -Recurse -Force
}
powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Dir 'setup.ps1')
