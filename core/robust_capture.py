"""Self-healing replacement for cv2.VideoCapture.

Problem it solves: with some webcams/drivers (DirectShow on Windows) ``capture.read()``
can block forever when the device stalls (another app grabs the camera, driver hiccup,
USB reset...). The main loop then hangs and the process looks alive but does nothing.

How it works
  1. Frames are read on a dedicated thread; ``read()`` only waits for the newest frame
     (with a short timeout), so the caller's loop never blocks on the device.
  2. A monitor thread watches progress. If no new frame arrives for ``STALL_SECONDS`` the
     stuck reader is abandoned and the camera is closed and reopened on a fresh thread,
     retrying with backoff. The app keeps running (the last frame is repeated) and keeps
     its state (background, effect, virtual camera) instead of restarting.
  3. ``read()`` only returns ``(False, None)`` if nothing arrives for ``GIVE_UP_SECONDS``.

Drop-in: ``install()`` replaces ``cv2.VideoCapture`` with ``RobustCapture``. Only the
methods the apps use are provided: read, set, get, isOpened, release, getBackendName.
Properties set with ``set()`` are remembered and re-applied on every reopen.
"""

from __future__ import annotations

import sys
import threading
import time

import cv2

STALL_SECONDS = 4.0      # no new frame for this long -> reopen the camera
GIVE_UP_SECONDS = 120.0  # no new frame for this long -> read() reports failure
OPEN_TIMEOUT = 10.0      # first open must finish within this time
FIRST_FRAME_WAIT = 1.0   # read() wait before the very first frame has arrived
FRAME_WAIT = 0.25        # read() wait for a new frame once streaming


def _log(message: str) -> None:
    print(f"[Webcam] {message}", file=sys.stderr, flush=True)


class RobustCapture:
    factory = cv2.VideoCapture  # the real capture class (overridable in tests)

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

        result: list = []
        opener = threading.Thread(target=lambda: result.append(self._open_cap()), daemon=True)
        opener.start()
        opener.join(OPEN_TIMEOUT)
        self._cap = result[0] if result else None
        if self._cap is None:
            self._closed = True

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
                    return cap
                cap.release()
            except Exception:
                pass
        return None

    def _apply_props(self, cap) -> None:
        for prop, value in list(self._props.items()):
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
                with self._cond:
                    self._frame = frame
                    self._seq += 1
                    self._last_progress = self._last_frame = time.monotonic()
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
        if not self._started and self._cap is not None:  # no concurrent read yet: apply now
            try:
                return bool(self._cap.set(prop, value))
            except Exception:
                return False
        return True  # applied on the next reopen

    def get(self, prop) -> float:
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
            self._closed = True
            cap, self._cap = self._cap, None
            self._cond.notify_all()
        self._discard(cap)


def install() -> None:
    """Make every ``cv2.VideoCapture(...)`` in the process a RobustCapture."""
    RobustCapture.factory = cv2.VideoCapture if cv2.VideoCapture is not RobustCapture else RobustCapture.factory
    cv2.VideoCapture = RobustCapture
