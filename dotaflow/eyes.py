"""Fast, exact perception. Finds heroes, items, deaths, towers and map positions by image
matching, so the language model reasons over facts instead of guessing what it sees.

All coordinates assume the frame was scaled to 1080 pixels high.
"""

import time

import cv2
import numpy as np

from .config import ASSETS

SLOT_W = 62.4  # top-bar portrait spacing
SIDE_X = (-415, 105)  # first Radiant / Dire portrait, relative to screen centre
MAP_BOX = (11, 10, 265, 259)  # minimap picture inside the 280 px tall bottom-left corner

# Building positions on the minimap, measured on patch 7.42a.
TOWERS = {
    "Radiant": {
        "top T1": (40, 110),
        "top T2": (37, 152),
        "top T3": (36, 192),
        "mid T1": (120, 157),
        "mid T2": (92, 180),
        "mid T3": (66, 202),
        "bot T1": (215, 239),
        "bot T2": (133, 237),
        "bot T3": (77, 234),
    },
    "Dire": {
        "top T1": (57, 44),
        "top T2": (137, 45),
        "top T3": (195, 48),
        "mid T1": (152, 124),
        "mid T2": (181, 102),
        "mid T3": (206, 79),
        "bot T1": (237, 174),
        "bot T2": (239, 133),
        "bot T3": (238, 92),
    },
}
PLACES = {
    "Radiant base": (45, 225),
    "Dire base": (225, 58),
    "Radiant top T1": (40, 110),
    "Radiant top T2": (37, 152),
    "Radiant bot T1": (215, 239),
    "Radiant bot T2": (133, 237),
    "Dire top T1": (57, 44),
    "Dire top T2": (137, 45),
    "Dire bot T1": (237, 174),
    "Dire bot T2": (239, 133),
    "Radiant mid T1": (120, 157),
    "Dire mid T1": (152, 124),
    "mid river": (137, 141),
    "top river": (112, 88),
    "top Roshan pit": (90, 100),
    "bottom river": (200, 190),
    "bottom Roshan pit": (185, 183),
    "Radiant jungle (top side)": (75, 150),
    "Radiant jungle (bottom side)": (150, 205),
    "Dire jungle (top side)": (125, 70),
    "Dire jungle (bottom side)": (205, 135),
    "top lane": (30, 70),
    "bottom lane": (245, 215),
}


def to1080(frame):
    h, w = frame.shape[:2]
    if h == 1080:
        return frame
    return cv2.resize(frame, (round(w * 1080 / h), 1080), interpolation=cv2.INTER_AREA)


def _icon(path, size):
    """Load art at a given size. Returns (bgr on black, alpha mask)."""
    img = cv2.imread(str(path), cv2.IMREAD_UNCHANGED)
    if img is None:
        return None, None
    img = cv2.resize(img, size, interpolation=cv2.INTER_AREA)
    if img.ndim == 2 or img.shape[2] == 3:
        return img, None
    a = img[..., 3]
    return (img[..., :3] * (a[..., None] / 255.0)).astype(np.uint8), a


def place_name(x, y):
    return min(PLACES, key=lambda k: (PLACES[k][0] - x) ** 2 + (PLACES[k][1] - y) ** 2)


