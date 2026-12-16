"""Renders the real hub panel (core/hub_main.Panel) in a few states, without a camera, for the tutorial page (docs/img).

    .venvs\\vanish\\Scripts\\python.exe tools\\render_docs_images.py
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))

import cv2  # noqa: E402
from PIL import Image  # noqa: E402

from core import hub_main  # noqa: E402
from core.catalog import build_entries  # noqa: E402


class FakeBroker:
    """Just enough of core.broker.Broker for Panel.draw()."""

    def __init__(self, entries):
        self.entries = entries
        self.preview = True
        self.active = self.starting = None

    def status(self):
        return {"active": self.active, "starting": self.starting, "preview": self.preview, "message": "",
                "vcam_error": "", "camera_ok": True, "device": "OBS Virtual Camera", "out_fps": 30.0,
                "cam_fps": 30.0, "source": "app" if self.active else "camera"}


def find(entries, app_id, mode):
    return next(e for e in entries if e.app_id == app_id and e.mode == mode)


def main() -> None:
    out = HUB / "docs" / "img"
    out.mkdir(parents=True, exist_ok=True)
    entries = build_entries(json.loads((HUB / "apps.json").read_text(encoding="utf-8")))
    broker = FakeBroker(entries)
    panel = hub_main.Panel(broker)
    goku, gojo = find(entries, "vanish", "goku"), find(entries, "memes", "gojo")
    states = {
        "panel-camera": dict(),
        "panel-effect": dict(active=goku),
        "panel-switching": dict(active=goku, starting=gojo),
        "panel-preview-off": dict(active=goku, preview=False),
    }
    for name, state in states.items():
        broker.active, broker.starting, broker.preview = state.get("active"), state.get("starting"), state.get("preview", True)
        cv2.imwrite(str(out / f"{name}.png"), panel.draw())
    for icon in sorted((HUB / "icons").glob("*.ico")):
        image = Image.open(icon)
        best = max(image.ico.sizes()) if hasattr(image, "ico") else image.size
        image.size = best
        image.load()
        image.convert("RGBA").resize((128, 128)).save(out / f"{icon.stem}.png")
    print("written:", ", ".join(sorted(p.name for p in out.iterdir())))


if __name__ == "__main__":
    main()
