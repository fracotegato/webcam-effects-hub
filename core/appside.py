"""What an effect app sees when it runs under the hub's broker (see core/broker.py).

``install(info)`` replaces, inside the app's own process:
  cv2.VideoCapture      -> BrokerCapture   frames come from the broker's camera channel (shared memory)
  pyvirtualcam.Camera   -> BrokerCamera    frames go to this app's output channel; the broker feeds OBS
  cv2.waitKey           -> keys sent from the panel are returned as if typed in the app's window
  cv2.imshow & co       -> the preview window can be hidden / shown from the panel without touching the app
and provides a ``hub_status`` module the forks use to tell the panel which mode they run.
"""
from __future__ import annotations

import queue
import sys
import threading
import time
import types
import uuid
from multiprocessing.connection import Client

import cv2

from .frames import fit_frame
from .ipc import FrameChannel

LINK = None


class Link:
    def __init__(self, info: dict):
        self.width, self.height, self.fps = info["w"], info["h"], info["fps"]
        self.cam = FrameChannel(info["cam"], self.width, self.height)
        self.out = FrameChannel(f"hubout-{uuid.uuid4().hex[:10]}", self.width, self.height, create=True)
        self.conn = Client(tuple(info["addr"]), authkey=bytes.fromhex(info["key"]))
        self.send_lock = threading.Lock()
        self.keys: queue.Queue = queue.Queue()
        self.want_preview = True
        self.shown = True
        self.titles: list[str] = []
        self.send({"type": "hello", "token": info["token"], "out": self.out.name})
        threading.Thread(target=self._reader, daemon=True, name="hub-link").start()

    def send(self, message: dict) -> None:
        try:
            with self.send_lock:
                self.conn.send(message)
        except Exception:
            pass

    def _reader(self) -> None:
        try:
            while True:
                message = self.conn.recv()
                kind = message.get("type")
                if kind == "key":
                    self.keys.put(ord(message["key"]))
                elif kind == "quit":
                    self.keys.put(ord("q"))
                elif kind == "preview":
                    self.want_preview = bool(message["on"])
        except (EOFError, OSError):
            self.keys.put(ord("q"))   # the hub is gone: do not linger

    def report_mode(self, mode) -> None:
        self.send({"type": "mode", "mode": mode})


class BrokerCapture:
    """Drop-in for cv2.VideoCapture: the broker's camera, already fitted to the hub's output size."""

    def __init__(self, index=0, apiPreference=None):
        self._seq, self._last = -1, None

    def isOpened(self) -> bool:
        return True

    def read(self):
        deadline = time.monotonic() + 1.0
        while True:
            seq, frame = LINK.cam.read(self._seq)
            if frame is not None:
                self._seq, self._last = seq, frame
                return True, frame
            if time.monotonic() > deadline:   # camera stalled: keep the app alive with the last frame
                return (True, self._last.copy()) if self._last is not None else (False, None)
            time.sleep(0.002)

    def set(self, prop, value) -> bool:
        return True

    def get(self, prop) -> float:
        return {cv2.CAP_PROP_FRAME_WIDTH: float(LINK.width), cv2.CAP_PROP_FRAME_HEIGHT: float(LINK.height),
                cv2.CAP_PROP_FPS: float(LINK.fps)}.get(prop, 0.0)

    def getBackendName(self) -> str:
        return "HUB"

    def release(self) -> None:
        pass


class BrokerCamera:
    """Drop-in for pyvirtualcam.Camera: frames go to the broker, which owns the real OBS output."""

    def __init__(self, *args, **kwargs):
        import pyvirtualcam
        self.width, self.height, self.fps = LINK.width, LINK.height, float(LINK.fps)
        self.device = "Hub Virtual Camera"
        self.backend = "hub"
        self.fmt = kwargs.get("fmt", pyvirtualcam.PixelFormat.RGB)
        self._bgr = self.fmt == pyvirtualcam.PixelFormat.BGR
        self.frames_sent = 0
        self._next = time.perf_counter()

    def send(self, frame) -> None:
        if not self._bgr:
            frame = frame[:, :, ::-1]
        if frame.shape[1] != self.width or frame.shape[0] != self.height:
            frame = fit_frame(frame, self.width, self.height, "crop")
        LINK.out.write(frame)
        self.frames_sent += 1

    def sleep_until_next_frame(self) -> None:
        period = 1.0/self.fps
        now = time.perf_counter()
        self._next += period
        if self._next < now - period:
            self._next = now
        if self._next > now:
            time.sleep(self._next - now)

    def close(self) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()


def _set_visible(title: str, visible: bool) -> None:
    if sys.platform != "win32":
        return
    import ctypes
    hwnd = ctypes.windll.user32.FindWindowW(None, title)
    if hwnd:
        ctypes.windll.user32.ShowWindow(hwnd, 5 if visible else 0)   # SW_SHOW / SW_HIDE


def install(info: dict) -> None:
    global LINK
    LINK = Link(info)
    cv2.VideoCapture = BrokerCapture
    import pyvirtualcam
    pyvirtualcam.Camera = BrokerCamera

    real_wait_key, real_imshow = cv2.waitKey, cv2.imshow
    real_named_window, real_get_property = cv2.namedWindow, cv2.getWindowProperty

    def apply_preview() -> None:
        if LINK.shown != LINK.want_preview:
            for title in LINK.titles:
                _set_visible(title, LINK.want_preview)
            LINK.shown = LINK.want_preview

    def note(title: str) -> None:
        if title not in LINK.titles:
            LINK.titles.append(title)

    def named_window(title, *args, **kwargs):
        note(title)
        real_named_window(title, *args, **kwargs)
        if not LINK.want_preview:
            LINK.shown = True            # force the hide below
            apply_preview()

    def imshow(title, image):
        note(title)
        if LINK.shown:
            real_imshow(title, image)

    def wait_key(delay=0):
        apply_preview()
        key = real_wait_key(delay)
        if key in (-1, 255) and not LINK.keys.empty():
            return LINK.keys.get_nowait()
        return key

    def get_property(title, prop):
        if not LINK.shown and prop == cv2.WND_PROP_VISIBLE:
            return 1.0                   # hidden by the panel: do not look closed to the app
        return real_get_property(title, prop)

    cv2.namedWindow, cv2.imshow, cv2.waitKey, cv2.getWindowProperty = named_window, imshow, wait_key, get_property

    status = types.ModuleType("hub_status")
    status.report_mode = LINK.report_mode
    sys.modules["hub_status"] = status
