import threading
import time
import unittest
import uuid

import numpy as np

from core.ipc import FrameChannel


def make(w=64, h=36):
    name = f"hubtest-{uuid.uuid4().hex[:10]}"
    writer = FrameChannel(name, w, h, create=True)
    reader = FrameChannel(name, w, h)
    return writer, reader


class ChannelTests(unittest.TestCase):
    def test_round_trip_and_sequence(self):
        writer, reader = make()
        try:
            self.assertEqual(reader.read(), (-1, None) if reader.sequence == 0 else None)
            self.assertEqual(reader.age(), float("inf"))
            frame = np.random.randint(0, 255, (36, 64, 3), np.uint8)
            writer.write(frame)
            seq, got = reader.read(-1)
            self.assertEqual(seq, 2)
            np.testing.assert_array_equal(got, frame)
            self.assertEqual(reader.read(seq), (seq, None))      # nothing new
            self.assertLess(reader.age(), 1.0)
            writer.write(frame + 1)
            self.assertEqual(reader.read(seq)[0], 4)
        finally:
            reader.close(); writer.close()

    def test_wrong_shape_is_rejected(self):
        writer, reader = make()
        try:
            with self.assertRaises(ValueError):
                writer.write(np.zeros((10, 10, 3), np.uint8))
        finally:
            reader.close(); writer.close()

    def test_reader_never_sees_a_torn_frame(self):
        writer, reader = make(320, 180)
        stop = threading.Event()

        def write():
            value = 0
            while not stop.is_set():
                value = (value + 1) % 250
                writer.write(np.full((180, 320, 3), value, np.uint8))

        thread = threading.Thread(target=write, daemon=True)
        thread.start()
        torn, seen, last = 0, 0, -1
        deadline = time.time() + 1.5
        try:
            while time.time() < deadline:
                last, frame = reader.read(last)
                if frame is not None:
                    seen += 1
                    if frame.min() != frame.max():
                        torn += 1
        finally:
            stop.set(); thread.join(); reader.close(); writer.close()
        self.assertGreater(seen, 5)      # only proves the reader ran; the real check is torn == 0 (rate depends on machine load)
        self.assertEqual(torn, 0)


if __name__ == "__main__":
    unittest.main()
