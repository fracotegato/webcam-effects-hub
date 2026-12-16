"""Run one of the bundled apps unmodified, with a self-healing webcam and no sound.

    python core/launch.py <app-id> [app arguments...]

The app's own code is never edited: we put its folder on sys.path, replace
cv2.VideoCapture with RobustCapture, mute its sound module, then run its entry script.
"""
from __future__ import annotations

import json
import os
import runpy
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))


def load_config() -> dict:
    return json.loads((HUB / "apps.json").read_text(encoding="utf-8"))


def app_root(app: dict) -> Path:
    return Path(os.environ.get("HUB_APPS_DIR", HUB / "apps")) / app["dir"]


def mute(module_name: str) -> None:
    module = __import__(module_name)
    cls = module.VanishSound
    cls.__init__ = lambda self, *a, **k: setattr(self, "path", a[0] if a else None)
    cls.play = lambda self, *a, **k: None
    cls.stop = lambda self, *a, **k: None
    cls.close = lambda self, *a, **k: None


def main(argv: list[str]) -> None:
    config = load_config()
    if not argv or argv[0] not in config["apps"]:
        raise SystemExit(f"uso: launch.py <{'|'.join(config['apps'])}> [argomenti]")
    app = config["apps"][argv[0]]
    root = app_root(app)
    if not root.is_dir():
        raise SystemExit(f"App non trovata: {root}. Esegui: git submodule update --init")
    os.chdir(root)
    sys.path.insert(0, str(root))

    from core import robust_capture
    robust_capture.install()
    if app.get("mute"):
        mute(app["mute"])

    entry = root / app["entry"]
    sys.argv = [str(entry), *app.get("args", []), *argv[1:]]
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
