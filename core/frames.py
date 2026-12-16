"""Frame geometry helpers shared by the capture and virtual-camera layers."""
from __future__ import annotations

import cv2
import numpy as np


def fit_frame(frame: np.ndarray, width: int, height: int, fit: str = "crop") -> np.ndarray:
    """Return ``frame`` as exactly width x height with a constant aspect ratio.

    crop       centre-crop to the target aspect ratio, then resize (no distortion, no bars)
    letterbox  keep the whole frame, add black bars (no distortion)
    stretch    resize ignoring the aspect ratio
    """
    fh, fw = frame.shape[:2]
    if (fw, fh) == (width, height):
        return frame
    if fit == "stretch":
        return _resize(frame, width, height)
    if fit == "letterbox":
        scale = min(width / fw, height / fh)
        nw, nh = max(1, round(fw * scale)), max(1, round(fh * scale))
        canvas = np.zeros((height, width) + frame.shape[2:], dtype=frame.dtype)
        x0, y0 = (width - nw) // 2, (height - nh) // 2
        canvas[y0:y0 + nh, x0:x0 + nw] = _resize(frame, nw, nh)
        return canvas
    # crop: cut the source to the target aspect first (cheaper than resizing the whole frame)
    target = width / height
    if fw / fh > target:
        cw, ch = round(fh * target), fh
    else:
        cw, ch = fw, round(fw / target)
    x0, y0 = (fw - cw) // 2, (fh - ch) // 2
    return _resize(frame[y0:y0 + ch, x0:x0 + cw], width, height)


def _resize(frame: np.ndarray, width: int, height: int) -> np.ndarray:
    shrinking = width * height < frame.shape[0] * frame.shape[1]
    return cv2.resize(frame, (width, height),
                      interpolation=cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR)
