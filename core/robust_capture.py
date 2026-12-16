"""Self-healing, geometry-normalising replacement for cv2.VideoCapture.

Problems it solves
  * Hangs: with some webcams/drivers (DirectShow on Windows) ``capture.read()`` can block
    forever when the device stalls (another app grabs the camera, driver hiccup, USB reset...).
    The app then looks alive but does nothing.
  * Inconsistent geometry: every app asked the camera for a different size/FPS/codec and some
    never forced MJPG (so a UVC camera may fall back to slow uncompressed modes).

How it works
  1. Frames are read on a dedicated thread; ``read()`` only waits for the newest frame (short
     timeout), so the caller's loop never blocks on the device.
  2. A monitor thread watches progress. If no new frame arrives for ``stall_seconds`` the stuck
     reader is abandoned and the camera is closed and reopened on a fresh thread with backoff.
     The app keeps running (the last frame is repeated) and keeps its state.
  3. If a ``Spec`` is configured, the camera is always opened with the configured size / MJPG
     / FPS (the app's own width/height/fps/fourcc ``set()`` calls are ignored) and every frame is
     fitted to the configured output size and aspect ratio before the app sees it.
  4. ``read()`` only returns ``(False, None)`` if nothing arrives for ``GIVE_UP_SECONDS``.

Drop-in: ``install(spec)`` replaces ``cv2.VideoCapture`` with ``RobustCapture``. Only the methods
the apps use are provided: read, set, get, isOpened, release, getBackendName.
"""

from __future__ import annotations

import sys
import threading
import time
from dataclasses import dataclass

import cv2

try:  # works both as ``core.robust_capture`` and as a plain module on sys.path
    from .frames import fit_frame
except ImportError:  # pragma: no cover
    from frames import fit_frame

STALL_SECONDS = 4.0      # no new frame for this long -> reopen the camera
GIVE_UP_SECONDS = 120.0  # no new frame for this long -> read() reports failure
OPEN_TIMEOUT = 10.0      # first open must finish within this time
FIRST_FRAME_WAIT = 1.0   # read() wait before the very first frame has arrived
FRAME_WAIT = 0.25        # read() wait for a new frame once streaming

_GEOMETRY_PROPS = (cv2.CAP_PROP_FRAME_WIDTH, cv2.CAP_PROP_FRAME_HEIGHT, cv2.CAP_PROP_FPS,
                   cv2.CAP_PROP_FOURCC, cv2.CAP_PROP_BUFFERSIZE)


@dataclass(frozen=True)
class Spec:
    """What the camera is asked for and what every app receives."""
    capture_width: int = 1280
    capture_height: int = 720
    fourcc: str = "MJPG"
    fps: int = 30
    out_width: int = 960
    out_height: int = 540
    fit: str = "crop"


class Hooks:
    """Optional callbacks (set by core.health) so the health monitor can follow the camera."""
    on_open = staticmethod(lambda cap: None)
    on_close = staticmethod(lambda cap: None)
    on_frame_read = staticmethod(lambda cap: None)


hooks = Hooks()


def _log(message: str) -> None:
    print(f"[Webcam] {message}", file=sys.stderr, flush=True)


