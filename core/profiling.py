"""HUB_PROFILE=N: profile the app's main thread (cProfile) for N seconds, print the hot spots, exit.

Unlike a sampling profiler this lists every OpenCV / NumPy / MediaPipe call individually with call counts,
so the cost per frame of each pipeline stage is visible. cProfile only profiles the thread it is enabled
on, so profiling is switched on from inside the app's own loop (the first cv2.waitKey after the warm-up).
"""
from __future__ import annotations

import cProfile
import os
import pstats
import threading
import time
from pathlib import Path

import cv2


def start(seconds: float, name: str, logs: Path, warmup: float = 12.0) -> None:
    profiler = cProfile.Profile()
    t0 = time.monotonic()
    state = {"on": False}
    original = cv2.waitKey

    def wait_key(*args, **kwargs):
        if not state["on"] and threading.current_thread() is threading.main_thread() and time.monotonic() - t0 >= warmup:
            state["on"] = True
            state["t"] = time.monotonic()
            profiler.enable()
        return original(*args, **kwargs)

    cv2.waitKey = wait_key

    def finish() -> None:
        while not (state["on"] and time.monotonic() - state["t"] >= seconds):
            time.sleep(0.5)
            if time.monotonic() - t0 > warmup + seconds + 60:
                print("[profile] never reached the main loop (still in a menu?)", flush=True)
                os._exit(3)
        profiler.disable()
        logs.mkdir(parents=True, exist_ok=True)
        profiler.dump_stats(str(logs / f"{name}.pstats"))
        print(f"\n[profile] {name}: main thread for {seconds:.0f}s (after {warmup:.0f}s warm-up)", flush=True)
        pstats.Stats(profiler).sort_stats("tottime").print_stats(26)
        import sys
        sys.stdout.flush()
        os._exit(0)

    threading.Thread(target=finish, daemon=True, name="hub-profile").start()
