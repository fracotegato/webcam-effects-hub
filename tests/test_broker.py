import subprocess
import sys
import threading
import time
import unittest
from pathlib import Path

import numpy as np

from core import hub_config
from core.broker import Broker
from core.catalog import build_entries, digit_for, entry_for_mode

FAKE = str(Path(__file__).resolve().parent/"fake_app.py")
CONFIG = {"apps": {
    "fa": {"name": "App A", "shortcuts": [{"name": "A (menu)", "args": [], "icon": "x.ico"},
                                          {"name": "A - One", "args": ["--mode", "m1"], "icon": "x.ico"},
                                          {"name": "A - Two", "args": ["--mode", "m2"], "icon": "x.ico"}]},
    "fh": {"name": "Hanger", "shortcuts": [{"name": "H - Hang", "args": ["--mode", "h1"], "icon": "x.ico"}]},
    "fb": {"name": "App B (Solo)", "shortcuts": [{"name": "App B (Solo)", "args": [], "icon": "x.ico"}]},
}}
GRAY = 128


class FakeCapture:
    def isOpened(self):
        return True

    def read(self):
        time.sleep(1/30)
        return True, np.full((90, 160, 3), GRAY, np.uint8)

    def release(self):
        pass


class Recorder:
    device = "recorder"

    def __init__(self):
        self.log = []

    def send(self, frame):
        self.log.append((time.monotonic(), tuple(int(v) for v in frame[0, 0])))

    def close(self):
        pass


def spawn(command, env):
    return subprocess.Popen([sys.executable, "-B", FAKE, command[2], *command[3:]], env=env)


class CatalogTests(unittest.TestCase):
    def test_entries_digits_and_mode_lookup(self):
        entries = build_entries(CONFIG)
        self.assertEqual([e.label for e in entries], ["One", "Two", "Hang", "Solo"])
        one, two, hang, solo = entries
        self.assertEqual((digit_for(entries, one), digit_for(entries, two), digit_for(entries, solo)), ("1", "2", None))
        self.assertIs(entry_for_mode(entries, "fa", "m2"), two)
        self.assertIs(entry_for_mode(entries, "fb", None), solo)
        self.assertIsNone(entry_for_mode(entries, "fa", "nope"))
        self.assertEqual(two.title, "App A > Two")
        self.assertEqual(solo.title, "Solo")


class BrokerFlowTests(unittest.TestCase):
    def wait(self, condition, seconds=20):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if condition():
                return True
            time.sleep(0.02)
        return False

    def last(self):
        return self.rec.log[-1][1] if self.rec.log else None

    def setUp(self):
        self.rec = Recorder()
        cfg = hub_config.from_dict({"width": 160, "height": 90, "fps": 30,
                                    "health": {"hang_seconds": 1.5, "max_restarts": 1}})
        self.broker = Broker(cfg, CONFIG, capture_factory=FakeCapture, vcam_factory=lambda w, h, f: self.rec,
                             spawn=spawn)
        self.broker.start()
        self.one, self.two, self.hang, self.solo = self.broker.entries

    def tearDown(self):
        self.broker.shutdown()

    def test_switching_effects_and_apps_never_interrupts_the_output(self):
        b = self.broker
        self.assertTrue(self.wait(lambda: self.last() == (GRAY,)*3, 5))          # plain camera first
        self.assertEqual(b.status()["active"], None)

        b.select(self.one)
        self.assertTrue(self.wait(lambda: b.status()["active"] == self.one and self.last() == (0, 0, 255)))
        self.assertEqual(b.status()["source"], "app")

        b.select(self.two)                                                       # same app: switches inside
        self.assertTrue(self.wait(lambda: b.status()["active"] == self.two and self.last() == (0, 255, 0)))
        self.assertEqual(len(b._runs), 1)                                        # no second process

        b.select(self.solo)                                                      # other app: next to the old one
        self.assertTrue(self.wait(lambda: b.status()["starting"] is not None, 5))
        self.assertTrue(self.wait(lambda: b.status()["active"] == self.solo and self.last() == (255, 0, 0)))
        self.assertTrue(self.wait(lambda: len(b._runs) == 1, 15))                # the first app exited by itself

        b.select(None)                                                           # back to the plain camera
        self.assertTrue(self.wait(lambda: self.last() == (GRAY,)*3 and not b._runs, 15))

        stamps = [t for t, _ in self.rec.log]
        gaps = [b - a for a, b in zip(stamps, stamps[1:])]
        self.assertLess(max(gaps), 0.2, f"output stalled for {max(gaps):.3f}s")
        seen = {frame for _, frame in self.rec.log}
        self.assertTrue({(GRAY,)*3, (0, 0, 255), (0, 255, 0), (255, 0, 0)} <= seen)

    def test_preview_flag_reaches_the_status_and_new_apps(self):
        b = self.broker
        self.assertTrue(b.status()["preview"])
        b.set_preview(False)
        self.assertFalse(b.status()["preview"])
        b.select(self.solo)
        self.assertTrue(self.wait(lambda: b.status()["active"] == self.solo))
        b.set_preview(True)
        self.assertTrue(b.status()["preview"])

    def test_a_crashing_app_leaves_the_camera_running_with_a_message(self):
        b = self.broker
        b._spawn = lambda command, env: subprocess.Popen([sys.executable, "-c", "raise SystemExit(3)"], env=env)
        b.select(self.solo)
        self.assertTrue(self.wait(lambda: "fechou" in b.status()["message"], 10))
        self.assertIsNone(b.status()["starting"])
        self.assertTrue(self.wait(lambda: self.last() == (GRAY,)*3, 5))         # the plain camera keeps going

    def test_stale_app_output_falls_back_to_the_camera(self):
        b = self.broker
        b.select(self.one)
        self.assertTrue(self.wait(lambda: self.last() == (0, 0, 255)))
        b.stale_after = 0.0            # every app frame counts as too old, as if the app had stopped writing
        self.assertTrue(self.wait(lambda: self.last() == (GRAY,)*3, 5))
        self.assertEqual(b.status()["source"], "camera")
        b.stale_after = 1.0            # and the app is used again as soon as its frames are fresh
        self.assertTrue(self.wait(lambda: self.last() == (0, 0, 255), 5))

    def test_a_hung_app_is_restarted_then_given_up_while_the_camera_keeps_showing(self):
        b = self.broker
        b.select(self.hang)
        self.assertTrue(self.wait(lambda: "reiniciar" in b.status()["message"], 15))
        self.assertTrue(self.wait(lambda: "varias vezes" in b.status()["message"], 25))
        self.assertTrue(self.wait(lambda: b.active is None and self.last() == (GRAY,)*3, 10))
        stamps = [t for t, _ in self.rec.log]
        self.assertLess(max(b - a for a, b in zip(stamps, stamps[1:])), 0.25)


if __name__ == "__main__":
    unittest.main()
