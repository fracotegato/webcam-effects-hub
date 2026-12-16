"""Run one of the bundled apps with the shared camera, output and health layers.

    python core/launch.py <app-id> [app arguments...]

Apps are started through their own entry script. The hub puts its layers underneath them:
  * cv2.VideoCapture      -> robust_capture.RobustCapture (self-healing, configured geometry)
  * pyvirtualcam.Camera   -> vcam.PacedCamera (constant size and FPS)
  * health watchdog       -> restart on hang, health log
  * sound                 -> muted unless "sound": true in the configuration
"""
from __future__ import annotations

import json
import os
import runpy
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))
sys.path.insert(1, str(HUB / "core"))  # lets the apps ``import hub_config``

from core import hub_config  # noqa: E402

sys.modules["hub_config"] = hub_config  # one shared instance for the apps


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


def app_arguments(app: dict, cfg, extra: list[str]) -> list[str]:
    """Arguments the shared configuration adds, unless the user passed the same flag."""
    args = list(extra)
    for key, flag in app.get("size_args", {}).items():
        if flag not in args:
            args += [flag, str(getattr(cfg, key))]
    if app.get("mute_arg") and not cfg.sound and app["mute_arg"] not in args:
        args.append(app["mute_arg"])
    return args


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

    cfg = hub_config.CONFIG
    from core import health, robust_capture, vcam

    robust_capture.STALL_SECONDS = cfg.health.stall_seconds
    robust_capture.install(robust_capture.Spec(
        capture_width=cfg.camera_width, capture_height=cfg.camera_height, fourcc=cfg.camera_fourcc,
        fps=cfg.fps, out_width=cfg.width, out_height=cfg.height, fit=cfg.fit))
    vcam.install(cfg)
    health.install(cfg, HUB, [sys.executable, str(HUB / "core" / "launch.py"), *argv])
    if app.get("mute") and not cfg.sound:
        mute(app["mute"])

    entry = root / app["entry"]
    sys.argv = [str(entry), *app_arguments(app, cfg, argv[1:])]
    runpy.run_path(str(entry), run_name="__main__")


if __name__ == "__main__":
    main(sys.argv[1:])