class Eyes:
    def __init__(self, kb):
        self.kb = kb
        self.portraits = {}
        for p in sorted((ASSETS / "heroes").glob("*.png")):
            img = cv2.imread(str(p), cv2.IMREAD_GRAYSCALE)
            img = cv2.resize(img, (256, 144))
            self.portraits[p.stem] = [
                cv2.resize(img, None, fx=s, fy=s, interpolation=cv2.INTER_AREA) for s in (0.23, 0.25, 0.27, 0.29, 0.31)
            ]
        self.items = {}
        for p in sorted((ASSETS / "items").glob("*.png")):
            if p.stem not in kb.items:
                continue
            for w, h in ((56, 41), (58, 42), (60, 44), (62, 45)):
                # trimmed: hotkey label (top left) and charges/mana cost (bottom right) cover the rest
                t = _icon(p, (w, h))[0][5 : h - 14, 14:-5]
                if t.std() > 8:
                    self.items[p.stem, w] = t
        self.map_scale = None
        self.guesses = []  # (best guess, score, lead) per portrait, to explain a miss

    # ---------- top bar ----------
    def _slots(self, f):
        cx = f.shape[1] / 2
        for i in range(10):
            x = cx + SIDE_X[i // 5] + (i % 5) * SLOT_W
            yield i, f[8:36, int(x + 10) : int(x + 52)]

    def heroes(self, f):
        """Ten names (or None when unsure). Slots 0-4 are Radiant, 5-9 Dire."""
        out, self.guesses = [], []
        for _, patch in self._slots(f):
            g = cv2.cvtColor(patch, cv2.COLOR_BGR2GRAY)
            if g.std() < 8:
                self.guesses.append(("empty", 0.0, 0.0))
                out.append(None)
                continue
            r = sorted(
                (
                    (max(cv2.matchTemplate(t, g, cv2.TM_CCOEFF_NORMED).max() for t in ts), n)
                    for n, ts in self.portraits.items()
                ),
                reverse=True,
            )
            self.guesses.append((r[0][1], float(r[0][0]), float(r[0][0] - r[1][0])))
            out.append(r[0][1] if r[0][0] > 0.74 and r[0][0] - r[1][0] > 0.1 else None)
        return out

    def dead(self, f):
        """Dead heroes have a greyed-out portrait."""
        out = []
        for _, patch in self._slots(f):
            hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
            out.append(bool(hsv[..., 1].mean() < 35 and patch.std() > 8))
        return out

    # ---------- bottom panel ----------
    def hp_width(self, f):
        """Width in pixels of the green part of the health bar; 0 when no bar is on screen."""
        cx = f.shape[1] // 2
        band = cv2.cvtColor(f[1037:1041, cx - 260 : cx + 190], cv2.COLOR_BGR2HSV)
        green = ((band[..., 0] > 35) & (band[..., 0] < 80) & (band[..., 1] > 90) & (band[..., 2] > 70)).mean(0) > 0.5
        edges = np.flatnonzero(np.diff(np.r_[0, green.astype(np.int8), 0]))
        return int(max(edges[1::2] - edges[::2], default=0))

    def inventory(self, f):
        """Items in the six main slots. The panel moves with ability count, so search for it."""
        cx = f.shape[1] // 2
        region = f[930:1045, cx + 120 : cx + 370]
        hits = []  # 0.83: measured gap between false matches (0.80 at most) and real items (0.85 or more)
        for (name, _), t in self.items.items():
            m = cv2.matchTemplate(region, t, cv2.TM_CCOEFF_NORMED)
            _, v, _, (x, y) = cv2.minMaxLoc(m)
            if v > 0.83:
                hits += [(float(m[b, a]), name, int(a), int(b)) for b, a in zip(*np.where(m > 0.83))]
        hits.sort(reverse=True)
        kept = []
        for v, name, x, y in hits:
            if kept:
                gx, gy = (x - kept[0][2]) % 65.3, (y - kept[0][3]) % 48
                if min(gx, 65.3 - gx) > 6 or min(gy, 48 - gy) > 6:
                    continue  # not on the slot grid: a false match on scenery
            if all(abs(x - a) > 30 or abs(y - b) > 25 for _, _, a, b in kept):
                kept.append((v, name, x, y))
        return [n for _, n, *_ in sorted(kept, key=lambda k: (round(k[3] / 48), k[2]))]

    # ---------- minimap ----------
    @staticmethod
    def _buildings(corner):
        b, g, r = (corner[..., i].astype(np.int16) for i in range(3))
        out = {}
        for team, mask in (("ally", (g > 190) & (r < 95) & (b < 95)), ("enemy", (r > 190) & (g < 75) & (b < 75))):
            n, _, st, ce = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
            out[team] = ce[1:][st[1:, 4] >= 14]
        return out

    def towers(self, f):
        """{'side': 'Radiant'|'Dire', 'standing': {side: set(names)}} or None if the map is unreadable.
        Allied buildings are green and enemy ones red, which also tells us which side we are on."""
        best = None
        for s in [self.map_scale] if self.map_scale else np.arange(0.9, 1.36, 0.05):
            size = round(280 * s)
            blobs = self._buildings(f[1080 - size : 1080, 0 : round(290 * s)])
            for side, ally, enemy in (("Radiant", "Radiant", "Dire"), ("Dire", "Dire", "Radiant")):
                standing = {}
                for team, pts in ((ally, blobs["ally"]), (enemy, blobs["enemy"])):
                    standing[team] = {
                        n
                        for n, (x, y) in TOWERS[team].items()
                        if len(pts) and (np.hypot(pts[:, 0] - x * s, pts[:, 1] - y * s).min() < 5 * s)
                    }
                score = sum(map(len, standing.values()))
                if best is None or score > best[0]:
                    best = (score, side, standing, float(s))
        if best[0] < (3 if self.map_scale else 12):
            return None
        self.map_scale = self.map_scale or best[3]
        return {"side": best[1], "standing": best[2]}

    def map_heroes(self, f, names):
        """{hero: (x, y)} for drafted heroes whose icon is visible on the minimap right now."""
        s = self.map_scale or 1.0
        size = round(280 * s)
        corner = f[1080 - size : 1080, 0 : round(290 * s)]
        found = {}
        for n in names:
            best = (0, None, 0)
            for z in (round(20 * s), round(22 * s), round(24 * s)):
                img, a = _cached_icon(n, z)
                if img is None:
                    break
                m = cv2.matchTemplate(corner, img, cv2.TM_CCOEFF_NORMED, mask=a)
                m[~np.isfinite(m)] = 0
                _, v, _, xy = cv2.minMaxLoc(m)
                best = max(best, (v, xy, z), key=lambda b: b[0])
            if best[0] > 0.8:
                found[n] = ((best[1][0] + best[2] / 2) / s, (best[1][1] + best[2] / 2) / s)
        return found

    # ---------- pictures for the model ----------
    @staticmethod
    def number_sheet(f):
        """The small HUD areas that contain numbers, packed into one picture."""
        w, cx = f.shape[1], f.shape[1] // 2
        # Wide on purpose: the panel grows with the number of abilities and the level sits at its far left.
        hud = f[908:1080, cx - 480 : cx + 480]
        c = np.zeros((262, hud.shape[1], 3), np.uint8)
        c[90:262] = hud
        for p, x in (
            (f[0:44, cx - 120 : cx + 120], 0),
            (f[55:130, 0:210], 290),
            (f[1030:1074, w - 290 : w - 100], 560),
        ):
            c[0 : p.shape[0], x : x + p.shape[1]] = p
        return cv2.resize(c, None, fx=1.3, fy=1.3, interpolation=cv2.INTER_CUBIC)

    def scene(self, f):
        return cv2.resize(f, (round(f.shape[1] * 0.5), 540), interpolation=cv2.INTER_AREA)

    def minimap(self, f):
        s = self.map_scale or 1.0
        return cv2.resize(
            f[1080 - round(280 * s) : 1080, 0 : round(290 * s)], (480, 464), interpolation=cv2.INTER_CUBIC
        )


_icons = {}


def _cached_icon(name, z):
    if (name, z) not in _icons:
        img, a = _icon(ASSETS / "icons" / f"{name}.png", (z, z))
        if img is not None:
            m = ((a > 128).astype(np.uint8) * 255) if a is not None else np.full((z, z), 255, np.uint8)
            a = cv2.merge([m] * 3)
        _icons[name, z] = (img, a)
    return _icons[name, z]


class HealthMeter:
    """Turns the bar width into a percentage, calibrated by the model's occasional exact reading."""

    def __init__(self):
        self.full, self.history = None, []

    def calibrate(self, width, hp, hp_max):
        if width and hp and hp_max and hp_max >= hp > hp_max * 0.15:
            self.full = width * hp_max / hp

    def update(self, width, now=None):
        now = time.monotonic() if now is None else now
        if not width or not self.full:
            return None, 0.0
        return self.track(min(1.0, width / self.full), now)

    def track(self, pct, now):
        """Remember the last two seconds of health. Returns it with how much was lost in that time."""
        self.history = [(t, p) for t, p in self.history if now - t < 2.0] + [(now, pct)]
        return pct, max(p for _, p in self.history) - pct
