import sys
import types
import unittest
from types import SimpleNamespace
from unittest import mock

from core import detect_scale, hub_config


def detection(x, y, w, h):
    return SimpleNamespace(bounding_box=SimpleNamespace(origin_x=x, origin_y=y, width=w, height=h))


class SizeTests(unittest.TestCase):
    def test_long_side_is_limited_and_aspect_kept(self):
        self.assertEqual(detect_scale.shrunk_size(1920, 1080, 640), (640, 360))
        self.assertEqual(detect_scale.shrunk_size(1080, 1920, 640), (360, 640))
        self.assertEqual(detect_scale.shrunk_size(1280, 720, 960), (960, 540))

    def test_small_images_and_zero_are_left_alone(self):
        self.assertEqual(detect_scale.shrunk_size(640, 360, 640), (640, 360))
        self.assertEqual(detect_scale.shrunk_size(500, 300, 640), (500, 300))
        self.assertEqual(detect_scale.shrunk_size(1920, 1080, 0), (1920, 1080))

    def test_never_collapses_to_zero(self):
        self.assertEqual(detect_scale.shrunk_size(10000, 1, 100), (100, 1))


class BoxTests(unittest.TestCase):
    def test_pixel_boxes_are_scaled_back_to_the_original(self):
        result = SimpleNamespace(detections=[detection(100, 50, 60, 80), detection(0, 0, 10, 10)])
        detect_scale.scale_boxes_back(result, 3.0, 2.0)
        first, second = (d.bounding_box for d in result.detections)
        self.assertEqual((first.origin_x, first.origin_y, first.width, first.height), (300, 100, 180, 160))
        self.assertEqual((second.origin_x, second.origin_y, second.width, second.height), (0, 0, 30, 20))

    def test_results_without_boxes_are_fine(self):
        detect_scale.scale_boxes_back(SimpleNamespace(detections=[]), 3.0, 3.0)
        detect_scale.scale_boxes_back(SimpleNamespace(hand_landmarks=[]), 3.0, 3.0)
        detect_scale.scale_boxes_back(SimpleNamespace(detections=[SimpleNamespace()]), 3.0, 3.0)


class WrapTests(unittest.TestCase):
    def setUp(self):
        self.seen = []

        class Detector:
            def detect_for_video(inner, image, timestamp_ms, image_processing_options=None):
                self.seen.append((image, timestamp_ms, image_processing_options))
                return SimpleNamespace(detections=[detection(100, 50, 60, 80)])

        self.cls = Detector

    def test_model_gets_the_small_image_and_the_app_gets_original_coordinates(self):
        big, small = object(), object()
        wrapped = detect_scale.wrap(self.cls.detect_for_video, 640, pixel_boxes=True)
        with mock.patch.object(detect_scale, "shrink", return_value=(small, 3.0, 3.0)):
            result = wrapped(self.cls(), big, 1234, image_processing_options="opts")
        self.assertEqual(self.seen, [(small, 1234, "opts")])
        box = result.detections[0].bounding_box
        self.assertEqual((box.origin_x, box.origin_y, box.width, box.height), (300, 150, 180, 240))

    def test_nothing_is_rescaled_when_the_image_was_already_small(self):
        image = object()
        wrapped = detect_scale.wrap(self.cls.detect_for_video, 640, pixel_boxes=True)
        with mock.patch.object(detect_scale, "shrink", return_value=(image, 1.0, 1.0)):
            result = wrapped(self.cls(), image, 5)
        self.assertEqual(self.seen[0][0], image)
        self.assertEqual(result.detections[0].bounding_box.origin_x, 100)

    def test_boxes_of_non_detector_results_are_not_touched(self):
        wrapped = detect_scale.wrap(self.cls.detect_for_video, 640, pixel_boxes=False)
        with mock.patch.object(detect_scale, "shrink", return_value=(object(), 3.0, 3.0)):
            result = wrapped(self.cls(), object(), 5)
        self.assertEqual(result.detections[0].bounding_box.origin_x, 100)


