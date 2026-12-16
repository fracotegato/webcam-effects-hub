"""The hub's long-running core: owns the webcam and the OBS Virtual Camera, runs the effect apps as child processes.

Why: an app that opens the camera and the OBS output itself drops both when it closes, so Teams / Zoom /
OBS see the picture stop on every switch. Here the broker never lets go of them:

  webcam --RobustCapture--> camera channel --(shared memory)--> every app (BrokerCapture)
  every app --(shared memory)--> its own output channel --> sender (fixed FPS) --> OBS Virtual Camera
  no app (or the app stalled / still starting) --> the sender uses the raw camera frame instead

A new app is started *next to* the running one: the output only moves to it once its first frame has
arrived, then the old one is told to quit. Switching effect inside the same app goes through the app's own
key handling (digit keys), see core/appside.py.
"""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import sys
import threading
import time
import uuid
from dataclasses import dataclass, field
from multiprocessing.connection import Listener
from pathlib import Path

import cv2
import numpy as np

from . import catalog
from .frames import fit_frame
from .ipc import FrameChannel

HUB = Path(__file__).resolve().parent.parent
QUIT_GRACE = 6.0          # seconds an app gets to close by itself before it is killed
START_TIMEOUT = 90.0      # an app that never produces a frame within this time is given up
STALE_AFTER = 1.0         # app output older than this is replaced by the raw camera


@dataclass
class AppRun:
    entry: catalog.Entry
    token: str
    process: object
    started: float = field(default_factory=time.monotonic)
    conn: object = None
    send_lock: threading.Lock = field(default_factory=threading.Lock)
    out: FrameChannel | None = None
    last_seq: int = -1
    last_frame: np.ndarray | None = None
    mode: str | None = None          # last mode the app reported
    pending: catalog.Entry | None = None
    queued: list = field(default_factory=list)   # messages for an app that has not said hello yet
    state: str = "starting"          # starting -> ready -> stopping -> gone
    restarts: int = 0
    progress_at: float = field(default_factory=time.monotonic)   # last time the app wrote a frame

    def alive(self) -> bool:
        return self.process.poll() is None


