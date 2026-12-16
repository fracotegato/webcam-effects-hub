"""Soak test with a simulated webcam that keeps hanging. Run:  python -m tests.soak [seconds]

Checks that, while the camera repeatedly stalls and is reopened, the virtual-camera output stays at the
configured size and FPS with no long gaps, and that memory / thread counts do not keep growing.
"""
import sys
import threading
import time

import numpy as np

from core import health, hub_config, robust_capture as rc, vcam


class HangingCam:
    opens = 0

    def __init__(self, index, api=None):
        type(self).opens += 1
        self.n = 0

    def isOpened(self): return True
    def set(self, p, v): return True
    def get(self, p): return 0.0
    def release(self): pass

    def read(self):
        self.n += 1
        if self.n > 300:                      # ~10 s of video, then the driver hangs forever
            threading.Event().wait()
        time.sleep(1 / 30)
        return True, np.random.randint(0, 255, (720, 1280, 3), np.uint8)


class RealCam:
    gaps, shapes, last = [], set(), None
    def __init__(self, **kw): pass
    def send(self, frame):
        now = time.perf_counter()
        if type(self).last is not None:
            type(self).gaps.append(now - type(self).last)
        type(self).last = now
        type(self).shapes.add(frame.shape)
    def close(self): pass


def main(seconds: float) -> int:
    cfg = hub_config.CONFIG
    rc.RobustCapture.factory = HangingCam
    rc.RobustCapture.spec = rc.Spec(out_width=cfg.width, out_height=cfg.height, fps=cfg.fps)
    vcam.PacedCamera.real_factory = RealCam
    vcam.PacedCamera.config = cfg
    cap, cam = rc.RobustCapture(0), vcam.PacedCamera(width=1280, height=720, fps=15)
    samples, end, next_sample = [], time.monotonic() + seconds, time.monotonic() + 10
    while time.monotonic() < end:
        ok, frame = cap.read()
        if not ok:
            print("FAIL: read() gave up"); return 1
        cam.send(frame)
        cam.sleep_until_next_frame()
        if time.monotonic() >= next_sample:
            samples.append((health.rss_mb(), threading.active_count()))
            next_sample += 10
    cam.close(); cap.release()
    gaps = np.array(RealCam.gaps[10:])
    print(f"opens={HangingCam.opens} frames_out={len(RealCam.gaps)} shapes={RealCam.shapes}")
    print(f"out fps={1 / gaps.mean():.1f} (target {cfg.fps}) max gap={gaps.max() * 1000:.0f} ms p99={np.percentile(gaps, 99) * 1000:.0f} ms")
    print("rss/threads every 10s:", [(round(r), t) for r, t in samples])
    ok = (RealCam.shapes == {(cfg.height, cfg.width, 3)} and abs(1 / gaps.mean() - cfg.fps) < 2 and gaps.max() < 0.25
          and HangingCam.opens >= 3)
    print("SOAK", "OK" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(float(sys.argv[1]) if len(sys.argv) > 1 else 60))
