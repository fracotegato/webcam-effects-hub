"""Run MediaPipe detection on a smaller copy of each frame.

The apps feed 1080p frames to MediaPipe, but its models work on small tensors anyway (the palm and face
detectors resize to 128-256 px; the segmenter to 144x256), so most of the cost at 1080p is converting and
resizing a big image, and copying a big segmentation mask back. This module wraps the MediaPipe task classes
so that any image whose long side is larger than ``max_side`` is shrunk (INTER_AREA) before it is handed to the
model. The apps are not changed and keep their own full-size frame.

What changes in the results:
  * landmarks, keypoints and region-of-interest rectangles are normalised (0..1): unchanged;
  * the FaceDetector's ``bounding_box`` is in pixels: it is scaled back to the size of the original image;
  * segmentation masks come back at the smaller size. All the apps resize the mask to the frame
    (``cv2.resize``) before using it, so this is invisible to them.

``max_side`` 0 turns it off (the default: in live A/B runs at 1080p it did not give a consistent CPU saving, see the README). It is applied by core/launch.py from hub.config.json ("detection.max_side") and can be
overridden with the HUB_DETECT_MAX_SIDE environment variable (handy for an A/B comparison).
"""
from __future__ import annotations

import functools
import threading
from collections import OrderedDict

_METHODS = {
    "HandLandmarker": ("detect", "detect_for_video"),
    "FaceLandmarker": ("detect", "detect_for_video"),
    "FaceDetector": ("detect", "detect_for_video"),
    "PoseLandmarker": ("detect", "detect_for_video"),
    "GestureRecognizer": ("recognize", "recognize_for_video"),
    "ImageSegmenter": ("segment", "segment_for_video"),
}
_PIXEL_BOXES = {"FaceDetector"}     # results with pixel-space boxes that must be scaled back
_installed = False
_CACHE_SIZE = 4                      # a frame is often handed to several models (segmenter, hands, face): shrink it once
_cache: OrderedDict = OrderedDict()
_cache_lock = threading.Lock()


def shrunk_size(width: int, height: int, max_side: int) -> tuple[int, int]:
    """Size with the long side at most ``max_side`` (aspect ratio kept); unchanged when already small."""
    longest = max(width, height)
    if max_side <= 0 or longest <= max_side:
        return width, height
    scale = max_side / longest
    return max(1, round(width * scale)), max(1, round(height * scale))


def shrink(image, max_side: int):
    """(image to give MediaPipe, x factor, y factor) where factor = original size / new size.

    ``mp.Image`` copies its data and exposes it read-only, so an image object never changes: the shrunk copy is
    cached by identity and reused when the same frame goes to another model (the cache keeps the image alive, so an
    id cannot be reused by another object while it is cached).
    """
    key = (id(image), max_side)
    with _cache_lock:
        hit = _cache.get(key)
        if hit is not None and hit[0] is image:
            _cache.move_to_end(key)
            return hit[1]
    result = _shrink(image, max_side)
    if result[0] is not image:
        with _cache_lock:
            _cache[key] = (image, result)
            while len(_cache) > _CACHE_SIZE:
                _cache.popitem(last=False)
    return result


def _shrink(image, max_side: int):
    import cv2
    import mediapipe as mp
    import numpy as np

    width, height = image.width, image.height
    new_width, new_height = shrunk_size(width, height, max_side)
    if (new_width, new_height) == (width, height):
        return image, 1.0, 1.0
    if image.image_format not in (mp.ImageFormat.SRGB, mp.ImageFormat.SRGBA, mp.ImageFormat.GRAY8):
        return image, 1.0, 1.0
    small = cv2.resize(image.numpy_view(), (new_width, new_height), interpolation=cv2.INTER_AREA)
    shrunk = mp.Image(image_format=image.image_format, data=np.ascontiguousarray(small))
    return shrunk, width / new_width, height / new_height


def scale_boxes_back(result, factor_x: float, factor_y: float) -> None:
    """FaceDetector detections carry a pixel ``bounding_box`` of the image the model saw: express it in the original."""
    for detection in getattr(result, "detections", None) or []:
        box = getattr(detection, "bounding_box", None)
        if box is not None:
            box.origin_x = round(box.origin_x * factor_x)
            box.origin_y = round(box.origin_y * factor_y)
            box.width = round(box.width * factor_x)
            box.height = round(box.height * factor_y)


def wrap(original, max_side: int, pixel_boxes: bool):
    @functools.wraps(original)
    def wrapper(self, image, *args, **kwargs):
        small, factor_x, factor_y = shrink(image, max_side)
        result = original(self, small, *args, **kwargs)
        if pixel_boxes and small is not image:
            scale_boxes_back(result, factor_x, factor_y)
        return result

    wrapper._hub_wrapped = True
    return wrapper


def install(max_side: int) -> bool:
    """Wrap the MediaPipe task classes. Returns True when active (False: off, already done or no MediaPipe)."""
    global _installed
    if max_side <= 0 or _installed:
        return False
    try:
        from mediapipe.tasks.python import vision
    except Exception:                      # the app does not use MediaPipe (or it is missing): nothing to do
        return False
    for class_name, methods in _METHODS.items():
        cls = getattr(vision, class_name, None)
        if cls is None:
            continue
        for method in methods:
            original = getattr(cls, method, None)
            if original is not None and not getattr(original, "_hub_wrapped", False):
                setattr(cls, method, wrap(original, max_side, class_name in _PIXEL_BOXES))
    _installed = True
    return True