class Broker:
    def __init__(self, cfg, config: dict, *, capture_factory=None, vcam_factory=None, spawn=None,
                 venv_python=None, stale_after: float = STALE_AFTER):
        self.cfg = cfg
        self.config = config
        self.entries = catalog.build_entries(config)
        self.stale_after = stale_after
        self._capture_factory = capture_factory
        self._vcam_factory = vcam_factory
        self._spawn = spawn or self._default_spawn
        self._venv_python = venv_python or (lambda app_id: HUB / ".venvs" / app_id / "Scripts" / "python.exe")
        self.lock = threading.RLock()
        self._stop = threading.Event()
        self.key = secrets.token_bytes(16)
        self.cam_name = f"hubcam-{uuid.uuid4().hex[:10]}"
        self.cam_channel = FrameChannel(self.cam_name, cfg.width, cfg.height, create=True)
        self.capture = None
        self.vcam = None
        self.vcam_error = ""
        self.vcam_device = ""
        self.listener = None
        self.active: AppRun | None = None
        self.starting: AppRun | None = None
        self.preview = bool(cfg.preview)
        self.message = ""
        self.latest_cam: np.ndarray | None = None
        self.cam_frames = 0
        self.sent = 0
        self.source = "camera"
        self._fps_marks: dict[str, tuple[float, int]] = {}
        self.cam_fps = 0.0
        self.out_fps = 0.0
        self._runs: list[AppRun] = []

    # ------------------------------------------------------------------ lifecycle
    def start(self) -> None:
        self._open_camera()
        self._open_vcam()
        self.listener = Listener(("127.0.0.1", 0), authkey=self.key)
        for target, name in ((self._accept_loop, "hub-accept"), (self._camera_loop, "hub-camera"),
                             (self._sender_loop, "hub-sender"), (self._monitor_loop, "hub-monitor")):
            threading.Thread(target=target, daemon=True, name=name).start()

    def _open_camera(self) -> None:
        if self._capture_factory is not None:
            self.capture = self._capture_factory()
            return
        from . import robust_capture as rc
        cfg = self.cfg
        rc.STALL_SECONDS = cfg.health.stall_seconds
        rc.RobustCapture.spec = rc.Spec(
            capture_width=cfg.camera_width, capture_height=cfg.camera_height, fourcc=cfg.camera_fourcc,
            fps=cfg.fps, out_width=cfg.width, out_height=cfg.height, fit=cfg.fit)
        index = int(os.environ.get("HUB_CAMERA_INDEX", cfg.camera_index))
        self.capture = rc.RobustCapture(index, cv2.CAP_DSHOW)
        if not self.capture.isOpened():
            self.message = f"Webcam {index} indisponivel: fecha as apps que a usam e reabre o hub."

    def _open_vcam(self) -> None:
        cfg = self.cfg
        try:
            if self._vcam_factory is not None:
                self.vcam = self._vcam_factory(cfg.width, cfg.height, cfg.fps)
            else:
                import pyvirtualcam
                self.vcam = pyvirtualcam.Camera(width=cfg.width, height=cfg.height, fps=cfg.fps,
                                                fmt=pyvirtualcam.PixelFormat.BGR, backend="obs")
            self.vcam_device = str(getattr(self.vcam, "device", "OBS Virtual Camera"))
        except Exception as error:
            self.vcam = None
            self.vcam_error = f"Camera virtual indisponivel: {error}"

    def shutdown(self) -> None:
        for run in list(self._runs):
            self._retire(run, wait=False)
        deadline = time.monotonic() + QUIT_GRACE + 1
        for run in list(self._runs):
            while run.alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            self._kill(run)
        self._stop.set()
        time.sleep(0.1)
        for closer in (getattr(self.vcam, "close", None), getattr(self.capture, "release", None)):
            try:
                if closer:
                    closer()
            except Exception:
                pass
        try:
            if self.listener:
                self.listener.close()
        except Exception:
            pass
        for run in self._runs:
            if run.out is not None:
                run.out.close()
        self.cam_channel.close()

    # ------------------------------------------------------------------ threads
    def _camera_loop(self) -> None:
        w, h = self.cfg.width, self.cfg.height
        while not self._stop.is_set():
            try:
                ok, frame = self.capture.read()
            except Exception:
                ok, frame = False, None
            if not ok or frame is None:
                time.sleep(0.02)
                continue
            if frame.shape[:2] != (h, w):
                frame = fit_frame(frame, w, h, self.cfg.fit)
            self.cam_channel.write(frame)
            self.latest_cam = frame
            self.cam_frames += 1

    def _choose_frame(self):
        """The frame the OBS output shows now: the active app's if it is alive and fresh, else the camera."""
        run = self.active
        if run is not None and run.out is not None:
            seq, frame = run.out.read(run.last_seq)
            if frame is not None:
                run.last_seq, run.last_frame = seq, frame
                run.progress_at = time.monotonic()
            if run.last_frame is not None and run.out.age() < self.stale_after:
                self.source = "app"
                return run.last_frame
        self.source = "camera"
        return self.latest_cam

    def _sender_loop(self) -> None:
        period = 1.0/self.cfg.fps
        next_tick = time.perf_counter()
        while not self._stop.is_set():
            frame = self._choose_frame()
            if frame is not None and self.vcam is not None:
                try:
                    self.vcam.send(frame)
                except Exception:
                    pass
            if frame is not None:
                self.sent += 1
            self._update_rates()
            next_tick += period
            delay = next_tick - time.perf_counter()
            if delay > 0:
                time.sleep(delay)
            elif delay < -period*5:
                next_tick = time.perf_counter()

    def _update_rates(self) -> None:
        now = time.monotonic()
        for name, count in (("cam", self.cam_frames), ("out", self.sent)):
            mark = self._fps_marks.get(name)
            if mark is None:
                self._fps_marks[name] = (now, count)
            elif now - mark[0] >= 2.0:
                rate = (count - mark[1])/(now - mark[0])
                setattr(self, f"{name}_fps", rate)
                self._fps_marks[name] = (now, count)

    def _monitor_loop(self) -> None:
        """Promote a started app once its first frame is in, and clean up apps that exited."""
        while not self._stop.is_set():
            with self.lock:
                self._promote_if_ready()
                self._reap()
                self._check_hang()
            time.sleep(0.05)

    def _promote_if_ready(self) -> None:
        run = self.starting
        if run is None:
            return
        if run.out is not None and run.out.sequence >= 2:
            old, self.active, self.starting = self.active, run, None
            run.state = "ready"
            run.progress_at = time.monotonic()
            self.message = ""
            self._send(run, {"type": "preview", "on": self.preview})   # windows were visible while starting
            if old is not None:
                self._retire(old)
        elif time.monotonic() - run.started > START_TIMEOUT:
            self.message = f"{run.entry.title}: nao arrancou a tempo."
            self.starting = None
            self._retire(run)

    def _check_hang(self) -> None:
        """An active app that stopped producing frames for hang_seconds is restarted (the camera keeps showing)."""
        run = self.active
        health = self.cfg.health
        if run is None or run.state != "ready" or time.monotonic() - run.progress_at < health.hang_seconds:
            return
        entry = self.current_entry(run)
        self.active = None
        self._kill(run)
        if run.restarts >= health.max_restarts:
            self.message = f"{entry.title} bloqueou varias vezes: parado. Escolhe-o outra vez para tentar."
            return
        self.message = f"{entry.title} bloqueou: a reiniciar ({run.restarts+1}/{health.max_restarts})."
        if self.starting is not None:
            self._retire(self.starting)
        self.starting = self._launch(entry)
        self.starting.restarts = run.restarts + 1

    def _reap(self) -> None:
        for run in list(self._runs):
            if run.state != "gone" and not run.alive():
                asked_to_stop = run.state == "stopping"
                run.state = "gone"
                code = run.process.poll()
                if run is self.starting:
                    self.starting = None
                    self.message = f"{run.entry.title} fechou ao arrancar (codigo {code}). Ver a consola."
                elif run is self.active:
                    self.active = None
                    if code not in (0, None) and not asked_to_stop:
                        self.message = f"{run.entry.title} fechou (codigo {code}). Ver a consola."
                    else:
                        self.message = ""
                self._runs.remove(run)
                if run.out is not None:
                    out, run.out = run.out, None
                    out.close()

    # ------------------------------------------------------------------ control connections
    def _accept_loop(self) -> None:
        while not self._stop.is_set():
            try:
                conn = self.listener.accept()
            except Exception:
                if self._stop.is_set():
                    return
                continue
            threading.Thread(target=self._serve, args=(conn,), daemon=True, name="hub-app-link").start()

    def _serve(self, conn) -> None:
        run = None
        try:
            hello = conn.recv()
            if hello.get("type") != "hello":
                return
            with self.lock:
                run = next((r for r in self._runs if r.token == hello.get("token")), None)
                if run is None:
                    return
                run.out = FrameChannel(hello["out"], self.cfg.width, self.cfg.height)
                run.conn = conn
            with self.lock:
                queued, run.queued = run.queued, []
            for message in queued:
                self._send(run, message)
            while True:
                message = conn.recv()
                kind = message.get("type")
                with self.lock:
                    if kind == "mode":
                        run.mode = message.get("mode")
                        if run.pending is not None and run.pending.mode == run.mode:
                            run.pending = None
                    elif kind == "bye":
                        return
        except (EOFError, OSError):
            pass
        finally:
            if run is not None:
                run.conn = None

    def _send(self, run: AppRun, message: dict) -> bool:
        conn = run.conn
        if conn is None:
            return False
        try:
            with run.send_lock:
                conn.send(message)
            return True
        except Exception:
            return False

    # ------------------------------------------------------------------ commands (panel)
    def select(self, entry) -> None:
        """Show ``entry``'s effect (None = no effect, the plain camera)."""
        with self.lock:
            if entry is None:
                if self.starting is not None:
                    self._retire(self.starting)
                    self.starting = None
                if self.active is not None:
                    self._retire(self.active)
                    self.active = None
                self.message = ""
                return
            for run in (self.starting, self.active):
                if run is not None and run.entry.app_id == entry.app_id and run.state in ("starting", "ready"):
                    self._switch_inside(run, entry)
                    return
            if self.starting is not None:      # a different app was still starting: drop it
                self._retire(self.starting)
                self.starting = None
            self.message = ""
            self.starting = self._launch(entry)

    def _switch_inside(self, run: AppRun, entry) -> None:
        if self.current_entry(run) == entry:
            return
        digit = catalog.digit_for(self.entries, entry)
        if digit is None:
            return
        run.pending = entry
        message = {"type": "key", "key": digit}
        if not self._send(run, message):
            run.queued.append(message)

    def send_key(self, key: str) -> None:
        with self.lock:
            if self.active is not None:
                self._send(self.active, {"type": "key", "key": key})

    def set_preview(self, on: bool) -> None:
        with self.lock:
            self.preview = bool(on)
            if self.active is not None:
                self._send(self.active, {"type": "preview", "on": self.preview})

    # ------------------------------------------------------------------ app processes
    def _default_spawn(self, command: list[str], env: dict):
        return subprocess.Popen(command, env=env, cwd=str(HUB))

    def _launch(self, entry) -> AppRun:
        token = secrets.token_hex(8)
        host, port = self.listener.address
        env = {**os.environ,
               "HUB_BROKER": json.dumps({"addr": [host, port], "key": self.key.hex(), "cam": self.cam_name,
                                         "w": self.cfg.width, "h": self.cfg.height, "fps": self.cfg.fps,
                                         "token": token}),
               "PYTHONUNBUFFERED": "1"}
        env.pop("HUB_SUPERVISED", None)
        command = [str(self._venv_python(entry.app_id)), str(HUB / "core" / "launch.py"), entry.app_id, *entry.args]
        run = AppRun(entry=entry, token=token, process=self._spawn(command, env))
        self._runs.append(run)
        return run

    def _retire(self, run: AppRun, wait: bool = True) -> None:
        """Ask an app to quit by itself; kill it if it does not."""
        if run.state in ("stopping", "gone"):
            return
        run.state = "stopping"
        self._send(run, {"type": "quit"})
        if wait:
            threading.Thread(target=self._kill_later, args=(run,), daemon=True, name="hub-retire").start()

    def _kill_later(self, run: AppRun) -> None:
        deadline = time.monotonic() + QUIT_GRACE
        while run.alive() and time.monotonic() < deadline:
            time.sleep(0.1)
        self._kill(run)

    @staticmethod
    def _kill(run: AppRun) -> None:
        if run.alive():
            try:
                subprocess.run(["taskkill", "/PID", str(run.process.pid), "/T", "/F"],
                               capture_output=True, timeout=10)
            except Exception:
                try:
                    run.process.kill()
                except Exception:
                    pass

    # ------------------------------------------------------------------ state for the panel
    def current_entry(self, run: AppRun | None):
        if run is None:
            return None
        if run.pending is not None:
            return run.pending
        return catalog.entry_for_mode(self.entries, run.entry.app_id, run.mode) or run.entry

    def status(self) -> dict:
        with self.lock:
            active = self.current_entry(self.active)
            starting = self.current_entry(self.starting)
            return {
                "active": active, "starting": starting,
                "source": self.source, "cam_fps": self.cam_fps, "out_fps": self.out_fps,
                "device": self.vcam_device, "vcam_error": self.vcam_error,
                "preview": self.preview, "message": self.message,
                "camera_ok": bool(self.capture is not None and self.capture.isOpened()),
            }
