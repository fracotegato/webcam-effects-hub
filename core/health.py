"""Run-time health: hang watchdog with automatic restart, and a periodic health log.

* Hang watchdog: if the app's main loop stops sending frames (or, without a virtual camera, stops
  reading frames) for ``hang_seconds`` while a camera is open, the stacks of all threads are dumped
  to logs/hang-*.txt and the app is relaunched (at most ``max_restarts`` times in a row).
  It is disarmed while no camera is open (menus, settings dialogs).
* Health log (logs/health.log): once a minute memory, thread count, camera FPS, sent FPS and the
  share of repeated frames. A slow leak shows up as steadily growing memory/threads.
"""
from __future__ import annotations

import ctypes
import faulthandler
import os
import subprocess
import sys
import threading
import time
from ctypes import wintypes
from datetime import datetime
from pathlib import Path

from . import robust_capture, vcam

LOG_LIMIT = 512 * 1024


def rss_mb() -> float:
    """Resident memory of this process in MB (0 if unavailable)."""
    if os.name != "nt":
        return 0.0

    class Counters(ctypes.Structure):
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                    ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                    ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                    ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t)]

    counters = Counters()
    counters.cb = ctypes.sizeof(counters)
    handle = ctypes.windll.kernel32.GetCurrentProcess()
    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(handle), ctypes.byref(counters), counters.cb):
        return counters.WorkingSetSize / 1048576
    return 0.0


class Health:
    def __init__(self, config, root: Path, restart_cmd: list[str], restart=None, exit_fn=os._exit):
        self.cfg = config.health
        self.logs = root / "logs"
        self.restart_cmd = restart_cmd
        self._restart_hook = restart
        self._exit = exit_fn
        self._open = 0
        self._last_read = 0.0
        self._last_send = 0.0
        self._saw_send = False
        self._lock = threading.Lock()
        self._last_log = time.monotonic()
        self._prev = (0, 0, 0)
        self._stop = False
        self.tripped = False

    # ---- signals from the camera / virtual camera layers
    def capture_opened(self, cap) -> None:
        with self._lock:
            self._open += 1
            self._last_read = time.monotonic()

    def capture_closed(self, cap) -> None:
        with self._lock:
            self._open = max(0, self._open - 1)

    def frame_read(self, cap) -> None:
        self._last_read = time.monotonic()

    def frame_sent(self) -> None:
        self._last_send = time.monotonic()
        self._saw_send = True

    # ---- monitor
    def start(self) -> None:
        threading.Thread(target=self._run, daemon=True, name="hub-health").start()

    def stop(self) -> None:
        self._stop = True

    def _run(self) -> None:
        while not self._stop:
            time.sleep(1.0)
            self.check()
            if self.cfg.log and time.monotonic() - self._last_log >= 60:
                self._last_log = time.monotonic()
                self.write_log()

    def idle_seconds(self) -> float | None:
        """Seconds the app's loop has been silent, or None when the watchdog is disarmed."""
        with self._lock:
            if self._open <= 0:
                return None
        beat = self._last_send if self._saw_send else self._last_read
        return time.monotonic() - beat if beat else None

    def check(self) -> bool:
        idle = self.idle_seconds()
        if idle is None or idle <= self.cfg.hang_seconds or self.tripped:
            return False
        self.tripped = True
        self._on_hang(idle)
        return True

    def _on_hang(self, idle: float) -> None:
        self.logs.mkdir(exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        dump = self.logs / f"hang-{stamp}.txt"
        with open(dump, "w", encoding="utf-8") as handle:
            handle.write(f"No frame loop activity for {idle:.0f}s; stacks of all threads:\n")
            handle.flush()
            faulthandler.dump_traceback(file=handle, all_threads=True)
        restarts = int(os.environ.get("HUB_RESTARTS", "0"))
        if restarts >= self.cfg.max_restarts:
            print(f"[Hub] App hung again ({restarts} restarts): giving up. Details: {dump}",
                  file=sys.stderr, flush=True)
            self._exit(2)
            return
        print(f"[Hub] The app has not responded for {idle:.0f}s: restarting ({restarts + 1}/{self.cfg.max_restarts}). "
              f"Details: {dump}", file=sys.stderr, flush=True)
        if self._restart_hook is not None:
            self._restart_hook(restarts + 1)
        else:
            subprocess.Popen(self.restart_cmd, env=dict(os.environ, HUB_RESTARTS=str(restarts + 1)))
        self._exit(0)

    def write_log(self) -> None:
        s = vcam.stats
        sent, repeated, app = s.sent, s.repeated, s.app_frames
        d_sent, d_rep, d_app = (sent - self._prev[0], repeated - self._prev[1], app - self._prev[2])
        self._prev = (sent, repeated, app)
        line = (f"{datetime.now():%Y-%m-%d %H:%M:%S} rss={rss_mb():.0f}MB threads={threading.active_count()} "
                f"cams_open={self._open} out_fps={d_sent / 60:.1f} app_fps={d_app / 60:.1f} "
                f"repeated={100 * d_rep / d_sent if d_sent else 0:.0f}%\n")
        self.logs.mkdir(exist_ok=True)
        path = self.logs / "health.log"
        try:
            if path.exists() and path.stat().st_size > LOG_LIMIT:
                tail = path.read_text(encoding="utf-8").splitlines(True)[-2000:]
                path.write_text("".join(tail), encoding="utf-8")
            with open(path, "a", encoding="utf-8") as handle:
                handle.write(line)
        except OSError:
            pass


def install(config, root: Path, restart_cmd: list[str]) -> Health:
    health = Health(config, root, restart_cmd)
    robust_capture.hooks.on_open = health.capture_opened
    robust_capture.hooks.on_close = health.capture_closed
    robust_capture.hooks.on_frame_read = health.frame_read
    vcam.beat_listener = health.frame_sent
    health.start()
    return health