class InstallTests(unittest.TestCase):
    def setUp(self):
        detect_scale._installed = False
        self.addCleanup(setattr, detect_scale, "_installed", False)

        def fake(*methods):
            return type("Task", (), {m: (lambda self, image, *a, **k: "ok") for m in methods})

        self.vision = types.SimpleNamespace(
            HandLandmarker=fake("detect", "detect_for_video"), FaceDetector=fake("detect", "detect_for_video"),
            GestureRecognizer=fake("recognize", "recognize_for_video"), ImageSegmenter=fake("segment", "segment_for_video"))
        python = types.ModuleType("mediapipe.tasks.python")
        python.vision = self.vision
        modules = {"mediapipe": types.ModuleType("mediapipe"), "mediapipe.tasks": types.ModuleType("mediapipe.tasks"),
                   "mediapipe.tasks.python": python}
        patcher = mock.patch.dict(sys.modules, modules)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_off_does_nothing(self):
        self.assertFalse(detect_scale.install(0))
        self.assertFalse(getattr(self.vision.HandLandmarker.detect_for_video, "_hub_wrapped", False))

    def test_wraps_every_detection_entry_point_once(self):
        self.assertTrue(detect_scale.install(640))
        for cls, methods in ((self.vision.HandLandmarker, ("detect", "detect_for_video")),
                             (self.vision.FaceDetector, ("detect", "detect_for_video")),
                             (self.vision.GestureRecognizer, ("recognize", "recognize_for_video")),
                             (self.vision.ImageSegmenter, ("segment", "segment_for_video"))):
            for method in methods:
                self.assertTrue(getattr(getattr(cls, method), "_hub_wrapped", False), (cls, method))
        once = self.vision.HandLandmarker.detect_for_video
        self.assertFalse(detect_scale.install(640))          # second call: already done
        self.assertIs(self.vision.HandLandmarker.detect_for_video, once)

    def test_missing_mediapipe_is_not_an_error(self):
        with mock.patch.dict(sys.modules, {"mediapipe.tasks.python": None}):
            self.assertFalse(detect_scale.install(640))


class ConfigTests(unittest.TestCase):
    def test_default_is_off_and_a_size_turns_it_on(self):
        self.assertEqual(hub_config.from_dict({}).detect_max_side, 0)
        self.assertEqual(hub_config.from_dict({"detection": {"max_side": 640}}).detect_max_side, 640)
        self.assertEqual(hub_config.from_dict({"detection": {"max_side": 0}}).detect_max_side, 0)
        self.assertEqual(hub_config.from_dict({"detection": {"max_side": 960}}).detect_max_side, 960)

    def test_invalid_values_are_rejected(self):
        for bad in (-1, 1.5, "640", True):
            with self.assertRaises(ValueError, msg=repr(bad)):
                hub_config.from_dict({"detection": {"max_side": bad}})


try:
    import mediapipe as mp
    import numpy as np
except Exception:                                            # CI installs only what the hub's own tests need
    mp = None


@unittest.skipIf(mp is None, "MediaPipe is not installed")
class RealImageTests(unittest.TestCase):
    def image(self, width, height, fmt=None, channels=3):
        data = np.full((height, width, channels), 90, np.uint8)
        return mp.Image(image_format=fmt or mp.ImageFormat.SRGB, data=data)

    def test_big_image_is_shrunk_and_factors_are_exact(self):
        small, fx, fy = detect_scale.shrink(self.image(1920, 1080), 640)
        self.assertEqual((small.width, small.height), (640, 360))
        self.assertEqual((fx, fy), (3.0, 3.0))
        self.assertEqual(int(small.numpy_view()[10, 10, 0]), 90)

    def test_small_image_is_returned_untouched(self):
        image = self.image(320, 180)
        small, fx, fy = detect_scale.shrink(image, 640)
        self.assertIs(small, image)
        self.assertEqual((fx, fy), (1.0, 1.0))

    def test_the_same_frame_is_shrunk_once_for_every_model(self):
        detect_scale._cache.clear()
        image = self.image(1920, 1080)
        first = detect_scale.shrink(image, 640)
        with mock.patch.object(detect_scale, "_shrink", side_effect=AssertionError("resized twice")):
            self.assertIs(detect_scale.shrink(image, 640)[0], first[0])
        self.assertIsNot(detect_scale.shrink(self.image(1920, 1080), 640)[0], first[0])     # another frame: not a hit

    def test_cache_is_bounded(self):
        detect_scale._cache.clear()
        keep = [self.image(1280, 720) for _ in range(detect_scale._CACHE_SIZE + 3)]
        for image in keep:
            detect_scale.shrink(image, 640)
        self.assertEqual(len(detect_scale._cache), detect_scale._CACHE_SIZE)

    def test_other_formats_keep_their_format(self):
        gray = self.image(1280, 720, mp.ImageFormat.GRAY8, channels=1)
        small, _, _ = detect_scale.shrink(gray, 640)
        self.assertEqual((small.width, small.height, small.image_format), (640, 360, mp.ImageFormat.GRAY8))


if __name__ == "__main__":
    unittest.main()
