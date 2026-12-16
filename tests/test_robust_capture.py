import threading
import time
import unittest

import numpy as np

from core import robust_capture as rc

rc.STALL_SECONDS = 0.6
rc.FRAME_WAIT = 0.1
rc.FIRST_FRAME_WAIT = 0.5
rc.GIVE_UP_SECONDS = 3.0
rc.OPEN_TIMEOUT = 1.0


class Fake:
    """Programmable fake cv2.VideoCapture. `plan` is consumed one entry per open."""
    opens = 0
    plan = []

    def __init__(self, index, api=None):
        type(self).opens += 1
        self.behavior = type(self).plan.pop(0) if type(self).plan else "ok"
        self.props = {}
        self.released = False
        self.n = 0

    def isOpened(self):
        return self.behavior != "fail_open"

    def set(self, p, v):
        self.props[p] = v
        return True

    def get(self, p):
        return self.props.get(p, 0.0)

    def read(self):
        if self.behavior == "hang_after_3" and self.n >= 3:
            threading.Event().wait()          # blocks forever, like a stalled DirectShow read
        if self.behavior == "never_frames":
            time.sleep(0.05)
            return False, None
        self.n += 1
        time.sleep(0.01)
        return True, np.full((4, 4, 3), self.n, dtype=np.uint8)

    def release(self):
        self.released = True


class RobustCaptureTests(unittest.TestCase):
    def setUp(self):
        Fake.opens = 0
        Fake.plan = []
        rc.RobustCapture.factory = Fake
        rc.RobustCapture.spec = None

    def test_streams_frames(self):
        cap = rc.RobustCapture(0)
        self.assertTrue(cap.isOpened())
        vals = []
        for _ in range(5):
            ok, f = cap.read()
            self.assertTrue(ok)
            vals.append(int(f[0, 0, 0]))
        self.assertEqual(vals, sorted(vals))
        cap.release()
        self.assertEqual(cap.read(), (False, None))

    def test_hung_read_is_recovered_and_main_loop_never_blocks(self):
        Fake.plan = ["hang_after_3", "ok"]
        cap = rc.RobustCapture(0)
        cap.set(3, 640)  # must be re-applied after the reopen
        worst = 0.0
        recovered = False
        end = time.monotonic() + 6
        while time.monotonic() < end:
            t = time.monotonic()
            ok, f = cap.read()
            worst = max(worst, time.monotonic() - t)
            self.assertTrue(ok, "read() must keep returning frames while recovering")
            if Fake.opens >= 2 and int(f[0, 0, 0]) > 3 and cap._cap is not None and cap._cap.n > 3:
                recovered = True
                break
        self.assertTrue(recovered, "camera was not reopened")
        self.assertLess(worst, 1.0, "main loop must never block on the device")
        self.assertEqual(cap._cap.props.get(3), 640)
        cap.release()

    def test_open_failures_are_retried(self):
        Fake.plan = ["ok", "fail_open", "fail_open", "ok"]
        cap = rc.RobustCapture(0)
        # force a stall by replacing behaviour of first fake
        cap._cap.behavior = "hang_after_3"
        got_new = False
        end = time.monotonic() + 9
        while time.monotonic() < end:
            ok, f = cap.read()
            if Fake.opens >= 4 and cap._cap is not None and cap._cap.n > 0:
                got_new = True
                break
        self.assertTrue(got_new, f"opens={Fake.opens}")
        cap.release()

    def test_initial_open_failure(self):
        Fake.plan = ["fail_open", "fail_open"]
        cap = rc.RobustCapture(0)
        self.assertFalse(cap.isOpened())
        self.assertEqual(cap.read(), (False, None))

    def test_gives_up_when_nothing_ever_arrives(self):
        Fake.plan = ["never_frames"]
        cap = rc.RobustCapture(0)
        t = time.monotonic()
        ok, _ = cap.read()
        self.assertFalse(ok)
        self.assertLess(time.monotonic() - t, 2.0)
        cap.release()


if __name__ == "__main__":
    unittest.main()
