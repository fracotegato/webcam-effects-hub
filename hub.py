"""Webcam Effects Hub - setup helper.

    python hub.py install              everything: fetch the apps, create the venvs, Desktop shortcut, health check
    python hub.py doctor [--camera]    check Python, apps, venvs, OBS Virtual Camera (and optionally the webcam)
    python hub.py fetch [app ...]      get the app sources (git submodules, or a zip download without git)
    python hub.py setup [app ...]      create one venv per app and install its requirements
    python hub.py shortcuts            ONE Desktop shortcut (with icon) opening the menu of every effect
    python hub.py shortcuts --all [app ...]  one shortcut per effect instead (the old layout)
    python hub.py menu                 open the menu of every effect from the terminal
    python hub.py run <app> [args]     run an app (same as the shortcuts do)
    python hub.py list                 show the bundled apps
    python hub.py obs                  exit code 0 if the OBS Virtual Camera is installed

`install` skips the Desktop shortcut with --no-shortcuts (or HUB_NO_SHORTCUTS=1).
Each app keeps its own virtualenv in .venvs/<app> because their pinned library versions differ.
Tested with Python 3.14; 3.13 is accepted too.
"""
from __future__ import annotations

import configparser
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

HUB = Path(__file__).resolve().parent
CONFIG = json.loads((HUB / "apps.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(HUB))
from core.launch import app_root  # noqa: E402

PYTHONS = ("3.14", "3.13")
OBS_VCAM_CLSID = "{A3FCE0F5-3493-419F-958A-ABA1250EC20B}"   # "OBS Virtual Camera" DirectShow filter


def venv_python(app_id: str) -> Path:
    return HUB / ".venvs" / app_id / "Scripts" / "python.exe"


def pick(names: list[str]) -> list[str]:
    names = names or list(CONFIG["apps"])
    unknown = [n for n in names if n not in CONFIG["apps"]]
    if unknown:
        raise SystemExit(f"unknown apps: {unknown}; available: {list(CONFIG['apps'])}")
    return names


# ---------------------------------------------------------------- Python / OBS

def find_python() -> list[str]:
    """argv prefix of a supported Python: the one running this script, else one found through the `py` launcher."""
    if "%d.%d" % tuple(sys.version_info[:2]) in PYTHONS:
        return [sys.executable]
    for version in PYTHONS:
        try:
            done = subprocess.run(["py", f"-{version}", "-c", "import sys"], capture_output=True)
        except FileNotFoundError:
            break
        if done.returncode == 0:
            return ["py", f"-{version}"]
    raise SystemExit(f"Python {' or '.join(PYTHONS)} was not found. Run setup.bat (it installs it), "
                     "or install it yourself: winget install Python.Python.3.14")


def obs_virtualcam_installed() -> bool:
    """True if the 'OBS Virtual Camera' DirectShow filter is registered (installing OBS Studio does that)."""
    for view in ("/reg:64", "/reg:32"):
        done = subprocess.run(["reg", "query", rf"HKCR\CLSID\{OBS_VCAM_CLSID}", view], capture_output=True)
        if done.returncode == 0:
            return True
    return False


# ---------------------------------------------------------------- app sources

def submodule_urls() -> dict[str, str]:
    """{path: url} from .gitmodules, e.g. {'apps/vanish_webcam': 'https://github.com/<you>/vanish_webcam.git'}."""
    parser = configparser.ConfigParser()
    parser.read(HUB / ".gitmodules", encoding="utf-8")
    return {parser[s]["path"]: parser[s]["url"] for s in parser.sections() if "path" in parser[s] and "url" in parser[s]}


def apps_missing(names: list[str] | None = None) -> list[str]:
    return [i for i in pick(names or []) if not (app_root(CONFIG["apps"][i]) / CONFIG["apps"][i]["entry"]).is_file()]


def extract_zip(archive: Path, dest: Path) -> None:
    """Extract a GitHub source zip (one top-level folder `<repo>-<branch>/`) so that its content lands in dest."""
    with tempfile.TemporaryDirectory() as tmp:
        with zipfile.ZipFile(archive) as z:
            z.extractall(tmp)
        tops = [p for p in Path(tmp).iterdir()]
        src = tops[0] if len(tops) == 1 and tops[0].is_dir() else Path(tmp)
        if dest.exists():
            shutil.rmtree(dest)
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(src), str(dest))


def download_app(app_id: str, url: str) -> None:
    """No git available: download the default branch of the app's repo as a zip."""
    repo = re.sub(r"\.git$", "", url)
    print(f"[hub] {app_id}: downloading {repo} ...")
    with tempfile.TemporaryDirectory() as tmp:
        archive = Path(tmp) / "app.zip"
        request = urllib.request.Request(f"{repo}/archive/HEAD.zip", headers={"User-Agent": "webcam-effects-hub-setup"})
        with urllib.request.urlopen(request, timeout=120) as reply, open(archive, "wb") as out:
            shutil.copyfileobj(reply, out)
        extract_zip(archive, app_root(CONFIG["apps"][app_id]))


def fetch(names: list[str]) -> None:
    missing = apps_missing(names)
    if not missing:
        print("[hub] app sources: already present.")
        return
    if (HUB / ".git").exists() and shutil.which("git"):
        paths = [f"apps/{CONFIG['apps'][i]['dir']}" for i in missing]
        print(f"[hub] git submodule update --init: {', '.join(paths)}")
        subprocess.run(["git", "submodule", "update", "--init", "--recursive", "--", *paths], cwd=HUB, check=False)
        missing = apps_missing(names)
    urls = submodule_urls()
    for app_id in missing:
        url = urls.get(f"apps/{CONFIG['apps'][app_id]['dir']}")
        if not url:
            raise SystemExit(f"[hub] no source URL for {app_id} in .gitmodules")
        download_app(app_id, url)
    left = apps_missing(names)
    if left:
        raise SystemExit(f"[hub] could not get the sources of: {', '.join(left)}")


# ---------------------------------------------------------------- venvs and shortcuts

def adapted_requirements(app_id: str, app: dict) -> Path:
    """Copy of the app's requirements with replacements (e.g. pygame -> pygame-ce on Python 3.14)."""
    src = app_root(app) / app["requirements"]
    out = HUB / ".venvs" / app_id / "requirements.hub.txt"
    lines = []
    for line in src.read_text(encoding="utf-8").splitlines():
        name = re.split(r"[<>=!~ ;\[]", line.strip(), maxsplit=1)[0].lower()
        if name in CONFIG["pip_replace"]:
            line = CONFIG["pip_replace"][name]
        lines.append(line)
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return out


def setup(names: list[str]) -> None:
    for app_id in pick(names):
        app = CONFIG["apps"][app_id]
        py = venv_python(app_id)
        if not py.exists():
            subprocess.run([*find_python(), "-m", "venv", str(py.parent.parent)], check=True)
        req = adapted_requirements(app_id, app)
        subprocess.run([str(py), "-m", "pip", "install", "--upgrade", "pip"], check=True)
        subprocess.run([str(py), "-m", "pip", "install", "-r", str(req)], check=True)
        print(f"[hub] {app['name']}: ready ({py})")


def hub_shortcut() -> None:
    """The single entry point: core/hub_main.py (menu of all effects), run with any app's venv (they all have cv2)."""
    app_id = next(iter(CONFIG["apps"]))
    ps = [
        "$ws = New-Object -ComObject WScript.Shell",
        "$desk = [Environment]::GetFolderPath('Desktop')",
        "$s = $ws.CreateShortcut(\"$desk\\Webcam Effects Hub.lnk\")",
        f"$s.TargetPath = '{venv_python(app_id)}'",
        f"$s.Arguments = '\"{HUB / 'core' / 'hub_main.py'}\"'",
        f"$s.WorkingDirectory = '{HUB}'",
        f"$s.IconLocation = '{HUB / 'icons' / 'hub.ico'},0'",
        "$s.Description = 'Webcam Effects Hub - todos os efeitos num so atalho'",
        "$s.Save()",
    ]
    subprocess.run(["powershell", "-NoProfile", "-Command", "; ".join(ps)], check=True)
    print("[hub] 'Webcam Effects Hub' shortcut created on the Desktop.")


def shortcuts(names: list[str]) -> None:
    ps = ["$ws = New-Object -ComObject WScript.Shell", "$desk = [Environment]::GetFolderPath('Desktop')"]
    for app_id in pick(names):
        app = CONFIG["apps"][app_id]
        for sc in app["shortcuts"]:
            args = " ".join([f'"{HUB / "core" / "launch.py"}"', app_id, *sc["args"]])
            ps += [
                f"$s = $ws.CreateShortcut(\"$desk\\{sc['name']}.lnk\")",
                f"$s.TargetPath = '{venv_python(app_id)}'",
                f"$s.Arguments = '{args}'",
                f"$s.WorkingDirectory = '{HUB}'",
                f"$s.IconLocation = '{HUB / 'icons' / sc['icon']},0'",
                f"$s.Description = '{sc['name']}'",
                "$s.Save()",
            ]
    subprocess.run(["powershell", "-NoProfile", "-Command", "; ".join(ps)], check=True)
    print("[hub] Shortcuts created on the Desktop.")


# ---------------------------------------------------------------- doctor / install

CAMERA_PROBE = """
import cv2, json, sys, time
cap = cv2.VideoCapture({index}, cv2.CAP_DSHOW)
cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*"MJPG"))
cap.set(cv2.CAP_PROP_FRAME_WIDTH, {w}); cap.set(cv2.CAP_PROP_FRAME_HEIGHT, {h}); cap.set(cv2.CAP_PROP_FPS, {fps})
frame = None
for _ in range(15):
    ok, frame = cap.read()
t, n = time.time(), 0
while time.time() - t < 2:
    n += bool(cap.read()[0])
print(json.dumps([frame is not None and frame.shape[1], frame is not None and frame.shape[0], round(n / 2)]))
"""


def doctor(check_camera: bool = False) -> int:
    """Print one OK/FAIL line per check; returns the number of failures."""
    failures = 0

    def line(ok: bool, text: str, hint: str = "") -> None:
        nonlocal failures
        failures += not ok
        print(("[ OK ] " if ok else "[FAIL] ") + text + ("" if ok or not hint else f"\n       -> {hint}"))

    line(os.name == "nt", "Windows")
    try:
        line(True, "Python: " + " ".join(find_python()))
    except SystemExit as error:
        line(False, "Python 3.14/3.13", str(error))
    line(obs_virtualcam_installed(), "OBS Virtual Camera installed",
         "install OBS Studio (winget install OBSProject.OBSStudio) - it registers the virtual camera")
    for app_id in CONFIG["apps"]:
        app = CONFIG["apps"][app_id]
        if app_id in apps_missing([app_id]):
            line(False, f"{app['name']}: sources", "python hub.py fetch")
            continue
        py = venv_python(app_id)
        if not py.exists():
            line(False, f"{app['name']}: environment", "python hub.py setup")
            continue
        imports = ", ".join(app.get("imports", ["cv2", "numpy", "pyvirtualcam"]))
        done = subprocess.run([str(py), "-c", f"import {imports}"], capture_output=True, text=True)
        line(done.returncode == 0, f"{app['name']}: sources + environment ({imports})",
             (done.stderr.strip().splitlines() or ["python hub.py setup"])[-1])
    if check_camera and venv_python(next(iter(CONFIG["apps"]))).exists():
        from core import hub_config
        cfg = hub_config.CONFIG
        code = CAMERA_PROBE.format(index=cfg.camera_index, w=cfg.camera_width, h=cfg.camera_height, fps=cfg.fps)
        done = subprocess.run([str(venv_python(next(iter(CONFIG["apps"])))), "-c", code], capture_output=True, text=True)
        try:
            w, h, fps = json.loads(done.stdout.strip().splitlines()[-1])
            line(bool(w) and fps > 5, f"Webcam {cfg.camera_index}: asked {cfg.camera_width}x{cfg.camera_height}, got {w}x{h} at {fps} fps",
                 "close other apps using the camera, or change camera.index in hub.local.json")
        except (ValueError, IndexError):
            line(False, f"Webcam {cfg.camera_index}", "close other apps using the camera, or change camera.index in hub.local.json")
    elif not check_camera:
        print("[ -- ] webcam not tested (python hub.py doctor --camera tests it; it switches the camera on for 3 s)")
    print("\nAll good." if not failures else f"\n{failures} problem(s) found - see the lines marked [FAIL].")
    return failures


def install(rest: list[str]) -> int:
    fetch([])
    setup([])
    if "--no-shortcuts" not in rest and not os.environ.get("HUB_NO_SHORTCUTS"):
        hub_shortcut()
    failures = doctor()
    if not failures:
        print("\nDone. Open 'Webcam Effects Hub' on the Desktop (or: python hub.py menu).\n"
              "Teams/Zoom/OBS Studio: pick 'OBS Virtual Camera' as the camera. Stop OBS's own Virtual Camera first.")
    return failures


def main(argv: list[str]) -> int:
    cmd, rest = (argv[0], argv[1:]) if argv else ("list", [])
    if cmd == "install":
        return install(rest)
    if cmd == "doctor":
        return 1 if doctor("--camera" in rest) else 0
    if cmd == "fetch":
        fetch(rest)
    elif cmd == "obs":
        installed = obs_virtualcam_installed()
        print("OBS Virtual Camera: " + ("installed" if installed else "not installed"))
        return 0 if installed else 1
    elif cmd == "setup":
        setup(rest)
    elif cmd == "shortcuts":
        if "--all" in rest:
            shortcuts([n for n in rest if n != "--all"])
        else:
            hub_shortcut()
    elif cmd == "menu":
        subprocess.run([str(venv_python(next(iter(CONFIG["apps"])))), str(HUB / "core" / "hub_main.py")])
    elif cmd == "run" and rest:
        subprocess.run([str(venv_python(rest[0])), str(HUB / "core" / "launch.py"), *rest])
    elif cmd == "list":
        for app_id, app in CONFIG["apps"].items():
            print(f"{app_id:8} {app['name']:34} {app['upstream']}")
    else:
        raise SystemExit(__doc__)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