class RobustCapture:
    factory = cv2.VideoCapture  # the real capture class (overridable in tests)
    spec: Spec | None = None
    total_reads = 0  # read() calls by apps, all instances (used by the measurement report)

    def __init__(self, index, apiPreference=None):
        self._index = index
        self._api = apiPreference
        self._props: dict[int, float] = {}
        self._prop_cache: dict[int, float] = {}
        self._cond = threading.Condition()
        self._frame = None
        self._seq = 0
        self._delivered = 0
        self._closed = False
        self._started = False
        self._gen = 0
        self._cap = None
        self._last_progress = time.monotonic()  # last sign of life (frame, or worker just (re)started)
        self._last_frame = time.monotonic()     # last time a real frame arrived
        self._stalled = False
        self._monitor = None
        self.frames = 0                          # frames received from the device
        self.reopens = 0
        self.fps = 0.0                           # measured camera FPS (smoothed)
        self._last_ts = 0.0

        result: list = []
        opener = threading.Thread(target=lambda: result.append(self._open_cap()), daemon=True)
        opener.start()
        opener.join(OPEN_TIMEOUT)
        self._cap = result[0] if result else None
        if self._cap is None:
            self._closed = True
        else:
            hooks.on_open(self)

    # ------------------------------------------------------------------ opening
    def _open_cap(self):
        """Open the device (blocking). Returns an opened cv2.VideoCapture or None."""
        attempts = [self._api, None] if self._api is not None else [None]
        for api in attempts:
            try:
                cap = self.factory(self._index) if api is None else self.factory(self._index, api)
            except Exception:
                continue
            try:
                if cap.isOpened():
                    self._apply_spec(cap)
                    return cap
                cap.release()
            except Exception:
                pass
        return None

    def _apply_spec(self, cap) -> None:
        spec = self.spec
        if spec is None:
            return
        try:
            cap.set(cv2.CAP_PROP_FRAME_WIDTH, spec.capture_width)
            cap.set(cv2.CAP_PROP_FRAME_HEIGHT, spec.capture_height)
            cap.set(cv2.CAP_PROP_FPS, spec.fps)
            cap.set(cv2.CAP_PROP_BUFFERSIZE, 1)
            # DirectShow can reset the codec when size/FPS change: set the codec LAST.
            cap.set(cv2.CAP_PROP_FOURCC, cv2.VideoWriter_fourcc(*spec.fourcc))
            got = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)),
                   cap.get(cv2.CAP_PROP_FPS))
            if got[:2] != (spec.capture_width, spec.capture_height):
                _log(f"La webcam ha scelto {got[0]}x{got[1]}@{got[2]:.0f} invece di "
                     f"{spec.capture_width}x{spec.capture_height}: adatto ogni frame a "
                     f"{spec.out_width}x{spec.out_height} ({spec.fit}).")
        except Exception:
            pass

    def _apply_props(self, cap) -> None:
        for prop, value in list(self._props.items()):
            if self.spec is not None and prop in _GEOMETRY_PROPS:
                continue  # the configuration wins over the app's own geometry requests
            try:
                cap.set(prop, value)
            except Exception:
                pass

    # ------------------------------------------------------------------ threads
    def _start_worker(self, cap=None) -> None:
        self._gen += 1
        self._last_progress = time.monotonic()
        threading.Thread(target=self._worker, args=(self._gen, cap), daemon=True).start()

    def _worker(self, gen: int, cap) -> None:
        delay = 0.0
        while self._alive(gen):
            if cap is None:  # (re)open
                if delay:
                    time.sleep(delay)
                if not self._alive(gen):
                    return
                cap = self._open_cap()          # may block: the monitor abandons us if so
                if not self._alive(gen):
                    self._discard(cap)
                    return
                if cap is None:
                    delay = min(delay + 1.0, 3.0)
                    self._last_progress = time.monotonic()  # failing fast is not a hang
                    continue
                self._apply_props(cap)
                self._cap = cap
                self.reopens += 1
            ok, frame = False, None
            try:
                ok, frame = cap.read()
            except Exception:
                pass
            if not self._alive(gen):
                self._discard(cap)
                return
            if ok and frame is not None:
                delay = 0.0
                spec = self.spec
                if spec is not None:
                    frame = fit_frame(frame, spec.out_width, spec.out_height, spec.fit)
                now = time.monotonic()
                if self._last_ts:
                    dt = now - self._last_ts
                    if 0 < dt < 2:
                        self.fps = 1.0 / dt if not self.fps else 0.95 * self.fps + 0.05 / dt
                self._last_ts = now
                with self._cond:
                    self._frame = frame
                    self._seq += 1
                    self.frames += 1
                    self._last_progress = self._last_frame = now
                    self._cond.notify_all()
            else:
                time.sleep(0.02)

    def _alive(self, gen: int) -> bool:
        return not self._closed and gen == self._gen

    @staticmethod
    def _discard(cap) -> None:
        if cap is not None:
            threading.Thread(target=cap.release, daemon=True).start()  # release can hang too

    def _watch(self) -> None:
        while not self._closed:
            time.sleep(0.5)
            idle = time.monotonic() - self._last_progress
            if idle > STALL_SECONDS and not self._closed:
                if not self._stalled:
                    self._stalled = True
                    _log("Segnale perso, provo a riconnettere la webcam...")
                old = self._cap
                self._cap = None
                self._last_ts = 0.0
                self._discard(old)
                self._start_worker(None)
            elif self._stalled and time.monotonic() - self._last_frame < 1.0:
                self._stalled = False
                _log("Webcam ripristinata.")

    # ------------------------------------------------------------------ cv2 API
    def isOpened(self) -> bool:
        return not self._closed

    def read(self):
        if self._closed:
            return False, None
        if not self._started:
            self._started = True
            self._last_frame = time.monotonic()
            self._start_worker(self._cap)
            self._monitor = threading.Thread(target=self._watch, daemon=True)
            self._monitor.start()
        RobustCapture.total_reads += 1
        hooks.on_frame_read(self)
        wait = FRAME_WAIT if self._frame is not None else FIRST_FRAME_WAIT
        with self._cond:
            deadline = time.monotonic() + wait
            while self._seq == self._delivered and not self._closed:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    break
                self._cond.wait(remaining)
            if self._closed:
                return False, None
            if self._seq != self._delivered:
                self._delivered = self._seq
                return True, self._frame.copy()
            if self._frame is not None and time.monotonic() - self._last_frame < GIVE_UP_SECONDS:
                return True, self._frame.copy()  # camera is recovering: keep the app alive
        return False, None

    def set(self, prop, value) -> bool:
        self._props[prop] = value
        if self.spec is not None and prop in _GEOMETRY_PROPS:
            return True  # ignored: the shared configuration decides the geometry
        if not self._started and self._cap is not None:  # no concurrent read yet: apply now
            try:
                return bool(self._cap.set(prop, value))
            except Exception:
                return False
        return True  # applied on the next reopen

    def get(self, prop) -> float:
        spec = self.spec
        if spec is not None:  # report what the app actually receives
            if prop == cv2.CAP_PROP_FRAME_WIDTH:
                return float(spec.out_width)
            if prop == cv2.CAP_PROP_FRAME_HEIGHT:
                return float(spec.out_height)
            if prop == cv2.CAP_PROP_FPS:
                return float(spec.fps)
        cap = self._cap
        if cap is not None and not self._stalled and not self._started:
            try:
                value = cap.get(prop)
                self._prop_cache[prop] = value
                return value
            except Exception:
                pass
        if prop in self._prop_cache:
            return self._prop_cache[prop]
        return float(self._props.get(prop, 0.0))

    def getBackendName(self) -> str:
        try:
            return self._cap.getBackendName() if self._cap is not None else ""
        except Exception:
            return ""

    def release(self) -> None:
        with self._cond:
            was_open = not self._closed
            self._closed = True
            cap, self._cap = self._cap, None
            self._cond.notify_all()
        self._discard(cap)
        if was_open:
            hooks.on_close(self)


def install(spec: Spec | None = None) -> None:
    """Make every ``cv2.VideoCapture(...)`` in the process a RobustCapture."""
    if cv2.VideoCapture is not RobustCapture:
        RobustCapture.factory = cv2.VideoCapture
    RobustCapture.spec = spec
    cv2.VideoCapture = RobustCapture
