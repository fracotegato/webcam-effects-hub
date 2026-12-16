"""Webcam Effects Hub - Setup.exe

Small installer (standard library only). It downloads the hub - which contains only its own code, never the
upstream apps - into %LOCALAPPDATA%\\Webcam Effects Hub (or --dir), then runs its setup.ps1, which installs Python 3.14 and
OBS Studio if they are missing, downloads the four apps, builds one environment per app and adds the Desktop shortcut.
Running it again updates the hub files and keeps the apps, environments and hub.local.json.

    WebcamEffectsHub-Setup.exe [--dir FOLDER] [--ref BRANCH_OR_TAG] [--no-setup]
"""
from __future__ import annotations

import argparse
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

REPO = "https://github.com/fracotegato/webcam-effects-hub"


def default_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA", str(Path.home()))) / "Webcam Effects Hub"


def download(ref: str, target: Path) -> None:
    kind = "tags" if ref.startswith("v") and ref[1:2].isdigit() else "heads"
    url = f"{REPO}/archive/refs/{kind}/{ref}.zip"
    print(f"Downloading {url}")
    request = urllib.request.Request(url, headers={"User-Agent": "webcam-effects-hub-setup"})
    with urllib.request.urlopen(request, timeout=120) as reply, open(target, "wb") as out:
        shutil.copyfileobj(reply, out)


def install_files(archive: Path, dest: Path) -> None:
    """Unpack the hub over dest (GitHub zips have one top-level folder); apps/, .venvs/ and local settings are not in it."""
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        tops = list(Path(tmp).iterdir())
        src = tops[0] if len(tops) == 1 and tops[0].is_dir() else Path(tmp)
        shutil.copytree(src, dest, dirs_exist_ok=True)


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Install Webcam Effects Hub.")
    parser.add_argument("--dir", type=Path, default=default_dir(), help="install folder (default: %(default)s)")
    parser.add_argument("--ref", default="main", help="branch or tag to install (default: main)")
    parser.add_argument("--no-setup", action="store_true", help="only download the files, do not run setup.ps1")
    args = parser.parse_args(argv)

    args.dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "hub.zip"
        download(args.ref, archive)
        install_files(archive, args.dir)
    print(f"Hub files are in {args.dir}")
    if args.no_setup:
        return 0
    code = subprocess.run(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", str(args.dir / "setup.ps1")]).returncode
    print("\nFinished." if code == 0 else f"\nSetup ended with problems (exit code {code}); scroll up for the lines marked [FAIL].")
    return code


if __name__ == "__main__":
    result = main(sys.argv[1:])
    if sys.stdin and sys.stdin.isatty() and "--no-setup" not in sys.argv:
        input("Press Enter to close...")
    sys.exit(result)
