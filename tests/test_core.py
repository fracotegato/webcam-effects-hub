import json
import tempfile
import threading
import time
import unittest
from pathlib import Path

import cv2
import numpy as np

from core import frames, health, hub_config, robust_capture as rc, vcam
from tests.test_robust_capture import Fake


class ConfigTests(unittest.TestCase):
    def test_defaults_match_the_repo_file(self):
        cfg = hub_config.load()
        self.assertEqual((cfg.width, cfg.height, cfg.fps, cfg.fit), (1920, 1080, 30, "crop"))
        self.assertEqual((cfg.camera_width, cfg.camera_height, cfg.camera_fourcc), (1920, 1080, "MJPG"))
        self.assertFalse(cfg.sound)

    def test_local_override_merges(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            (root / "hub.config.json").write_text(json.dumps({"width": 1280, "height": 720, "camera": {"width": 1920}}))
            (root / "hub.local.json").write_text(json.dumps({"fps": 24, "camera": {"height": 1080}}))
            cfg = hub_config.load(root)
        self.assertEqual((cfg.width, cfg.height, cfg.fps, cfg.camera_width, cfg.camera_height),
                         (1280, 720, 24, 1920, 1080))

    def test_invalid_values_are_rejected(self):
        for bad in ({"width": 0}, {"fps": -5}, {"width": 961}, {"fit": "zoom"}, {"camera": {"fourcc": "MJ"}}, {"fps": "30"}):
            with self.assertRaises(ValueError, msg=str(bad)):
                hub_config.from_dict(bad)


class FrameTests(unittest.TestCase):
    def test_every_fit_returns_exact_size_and_keeps_aspect(self):
        src = np.zeros((480, 640, 3), np.uint8)       # 4:3 camera
        src[:, :, 1] = 200
        for fit in ("crop", "letterbox", "stretch"):
            out = frames.fit_frame(src, 960, 540, fit)
            self.assertEqual(out.shape, (540, 960, 3), fit)
        lb = frames.fit_frame(src, 960, 540, "letterbox")
        self.assertEqual(int(lb[270, 0, 1]), 0)       # black bar on the left
        self.assertGreater(int(lb[270, 480, 1]), 150)  # picture in the middle
        cr = frames.fit_frame(src, 960, 540, "crop")
        self.assertGreater(int(cr[0, 0, 1]), 150)      # no bars at all

    def test_same_size_is_untouched(self):
        src = np.zeros((540, 960, 3), np.uint8)
        self.assertIs(frames.fit_frame(src, 960, 540), src)

    def test_crop_is_centred(self):
        src = np.zeros((720, 1280, 3), np.uint8)
        src[:, 1000:] = 255                            # bright band outside the centred 16:9 crop? (same aspect: none cropped)
        out = frames.fit_frame(src, 640, 360, "crop")
        self.assertEqual(out.shape, (360, 640, 3))
        self.assertGreater(int(out[:, -1].mean()), 200)


class SpecTests(unittest.TestCase):
    def setUp(self):
        Fake.opens, Fake.plan = 0, []
        rc.RobustCapture.factory = Fake
        rc.RobustCapture.spec = rc.Spec(capture_width=1280, capture_height=720, fps=30,
                                        out_width=96, out_height=54, fit="crop")
        self.addCleanup(setattr, rc.RobustCapture, "spec", None)

    def test_geometry_requests_from_the_app_are_ignored_and_frames_are_normalised(self):
        cap = rc.RobustCapture(0)
        cap.set(cv2.CAP_PROP_FRAME_WIDTH, 640)         # the app asks for something else
        cap.set(cv2.CAP_PROP_FRAME_HEIGHT, 480)
        cap.set(cv2.CAP_PROP_FPS, 15)
        self.assertEqual(cap._cap.props[cv2.CAP_PROP_FRAME_WIDTH], 1280)
        self.assertEqual(cap._cap.props[cv2.CAP_PROP_FRAME_HEIGHT], 720)
        self.assertEqual(cap._cap.props[cv2.CAP_PROP_FPS], 30)
        self.assertEqual(cap._cap.props[cv2.CAP_PROP_FOURCC], cv2.VideoWriter_fourcc(*"MJPG"))
        ok, frame = cap.read()
        self.assertTrue(ok)
        self.assertEqual(frame.shape, (54, 96, 3))
        self.assertEqual((cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)), (96.0, 54.0))
        cap.release()


