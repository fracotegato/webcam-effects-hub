"""Frame channel over shared memory: one writer, any number of readers, no copies through sockets.

A channel holds one BGR frame plus a header (sequence number and write time). The writer uses a
sequence lock: the counter is odd while the frame is being written, so a reader that sees the same
even number before and after copying the frame knows the copy is consistent.
"""
from __future__ import annotations

import time
from multiprocessing import shared_memory

import numpy as np

HEADER = 32  # int64 x4: sequence | write time (ns) | width | height


class FrameChannel:
    def __init__(self, name: str, width: int, height: int, create: bool = False):
        self.width, self.height = int(width), int(height)
        size = HEADER + self.width*self.height*3
        self.shm = shared_memory.SharedMemory(name=name, create=create, size=size if create else 0)
        self.name = self.shm.name
        self._owner = create
        self._head = np.ndarray((4,), dtype=np.int64, buffer=self.shm.buf, offset=0)
        self._img = np.ndarray((self.height, self.width, 3), dtype=np.uint8, buffer=self.shm.buf, offset=HEADER)
        if create:
            self._head[:] = (0, 0, self.width, self.height)

    # ------------------------------------------------------------------ writer
    def write(self, frame: np.ndarray) -> None:
        if frame.shape != self._img.shape:
            raise ValueError(f"channel is {self._img.shape}, got {frame.shape}")
        head = self._head
        seq = int(head[0])
        head[0] = seq + 1            # odd: writing
        self._img[:] = frame
        head[1] = time.time_ns()
        head[0] = seq + 2            # even: frame ready

    # ------------------------------------------------------------------ reader
    @property
    def sequence(self) -> int:
        return int(self._head[0])

    def age(self) -> float:
        """Seconds since the last write (inf if nothing was ever written)."""
        stamp = int(self._head[1])
        return float("inf") if stamp == 0 else max(0.0, (time.time_ns() - stamp)/1e9)

    def read(self, last_seq: int = -1):
        """(sequence, frame copy) when a frame newer than ``last_seq`` is ready, else (last_seq, None)."""
        for _ in range(8):
            seq = int(self._head[0])
            if seq == last_seq or seq == 0:
                return last_seq, None
            if seq % 2:              # a write is in progress
                time.sleep(0.0005)
                continue
            frame = self._img.copy()
            if int(self._head[0]) == seq:
                return seq, frame
        return last_seq, None

    # ------------------------------------------------------------------ lifecycle
    def close(self) -> None:
        self._head = self._img = None
        try:
            self.shm.close()
        except BufferError:
            pass
        if self._owner:
            try:
                self.shm.unlink()
            except FileNotFoundError:
                pass
