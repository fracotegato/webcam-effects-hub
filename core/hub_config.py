"""One configuration for every app: output size / aspect ratio, constant FPS, camera request.

Loaded from hub.config.json, overridden by hub.local.json (git-ignored) and, for quick tests,
by the HUB_CONFIG environment variable (path to a JSON file). Apps import the module-level
constants (OUTPUT_WIDTH, ...) with a try/except ImportError so they still run standalone.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

HUB_ROOT = Path(__file__).resolve().parent.parent
FITS = ("crop", "letterbox", "stretch")


@dataclass(frozen=True)
class HealthConfig:
    stall_seconds: float = 4.0
    hang_seconds: float = 30.0
    max_restarts: int = 5
    log: bool = True


@dataclass(frozen=True)
class Config:
    width: int = 1920
    height: int = 1080
    fps: int = 30
    fit: str = "crop"
    camera_width: int = 1920
    camera_height: int = 1080
    camera_fourcc: str = "MJPG"
    camera_index: int = 0     # webcam the panel opens (HUB_CAMERA_INDEX overrides, for tests)
    preview: bool = True      # effect windows shown when the panel starts (toggle in the panel)
    health: HealthConfig = field(default_factory=HealthConfig)
    sound: bool = False
    detect_max_side: int = 0     # MediaPipe sees frames shrunk to this long side (0 = off, full size); see core/detect_scale.py

    @property
    def aspect(self) -> float:
        return self.width / self.height


def _merge(base: dict, extra: dict) -> dict:
    for key, value in extra.items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _merge(base[key], value)
        else:
            base[key] = value
    return base


def _positive_int(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value or value <= 0:
        raise ValueError(f"hub config: '{name}' must be a positive integer, got {value!r}")
    return int(value)


def _non_negative_int(name: str, value) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or int(value) != value or value < 0:
        raise ValueError(f"hub config: '{name}' must be 0 or a positive integer, got {value!r}")
    return int(value)


def from_dict(data: dict) -> Config:
    camera = data.get("camera", {})
    detection = data.get("detection", {})
    health = data.get("health", {})
    fit = data.get("fit", "crop")
    if fit not in FITS:
        raise ValueError(f"hub config: 'fit' must be one of {FITS}, got {fit!r}")
    fourcc = str(camera.get("fourcc", "MJPG"))
    if len(fourcc) != 4:
        raise ValueError(f"hub config: camera.fourcc must have 4 characters, got {fourcc!r}")
    width, height = _positive_int("width", data.get("width", 1920)), _positive_int("height", data.get("height", 1080))
    if width % 2 or height % 2:
        raise ValueError("hub config: width and height must be even (video encoders/virtual camera)")
    return Config(
        width=width,
        height=height,
        fps=_positive_int("fps", data.get("fps", 30)),
        fit=fit,
        camera_width=_positive_int("camera.width", camera.get("width", 1920)),
        camera_height=_positive_int("camera.height", camera.get("height", 1080)),
        camera_fourcc=fourcc,
        camera_index=int(camera.get("index", 0)),
        preview=bool(data.get("preview", True)),
        health=HealthConfig(
            stall_seconds=float(health.get("stall_seconds", 4)),
            hang_seconds=float(health.get("hang_seconds", 30)),
            max_restarts=int(health.get("max_restarts", 5)),
            log=bool(health.get("log", True)),
        ),
        sound=bool(data.get("sound", False)),
        detect_max_side=_non_negative_int("detection.max_side", detection.get("max_side", 0)),
    )


def load(root: Path = HUB_ROOT) -> Config:
    data: dict = {}
    paths = [root / "hub.config.json", root / "hub.local.json"]
    if os.environ.get("HUB_CONFIG"):
        paths.append(Path(os.environ["HUB_CONFIG"]))
    for path in paths:
        if path.is_file():
            _merge(data, json.loads(path.read_text(encoding="utf-8")))
    return from_dict(data)


CONFIG = load()
OUTPUT_WIDTH = CONFIG.width
OUTPUT_HEIGHT = CONFIG.height
FPS = CONFIG.fps
CAPTURE_WIDTH = CONFIG.camera_width
CAPTURE_HEIGHT = CONFIG.camera_height
