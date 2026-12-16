"""Webcam Effects Hub: an always-open panel to switch effects without the picture ever stopping.

    python core/hub_main.py

The panel owns the webcam and the OBS Virtual Camera (core/broker.py), so Teams / Zoom / OBS keep a live
picture while you switch: effects of the same app switch inside it, a different app is started next to the
running one and takes over the output as soon as it has a frame. With no effect the plain camera is shown.

  click / key on a card   show that effect        0   plain camera (no effect)
  P                       show / hide the effect preview windows (the effect keeps running hidden)
  SPACE V R M F L         sent to the running effect (trigger, preview-only actions, mirror, fullscreen...)
  Q / Esc                 quit the hub (stops the effect and releases the camera and the OBS output)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))
sys.path.insert(1, str(HUB / "core"))

from core import hub_config  # noqa: E402
from core.broker import Broker  # noqa: E402
from core.catalog import Entry, build_entries  # noqa: E402,F401

TITLE = "Webcam Effects Hub"
KEYS = "123456789abcdefghijklmnopqrstuvwxyz"   # cards; 0 = plain camera, p = preview
SEND_KEYS = (("ESPACO", " "), ("V", "v"), ("R", "r"), ("M", "m"), ("F", "f"), ("L", "l"))
CARD_W, CARD_H, GAP, HEAD_H, TOP = 220, 64, 12, 30, 96
BTN_H = 34

GREEN, AMBER, GREY, WHITE = (120, 220, 150), (60, 190, 255), (179, 195, 201), (240, 245, 247)


def layout(entries: list[Entry]) -> dict:
    """Rectangles for everything clickable, one column of cards per app."""
    columns: dict[str, list[Entry]] = {}
    for entry in entries:
        columns.setdefault(entry.app_id, []).append(entry)
    width = GAP + len(columns)*(CARD_W+GAP)
    camera = (GAP, TOP-30, width-GAP-230, TOP+6)
    preview = (width-GAP-220, TOP-30, width-GAP, TOP+6)
    cards, index = [], 0
    for col, items in enumerate(columns.values()):
        x = GAP + col*(CARD_W+GAP)
        for row, entry in enumerate(items):
            y = TOP + HEAD_H + row*(CARD_H+GAP)
            cards.append((entry, KEYS[index], (x, y, x+CARD_W, y+CARD_H)))
            index += 1
    rows = max(len(v) for v in columns.values())
    keys_y = TOP + HEAD_H + rows*(CARD_H+GAP) + 6
    bw = (width - 2*GAP - 5*8) // 6
    buttons = [(label, key, (GAP + i*(bw+8), keys_y, GAP + i*(bw+8) + bw, keys_y+BTN_H))
               for i, (label, key) in enumerate(SEND_KEYS)]
    return {"cards": cards, "camera": camera, "preview": preview, "buttons": buttons,
            "width": width, "height": keys_y + BTN_H + 60, "heads": {
                e.app_id: (e.app_name, GAP + c*(CARD_W+GAP)) for c, items in enumerate(columns.values()) for e in items[:1]}}


def hit(rect, x, y) -> bool:
    return rect[0] <= x < rect[2] and rect[1] <= y < rect[3]


def action_at(lay: dict, x: int, y: int):
    """('select', entry) | ('camera', None) | ('preview', None) | ('key', ch) | None for a click."""
    for entry, _, rect in lay["cards"]:
        if hit(rect, x, y):
            return "select", entry
    if hit(lay["camera"], x, y):
        return "camera", None
    if hit(lay["preview"], x, y):
        return "preview", None
    for _, key, rect in lay["buttons"]:
        if hit(rect, x, y):
            return "key", key
    return None


def action_for_key(lay: dict, key: int):
    """Same actions for a keypress (-1 / 255 = no key); 'quit' for Q / Esc."""
    if key in (-1, 255) or not 0 <= key < 256:
        return None
    char = chr(key).lower()
    if char == "q" or key == 27:
        return "quit", None
    if char == "0":
        return "camera", None
    if char == "p":
        return "preview", None
    for entry, card_key, _ in lay["cards"]:
        if card_key == char:
            return "select", entry
    if char in {k for _, k in SEND_KEYS}:
        return "key", char
    return None


def load_icon(name: str, size: int):
    try:
        import numpy as np
        from PIL import Image
        with Image.open(HUB / "icons" / name) as icon:
            image = icon.convert("RGBA").resize((size, size))
        return np.asarray(image)[:, :, [2, 1, 0, 3]]
    except Exception:
        return None


class Panel:
    def __init__(self, broker: Broker):
        self.broker = broker
        self.lay = layout(broker.entries)
        self.icons = {e.icon: load_icon(e.icon, 44) for e in broker.entries}
        self.hover = None

    def on_mouse(self, event, x, y, flags, userdata):
        import cv2
        self.hover = action_at(self.lay, x, y)
        if event == cv2.EVENT_LBUTTONUP and self.hover is not None:
            self.act(*self.hover)

    def act(self, kind: str, value) -> bool:
        """Perform an action; False when the panel should close."""
        if kind == "select":
            self.broker.select(value)
        elif kind == "camera":
            self.broker.select(None)
        elif kind == "preview":
            self.broker.set_preview(not self.broker.preview)
        elif kind == "key":
            self.broker.send_key(value)
        elif kind == "quit":
            return False
        return True

    def draw(self):
        import cv2
        import numpy as np
        lay, st = self.lay, self.broker.status()
        image = np.full((lay["height"], lay["width"], 3), (26, 29, 34), np.uint8)
        put = lambda text, org, scale=.5, color=WHITE, thick=1: cv2.putText(  # noqa: E731
            image, text, org, cv2.FONT_HERSHEY_SIMPLEX, scale, color, thick, cv2.LINE_AA)
        put("WEBCAM EFFECTS HUB", (GAP+6, 34), .9, WHITE, 2)
        active, starting = st["active"], st["starting"]
        if active is not None:
            put(f"A mostrar: {active.title}", (GAP+6, 62), .6, GREEN, 1)
        else:
            put("A mostrar: camera direta (sem efeito)", (GAP+6, 62), .6, GREEN, 1)
        if starting is not None and starting != active:
            put(f"a iniciar: {starting.title}...", (GAP+330, 62), .55, AMBER, 1)

        def box(rect, fill, border):
            cv2.rectangle(image, rect[:2], rect[2:], fill, -1)
            cv2.rectangle(image, rect[:2], rect[2:], border, 1)

        x1, y1, x2, y2 = lay["camera"]
        on = active is None and starting is None
        hovered = self.hover == ("camera", None)
        box(lay["camera"], (60, 76, 62) if on else (66, 74, 84) if hovered else (48, 54, 62), GREEN if on else (111, 142, 153))
        put(f"0  Camara direta (sem efeito){'   * ATIVO' if on else ''}", (x1+12, y1+23), .5, WHITE)
        x1, y1, x2, y2 = lay["preview"]
        box(lay["preview"], (60, 76, 62) if st["preview"] else (48, 54, 62), GREEN if st["preview"] else (111, 142, 153))
        put(f"P  Pre-visualizacao: {'ON' if st['preview'] else 'OFF'}", (x1+10, y1+23), .5, WHITE)

        for entry, key, rect in lay["cards"]:
            x1, y1, x2, y2 = rect
            is_active, is_starting = entry == active, entry == starting and entry != active
            hovered = self.hover == ("select", entry)
            fill = (60, 76, 62) if is_active else (66, 74, 84) if hovered else (48, 54, 62)
            box(rect, fill, GREEN if is_active else AMBER if is_starting else (111, 142, 153))
            icon = self.icons.get(entry.icon)
            if icon is not None:
                tile = image[y1+10:y1+54, x1+10:x1+54]
                alpha = icon[:, :, 3:4].astype(np.float32)/255
                tile[:] = (icon[:, :, :3]*alpha + tile*(1-alpha)).astype(np.uint8)
            put(entry.label[:18], (x1+64, y1+28), .55)
            tag = "* ATIVO" if is_active else "a iniciar..." if is_starting else ""
            put(key.upper(), (x1+64, y1+51), .45, GREY)
            put(tag, (x1+92, y1+51), .45, GREEN if is_active else AMBER)
        for name, x in lay["heads"].values():
            put(name[:26], (x, TOP+HEAD_H-8), .5, GREY)
        put("Enviar tecla ao efeito ativo:", (GAP+6, lay["buttons"][0][2][1]-8), .45, GREY)
        for label, key, rect in lay["buttons"]:
            box(rect, (66, 74, 84) if self.hover == ("key", key) else (48, 54, 62), (111, 142, 153))
            put(label, (rect[0]+12, rect[1]+23), .5)
        foot = []
        if st["device"]:
            foot.append(f"OBS: {st['device']} {st['out_fps']:.0f} fps")
        foot.append(f"camera {st['cam_fps']:.0f} fps")
        foot.append("saida: efeito" if st["source"] == "app" else "saida: camera")
        put("  |  ".join(foot), (GAP+6, lay["height"]-34), .45, GREY)
        problem = st["message"] or st["vcam_error"] or ("" if st["camera_ok"] else "Webcam indisponivel.")
        if problem:
            put(problem[:120], (GAP+6, lay["height"]-12), .45, AMBER)
        else:
            put("Q/Esc: fechar o hub (liberta a camara).", (GAP+6, lay["height"]-12), .45, GREY)
        return image

    def run(self) -> None:
        import cv2
        cv2.namedWindow(TITLE, cv2.WINDOW_AUTOSIZE)
        cv2.setMouseCallback(TITLE, self.on_mouse)
        try:
            while True:
                cv2.imshow(TITLE, self.draw())
                action = action_for_key(self.lay, cv2.waitKey(40))
                if action is not None and not self.act(*action):
                    return
                if cv2.getWindowProperty(TITLE, cv2.WND_PROP_VISIBLE) < 1:
                    return
        finally:
            cv2.destroyAllWindows()


def main() -> int:
    config = json.loads((HUB / "apps.json").read_text(encoding="utf-8"))
    broker = Broker(hub_config.CONFIG, config)
    broker.start()
    try:
        Panel(broker).run()
    finally:
        broker.shutdown()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
