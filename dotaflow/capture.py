"""Where frames come from: the live Dota window, or recorded images/video for demo mode.

Live capture only copies pixels that are already on the monitor, and only while Dota is the
active window. It never touches the Dota process, its memory or its files.
"""

import sys
import time
from pathlib import Path

import cv2
import numpy as np

IMAGES = {".jpg", ".jpeg", ".png", ".webp"}


class ScreenSource:
    live = True

    def __init__(self):
        if sys.platform != "win32":
            raise SystemExit("Live mode needs Windows. Use: dotaflow demo <video or image folder>")
        import ctypes
        from ctypes import wintypes

        import mss

        self.wt, self.ct, self.u32 = wintypes, ctypes, ctypes.windll.user32
        self.u32.FindWindowW.restype = wintypes.HWND
        self.u32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
        self.u32.GetForegroundWindow.restype = wintypes.HWND
        self.u32.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.u32.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self.mss_factory, self.sct = mss.mss, None
        self.rect, self.why = None, ""

    def window_rect(self):
        """(x, y, w, h) of the Dota picture in physical pixels, or None if Dota is not in front."""
        hwnd = self.u32.FindWindowW(None, "Dota 2")
        if not hwnd:
            self.why = 'no window called "Dota 2" is open'
            return None
        if self.u32.GetForegroundWindow() != hwnd:
            self.why = "Dota is open, but another window is in front (the coach only looks while Dota is active)"
            return None
        r, p = self.wt.RECT(), self.wt.POINT(0, 0)
        self.u32.GetClientRect(hwnd, self.ct.byref(r))
        self.u32.ClientToScreen(hwnd, self.ct.byref(p))
        self.why = f"the Dota window is too small ({r.right}x{r.bottom}) or minimised"
        return (p.x, p.y, r.right, r.bottom) if r.bottom > 400 else None

    def grab(self):
        self.rect = self.window_rect()
        if self.rect is None:
            return None
        if self.sct is None:  # mss handles belong to the thread that created them
            self.sct = self.mss_factory()
        x, y, w, h = self.rect
        shot = self.sct.grab({"left": x, "top": y, "width": w, "height": h})
        return np.frombuffer(shot.bgra, np.uint8).reshape(shot.height, shot.width, 4)[..., :3]


class FileSource:
    """Plays a video in real time, or shows each image of a folder for `hold` seconds."""

    live = False
    rect = None
    why = "no frame yet"

    def __init__(self, path, hold=25.0):
        path = Path(path)
        self.t0, self.hold, self.video, self.images = None, hold, None, []
        if path.is_dir():
            self.images = sorted(p for p in path.iterdir() if p.suffix.lower() in IMAGES)
        elif path.suffix.lower() in IMAGES:
            self.images = [path]
        else:
            self.video = cv2.VideoCapture(str(path))
            self.fps = self.video.get(cv2.CAP_PROP_FPS) or 30
            self.pos, self.frame = 0, None
        if not self.images and not (self.video and self.video.isOpened()):
            raise SystemExit(f"No images or readable video at {path}")
        self.done, self.cache = False, (None, None)

    def grab(self):
        self.t0 = self.t0 or time.monotonic()
        t = time.monotonic() - self.t0
        if self.video:
            while self.pos < t * self.fps:
                if not self.video.grab():
                    self.done = True
                    return None
                self.pos += 1
            ok, frame = self.video.retrieve()
            self.frame = frame if ok else self.frame
            return self.frame
        i = int(t // self.hold)
        if i >= len(self.images):
            self.done = True
            return None
        if self.cache[0] != i:
            self.cache = (i, cv2.imread(str(self.images[i])))
        return self.cache[1]
