"""Saves what the coach saw and said. This is the player's own training data; it never leaves the PC."""

import json
import time

import cv2

from .config import SESSIONS


class Recorder:
    def __init__(self, enabled=True):
        self.dir, self.enabled, self.n = None, enabled, 0

    def new_match(self):
        self.dir, self.n = None, 0

    def save(self, kind, data, frame=None):
        if not self.enabled:
            return
        if self.dir is None:
            self.dir = SESSIONS / time.strftime("%Y%m%d-%H%M%S")
            (self.dir / "frames").mkdir(parents=True, exist_ok=True)
        row = {"t": round(time.time(), 2), "kind": kind, **data}
        if frame is not None:
            self.n += 1
            row["frame"] = f"frames/{self.n:05d}.jpg"
            cv2.imwrite(str(self.dir / row["frame"]), frame, [cv2.IMWRITE_JPEG_QUALITY, 85])
        with open(self.dir / "log.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
