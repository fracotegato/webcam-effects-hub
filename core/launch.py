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


MENU_EXIT_CODE = 75  # tells core/hub_main.py to show its menu again
_menu_requested = False


def install_menu_key() -> None:
    """H in any app window: make the app quit through its own Q path, then exit with MENU_EXIT_CODE."""
    import cv2
    real_wait_key = cv2.waitKey

    def wait_key(delay=0):
        global _menu_requested
        key = real_wait_key(delay)
        if key != -1 and (key & 0xFF) in (ord("h"), ord("H")):
            _menu_requested = True
            return ord("q")
        return key

    cv2.waitKey = wait_key


def start_measure(seconds: float) -> None:
    """HUB_MEASURE_SECONDS=N: print loop FPS / CPU / memory every 5 s and exit after N seconds."""
    import threading
    import time

    from core import health, robust_capture, vcam

    def run() -> None:
        t0 = last_t = time.perf_counter()
        last_cpu = time.process_time()
        last = (0, 0, 0, 0)
        while True:
            time.sleep(5)
            now, cpu = time.perf_counter(), time.process_time()
            s = vcam.stats
            cur = (s.app_frames, s.sent, s.repeated, robust_capture.RobustCapture.total_reads)
            d = [c - p for c, p in zip(cur, last)]
            dt = now - last_t
            print(f"[measure] t={now - t0:3.0f}s loop_fps={d[0] / dt:5.1f} reads/s={d[3] / dt:5.1f} "
                  f"out_fps={d[1] / dt:5.1f} repeated={100 * d[2] / d[1] if d[1] else 0:3.0f}% "
                  f"cpu={100 * (cpu - last_cpu) / dt:4.0f}% rss={health.rss_mb():.0f}MB", flush=True)
            last, last_t, last_cpu = cur, now, cpu
            if now - t0 >= seconds:
                print("[measure] done", flush=True)
                os._exit(0)

    threading.Thread(target=run, daemon=True, name="hub-measure").start()


def main(argv: list[str]) -> None:
    config = load_config()
    if not argv or argv[0] not in config["apps"]:
        raise SystemExit(f"usage: launch.py <{'|'.join(config['apps'])}> [arguments]")
    app = config["apps"][argv[0]]
    root = app_root(app)
    if not root.is_dir():
        raise SystemExit(f"App not found: {root}. Run: git submodule update --init")
    os.chdir(root)
    sys.path.insert(0, str(root))
    # e.g. VanishCam re-launches itself in a child process (to filter a MediaPipe log line). The hub's
    # layers live in this process, so such apps must run in-process.
    os.environ.update(app.get("env", {}))

    cfg = hub_config.CONFIG
    if os.environ.get("HUB_BROKER"):
        # started by the panel: the camera and the OBS output belong to the broker (core/broker.py)
        from core import appside
        appside.install(json.loads(os.environ["HUB_BROKER"]))
    else:
        from core import health, robust_capture, vcam

        robust_capture.STALL_SECONDS = cfg.health.stall_seconds
        robust_capture.install(robust_capture.Spec(
            capture_width=cfg.camera_width, capture_height=cfg.camera_height, fourcc=cfg.camera_fourcc,
            fps=cfg.fps, out_width=cfg.width, out_height=cfg.height, fit=cfg.fit))
        vcam.install(cfg)
        health.install(cfg, HUB, [sys.executable, str(HUB / "core" / "launch.py"), *argv])
    if app.get("mute") and not cfg.sound:
        mute(app["mute"])

    from core import detect_scale
    side = int(os.environ.get("HUB_DETECT_MAX_SIDE", cfg.detect_max_side))
    if detect_scale.install(side):
        print(f"[Hub] MediaPipe detection runs on frames shrunk to {side} px on the long side "
              f"(detection.max_side in hub.config.json; 0 = full size).", flush=True)

    if os.environ.get("HUB_PROFILE"):
        from core import profiling
        profiling.start(float(os.environ["HUB_PROFILE"]), os.environ.get("HUB_PROFILE_NAME", argv[0]), HUB / "logs" / "prof")
    if os.environ.get("HUB_MEASURE_SECONDS"):
        start_measure(float(os.environ["HUB_MEASURE_SECONDS"]))

    rest = argv[1:]
    pre = app.get("preselect")
    if pre and "--mode" in rest and rest.index("--mode") + 1 < len(rest):
        i = rest.index("--mode")
        mode = rest[i + 1]
        if mode not in pre["modes"]:
            raise SystemExit(f"unknown mode: {mode}; available: {pre['modes']}")
        del rest[i:i + 2]
        # the app's own start menu is bypassed: its chooser function returns the requested mode
        setattr(__import__(pre["module"]), pre["attr"], lambda *a, **k: mode)

    entry = root / app["entry"]
    sys.argv = [str(entry), *app_arguments(app, cfg, rest)]
    if os.environ.get("HUB_SUPERVISED") == "1":
        install_menu_key()
        print("[Hub] H: hub menu (switch app). N/B/1-9: switch effect inside the app, if supported.", flush=True)
    code = 0
    try:
        runpy.run_path(str(entry), run_name="__main__")
    except SystemExit as exit_request:
        code = exit_request.code
    if _menu_requested:
        raise SystemExit(MENU_EXIT_CODE)
    if code not in (None, 0):
        raise SystemExit(code)


if __name__ == "__main__":
    main(sys.argv[1:])