class PacedCameraTests(unittest.TestCase):
    class RealCam:
        sent = []

        def __init__(self, width, height, fps, **kw):
            self.args = (width, height, fps, kw)
            self.device = "Fake Cam"
            type(self).sent = []

        def send(self, frame):
            type(self).sent.append((time.perf_counter(), frame.shape))

        def close(self):
            pass

    def setUp(self):
        vcam.PacedCamera.real_factory = self.RealCam
        vcam.PacedCamera.config = hub_config.from_dict({"width": 96, "height": 54, "fps": 50})

    def test_config_wins_over_the_app_and_output_fps_is_constant_even_if_app_is_slow(self):
        cam = vcam.PacedCamera(width=1280, height=720, fps=15, fmt="BGR")
        self.assertEqual(self.RealCam.__dict__["sent"], [])
        self.assertEqual(cam.device, "Fake Cam")                       # attribute passthrough
        t0 = time.perf_counter()
        for _ in range(3):                                              # slow app: ~5 fps, wrong size
            cam.send(np.zeros((720, 1280, 3), np.uint8))
            time.sleep(0.2)
        cam.close()
        sent = self.RealCam.sent
        self.assertTrue(all(shape == (54, 96, 3) for _, shape in sent))
        elapsed = sent[-1][0] - sent[0][0]
        rate = (len(sent) - 1) / elapsed
        self.assertAlmostEqual(rate, 50, delta=8)                       # constant 50 fps, frames repeated
        gaps = np.diff([t for t, _ in sent])
        self.assertLess(gaps.max(), 0.06)                               # no stutter

    def test_app_timing_jitter_does_not_drop_or_duplicate_frames(self):
        import random
        random.seed(1)
        cam = vcam.PacedCamera(width=96, height=54, fps=50)
        marks = []
        original = self.RealCam.send

        def record(inst, frame):
            marks.append(int(frame[0, 0, 0]))
            original(inst, frame)

        self.RealCam.send = record
        try:
            t = time.perf_counter()
            for i in range(1, 101):              # app at 50 fps with +-6 ms jitter (clock phase unrelated)
                cam.send(np.full((54, 96, 3), i, np.uint8))
                t += 0.02
                time.sleep(max(0, t + random.uniform(-0.006, 0.006) - time.perf_counter()))
            time.sleep(0.1)
        finally:
            self.RealCam.send = original
            cam.close()
        unique = [m for i, m in enumerate(marks) if i == 0 or m != marks[i - 1]]
        self.assertEqual(unique, sorted(unique))
        skipped = unique[-1] - unique[0] + 1 - len(unique)
        repeats = len(marks) - len(unique)
        self.assertLessEqual(skipped, 2)         # (old design: ~25% of frames lost)
        self.assertLessEqual(repeats, 5)

    def test_sleep_until_next_frame_paces_the_app(self):
        cam = vcam.PacedCamera(width=96, height=54, fps=50)
        start = time.perf_counter()
        for _ in range(10):
            cam.sleep_until_next_frame()
        self.assertAlmostEqual(time.perf_counter() - start, 0.2, delta=0.05)
        cam.close()


class HealthTests(unittest.TestCase):
    def make(self, **health_cfg):
        cfg = hub_config.from_dict({"health": {"hang_seconds": 0.3, "max_restarts": 2, **health_cfg}})
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.restarts, self.exits = [], []
        h = health.Health(cfg, Path(self.tmp.name), ["x"], restart=self.restarts.append, exit_fn=self.exits.append)
        return h

    def test_disarmed_without_an_open_camera(self):
        h = self.make()
        h.frame_read(None)
        time.sleep(0.4)
        self.assertFalse(h.check())

    def test_hang_dumps_stacks_and_restarts(self):
        h = self.make()
        h.capture_opened(None)
        h.frame_sent()
        time.sleep(0.4)
        self.assertTrue(h.check())
        self.assertEqual(self.restarts, [1])
        self.assertEqual(self.exits, [0])
        dumps = list((Path(self.tmp.name) / "logs").glob("hang-*.txt"))
        self.assertEqual(len(dumps), 1)
        self.assertIn("most recent call", dumps[0].read_text())
        self.assertFalse(h.check())               # trips only once

    def test_gives_up_after_max_restarts(self):
        import os
        os.environ["HUB_RESTARTS"] = "2"
        self.addCleanup(os.environ.pop, "HUB_RESTARTS", None)
        h = self.make()
        h.capture_opened(None)
        h.frame_sent()
        time.sleep(0.4)
        self.assertTrue(h.check())
        self.assertEqual(self.restarts, [])        # no further restart
        self.assertEqual(self.exits, [2])          # stops with an error code

    def test_regular_beats_keep_it_quiet_and_log_is_written(self):
        h = self.make()
        h.capture_opened(None)
        for _ in range(5):
            h.frame_sent(); time.sleep(0.1)
            self.assertFalse(h.check())
        h.write_log()
        text = (Path(self.tmp.name) / "logs" / "health.log").read_text()
        self.assertIn("rss=", text); self.assertIn("threads=", text)


if __name__ == "__main__":
    unittest.main()


class LaunchArgsTests(unittest.TestCase):
    def test_config_flags_are_added_unless_the_user_passes_them(self):
        from core import launch
        cfg = hub_config.from_dict({"width": 1280, "height": 720, "fps": 25})
        app = {"size_args": {"width": "--width", "height": "--height", "fps": "--fps"}, "mute_arg": "--no-sound"}
        out = launch.app_arguments(app, cfg, ["--mode", "goku"])
        self.assertEqual(out, ["--mode", "goku", "--width", "1280", "--height", "720", "--fps", "25", "--no-sound"])
        out = launch.app_arguments(app, cfg, ["--width", "640"])
        self.assertEqual(out[:2], ["--width", "640"])
        self.assertEqual(out.count("--width"), 1)
        sound_on = hub_config.from_dict({"sound": True})
        self.assertNotIn("--no-sound", launch.app_arguments(app, sound_on, []))
