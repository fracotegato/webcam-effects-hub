"""Webcam Effects Hub - setup helper.

    python hub.py setup [app ...]      create one venv per app and install its requirements
    python hub.py shortcuts            ONE Desktop shortcut (with icon) opening the menu of every effect
    python hub.py shortcuts --all [app ...]  one shortcut per effect instead (the old layout)
    python hub.py menu                 open the menu of every effect from the terminal
    python hub.py run <app> [args]     run an app (same as the shortcuts do)
    python hub.py list                 show the bundled apps

Each app keeps its own virtualenv in .venvs/<app> because their pinned library versions differ.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent
CONFIG = json.loads((HUB / "apps.json").read_text(encoding="utf-8"))
sys.path.insert(0, str(HUB))
from core.launch import app_root  # noqa: E402


def venv_python(app_id: str) -> Path:
    return HUB / ".venvs" / app_id / "Scripts" / "python.exe"


def pick(names: list[str]) -> list[str]:
    names = names or list(CONFIG["apps"])
    unknown = [n for n in names if n not in CONFIG["apps"]]
    if unknown:
        raise SystemExit(f"unknown apps: {unknown}; available: {list(CONFIG['apps'])}")
    return names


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
            subprocess.run(["py", f"-{CONFIG['python']}", "-m", "venv", str(py.parent.parent)], check=True)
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


def main(argv: list[str]) -> None:
    cmd, rest = (argv[0], argv[1:]) if argv else ("list", [])
    if cmd == "setup":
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


if __name__ == "__main__":
    main(sys.argv[1:])
