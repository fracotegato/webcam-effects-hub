"""A stand-in effect app for the broker tests: paints its whole picture one colour per mode."""
import json
import os
import sys
from pathlib import Path

HUB = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HUB))

from core import appside  # noqa: E402

appside.install(json.loads(os.environ["HUB_BROKER"]))

import cv2  # noqa: E402
import numpy as np  # noqa: E402
import pyvirtualcam  # noqa: E402

COLORS = {"fa:m1": (0, 0, 255), "fa:m2": (0, 255, 0), "fb:": (255, 0, 0), "fh:h1": (0, 255, 255)}
app_id = sys.argv[1]
mode = sys.argv[sys.argv.index("--mode") + 1] if "--mode" in sys.argv else ""
capture = cv2.VideoCapture(0)
camera = pyvirtualcam.Camera(width=1, height=1, fps=1, fmt=pyvirtualcam.PixelFormat.BGR)
import hub_status  # noqa: E402

hub_status.report_mode(mode or None)
frames = 0
while True:
    ok, frame = capture.read()
    frames += 1
    if not (app_id == "fh" and frames > 10):     # "fh" stops producing frames after 10 (a hung app)
        camera.send(np.full_like(frame, COLORS[f"{app_id}:{mode}"]))
    camera.sleep_until_next_frame()
    key = cv2.waitKey(1) & 0xFF
    if key == ord("q"):
        break
    if key == ord("2") and app_id == "fa":
        mode = "m2"
        hub_status.report_mode(mode)
camera.close()
