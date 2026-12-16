# Builds the two release assets into dist/ (run from anywhere; also used by .github/workflows/release.yml):
#   webcam-effects-hub-portable.zip   the hub's own files only (git archive skips the app submodules)
#   WebcamEffectsHub-Setup.exe        small installer that downloads the hub and runs setup.ps1
# Neither contains the upstream apps: they are fetched from the forks when the user installs.
param([string]$Out = 'dist')
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot -Parent)
New-Item -ItemType Directory -Force $Out | Out-Null

git archive --format=zip --prefix=webcam-effects-hub/ -o (Join-Path $Out 'webcam-effects-hub-portable.zip') HEAD
if ($LASTEXITCODE -ne 0) { throw 'git archive failed' }

python -m pip install --quiet pyinstaller
if ($LASTEXITCODE -ne 0) { throw 'could not install pyinstaller' }
python -m PyInstaller --noconfirm --onefile --console --name WebcamEffectsHub-Setup `
    --icon (Join-Path $PWD 'icons\hub.ico') --distpath $Out --workpath build\pyi --specpath build\pyi installer\bootstrap.py
if ($LASTEXITCODE -ne 0) { throw 'PyInstaller failed' }

Get-ChildItem $Out | Select-Object Name, @{n = 'MB'; e = { [math]::Round($_.Length / 1MB, 1) }}
