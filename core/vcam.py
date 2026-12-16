"""Constant-FPS, constant-size virtual camera.

``install(config)`` replaces ``pyvirtualcam.Camera`` with ``PacedCamera``:

  * the output size and FPS always come from the shared configuration, whatever the app asks for;
    frames of any other size are fitted (crop / letterbox / stretch) before sending;
  * a dedicated sender thread pushes frames to the device on a fixed clock. A 2-frame jitter buffer
    absorbs the app's timing jitter (otherwise two independent 30 Hz clocks drop/duplicate frames);
    if the app is slower than the target FPS the previous frame is repeated, so consumers (Teams,
    Zoom, OBS) always see exactly ``fps`` frames per second instead of a stuttering variable rate.
    The price is about one frame (33 ms at 30 fps) of extra latency;
  * ``sleep_until_next_frame()`` keeps the app's own loop at the same rate (no busy spinning).
"""
from __future__ import annotations

import threading
import time
from collections import deque

import numpy as np

try:
    from .frames import fit_frame
except ImportError:  # pragma: no cover
    from frames import fit_frame


class Stats:
    """Counters used by the health log."""
    sent = 0
    repeated = 0
    app_frames = 0
    last_app_send = 0.0


stats = Stats()
def beat_listener() -> None:  # replaced by core.health
    pass


class PacedCamera:
    real_factory = None  # pyvirtualcam.Camera (set by install, overridable in tests)
    config = None

    def __init__(self, *args, **kwargs):
        cfg = type(self).config
        kwargs = dict(kwargs)
        positional = ("width", "height", "fps")
        for name, value in zip(positional, args):
            kwargs.setdefault(name, value)
        kwargs["width"], kwargs["height"], kwargs["fps"] = cfg.width, cfg.height, cfg.fps
        self._real = type(self).real_factory(**kwargs)
        self.width, self.height, self.fps = cfg.width, cfg.height, cfg.fps
        self._fit = cfg.fit
        self._period = 1.0 / cfg.fps
        self._lock = threading.Lock()
        self._queue: deque = deque(maxlen=2)  # oldest frame is dropped if the app outruns the clock
        self._last = None
        self._closed = False
        self._app_next = time.perf_counter()
        self._thread = threading.Thread(target=self._sender, daemon=True, name="vcam-sender")
        self._thread.start()

    # ------------------------------------------------------------------ app side
    def send(self, frame) -> None:
        if frame.shape[1] != self.width or frame.shape[0] != self.height:
            frame = fit_frame(frame, self.width, self.height, self._fit)
        frame = np.ascontiguousarray(frame)
        with self._lock:
            self._queue.append(frame.copy())  # the app may reuse its buffer
        stats.app_frames += 1
        stats.last_app_send = time.monotonic()
        beat_listener()

    def sleep_until_next_frame(self) -> None:
        now = time.perf_counter()
        self._app_next += self._period
        if self._app_next < now - self._period:  # fell behind: do not try to catch up in a burst
            self._app_next = now
        delay = self._app_next - now
        if delay > 0:
            time.sleep(delay)

    # ------------------------------------------------------------------ sender clock
    def _sender(self) -> None:
        next_tick = time.perf_counter()
        while not self._closed:
            with self._lock:
                fresh = bool(self._queue)
                if fresh:
                    self._last = self._queue.popleft()
                frame = self._last
            if frame is not None:
                try:
                    self._real.send(frame)
                except Exception:
                    pass
                stats.sent += 1
                if not fresh:
                    stats.repeated += 1
            next_tick += self._period
            delay = next_tick - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -self._period * 5:  # long pause (suspend/debugger): resync the clock
                next_tick = time.perf_counter()

    def close(self) -> None:
        self._closed = True
        self._thread.join(timeout=1.0)
        try:
            self._real.close()
        except Exception:
            pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def __getattr__(self, name):  # device, backend, fmt, ...
        return getattr(self._real, name)


def install(config) -> None:
    import pyvirtualcam
    if pyvirtualcam.Camera is not PacedCamera:
        PacedCamera.real_factory = pyvirtualcam.Camera
    PacedCamera.config = config
    pyvirtualcam.Camera = PacedCamera
