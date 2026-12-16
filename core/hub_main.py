"""Webcam Effects Hub: one entry point for every effect of every app.

    python core/hub_main.py

Shows one menu with all the effects. Choosing one starts its app (in its own virtualenv, through
core/launch.py). Inside an app:
  N / B / 1-9  switch effect inside the app without closing the camera (VanishCam, GTA, Memes)
  H            back to this menu to pick an effect of any other app (the app closes, the next opens)
  Q / Esc      quit
Apps can not share one process (their pinned library versions differ), so changing app restarts the
webcam and the OBS output for a few seconds; changing effect inside an app does not.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
MENU_EXIT_CODE = 75  # core/launch.py exits with it when H was pressed
KEYS = "123456789abcdefghijklmnopqrstuvwxyz"
TITLE = "Webcam Effects Hub"

CARD_W, CARD_H, GAP, HEAD_H, TOP = 220, 64, 12, 34, 74


@dataclass(frozen=True)
class Entry:
    app_id: str
    app_name: str
    label: str
    args: tuple
    icon: str


def build_entries(config: dict) -> list[Entry]:
    """One entry per effect: the shortcut that names a mode, or the only shortcut of a single-mode app."""
    entries = []
    for app_id, app in config["apps"].items():
        shortcuts = app["shortcuts"]
        for sc in [s for s in shortcuts if s["args"]] or shortcuts:
            name = sc["name"]
            if " - " in name:
                label = name.split(" - ", 1)[1]
            elif "(" in name:       # "CrowVanishCam (Itachi Genjutsu)" -> "Itachi Genjutsu"
                label = name[name.index("(")+1:name.rindex(")")]
            else:
                label = name
            entries.append(Entry(app_id, app["name"].split(" (")[0], label, tuple(sc["args"]), sc["icon"]))
    return entries


def layout(entries: list[Entry]):
    """[(entry, key, (x1, y1, x2, y2))] with one column per app, plus the window size."""
    columns: dict[str, list[Entry]] = {}
    for entry in entries:
        columns.setdefault(entry.app_id, []).append(entry)
    cells, index = [], 0
    for col, items in enumerate(columns.values()):
        x = GAP + col*(CARD_W+GAP)
        for row, entry in enumerate(items):
            y = TOP + HEAD_H + row*(CARD_H+GAP)
            cells.append((entry, KEYS[index], (x, y, x+CARD_W, y+CARD_H)))
            index += 1
    width = GAP + len(columns)*(CARD_W+GAP)
    height = TOP + HEAD_H + max(len(v) for v in columns.values())*(CARD_H+GAP) + 44
    return cells, width, height


def entry_for_key(cells, key: int):
    char = chr(key).lower() if 0 <= key < 256 else ""
    return next((cell[0] for cell in cells if cell[1] == char), None)


def entry_at(cells, x: int, y: int):
    return next((cell[0] for cell in cells if cell[2][0] <= x < cell[2][2] and cell[2][1] <= y < cell[2][3]), None)


def venv_python(app_id: str) -> Path:
    return HUB / ".venvs" / app_id / "Scripts" / "python.exe"


def command_for(entry: Entry) -> list[str]:
    return [str(venv_python(entry.app_id)), str(HUB / "core" / "launch.py"), entry.app_id, *entry.args]


def run_effect(entry: Entry) -> int:
    env = {**os.environ, "HUB_SUPERVISED": "1"}
    return subprocess.call(command_for(entry), env=env, cwd=str(HUB))


def load_icon(name: str, size: int):
    """Icon as a BGR+alpha array, or None when Pillow / the file is missing."""
    try:
        import numpy as np
        from PIL import Image
        image = Image.open(HUB / "icons" / name).convert("RGBA").resize((size, size))
        rgba = np.asarray(image)
        return rgba[:, :, [2, 1, 0, 3]]
    except Exception:
        return None


def choose(entries: list[Entry], status: str = "") -> Entry | None:
    import cv2
    import numpy as np

    cells, width, height = layout(entries)
    icons = {name: load_icon(name, 44) for name in {e.icon for e in entries}}
    picked = [None]
    hover = [None]

    def on_mouse(event, x, y, flags, userdata):
        hit = entry_at(cells, x, y)
        hover[0] = hit
        if event == cv2.EVENT_LBUTTONUP and hit is not None:
            picked[0] = hit

    def draw():
        image = np.full((height, width, 3), (26, 29, 34), np.uint8)
        cv2.putText(image, "WEBCAM EFFECTS HUB", (GAP+6, 44), cv2.FONT_HERSHEY_SIMPLEX, .9,
                    (240, 245, 247), 2, cv2.LINE_AA)
        heads = {}
        for entry, key, (x1, y1, x2, y2) in cells:
            heads.setdefault(entry.app_id, (entry.app_name, x1))
            active = hover[0] is entry
            cv2.rectangle(image, (x1, y1), (x2, y2), (66, 74, 84) if active else (48, 54, 62), -1)
            cv2.rectangle(image, (x1, y1), (x2, y2), (150, 190, 160) if active else (111, 142, 153), 1)
            icon = icons.get(entry.icon)
            if icon is not None:
                tile = image[y1+10:y1+54, x1+10:x1+54]
                alpha = icon[:, :, 3:4].astype(np.float32)/255
                tile[:] = (icon[:, :, :3]*alpha + tile*(1-alpha)).astype(np.uint8)
            cv2.putText(image, entry.label, (x1+64, y1+30), cv2.FONT_HERSHEY_SIMPLEX, .55,
                        (240, 245, 247), 1, cv2.LINE_AA)
            cv2.putText(image, key.upper(), (x1+64, y1+52), cv2.FONT_HERSHEY_SIMPLEX, .45,
                        (150, 190, 160), 1, cv2.LINE_AA)
        for name, x in heads.values():
            cv2.putText(image, name[:26], (x, TOP+22), cv2.FONT_HERSHEY_SIMPLEX, .5,
                        (179, 195, 201), 1, cv2.LINE_AA)
        foot = status or "Clique ou tecla da carta.  Na app: N/B troca efeito, H volta aqui, Q sai.  Q/Esc: sair."
        cv2.putText(image, foot[:110], (GAP+6, height-16), cv2.FONT_HERSHEY_SIMPLEX, .45,
                    (255, 190, 120) if status else (179, 195, 201), 1, cv2.LINE_AA)
        return image

    cv2.namedWindow(TITLE, cv2.WINDOW_AUTOSIZE)
    cv2.setMouseCallback(TITLE, on_mouse)
    try:
        while picked[0] is None:
            cv2.imshow(TITLE, draw())
            key = cv2.waitKey(30) & 0xFF
            if key in (ord("q"), 27) and key != 255:
                return None
            if key != 255:
                picked[0] = entry_for_key(cells, key)
            if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:
                return None
        return picked[0]
    finally:
        cv2.destroyWindow(TITLE)


def main() -> int:
    config = json.loads((HUB / "apps.json").read_text(encoding="utf-8"))
    entries = build_entries(config)
    status = ""
    while True:
        entry = choose(entries, status)
        if entry is None:
            return 0
        status = ""
        code = run_effect(entry)
        if code == MENU_EXIT_CODE:
            continue            # H: pick another effect
        if code == 0:
            return 0            # Q / Esc in the app: done
        status = f"{entry.app_name} terminou com erro (codigo {code}). Ver a consola."
        print(f"[hub] {status}")


if __name__ == "__main__":
    raise SystemExit(main())
