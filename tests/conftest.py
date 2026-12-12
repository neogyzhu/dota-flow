"""A fake Dota world: random art placed where the real HUD puts it. No game files, no network."""

import json

import cv2
import numpy as np
import pytest

from dotaflow import eyes, knowledge

RADIANT = ["axe", "luna", "lich", "zuus", "tiny"]
DIRE = ["sven", "lion", "viper", "puck", "bane"]
ITEMS = {"blink": 2250, "black_king_bar": 4050, "phase_boots": 1500}


def art(rng, w, h):
    small = rng.integers(0, 256, (h // 12 + 1, w // 12 + 1, 3), np.uint8)
    img = cv2.cvtColor(cv2.resize(small, (w, h), interpolation=cv2.INTER_CUBIC), cv2.COLOR_BGR2HSV)
    img[..., 1] = np.maximum(img[..., 1], 120)
    return cv2.cvtColor(img, cv2.COLOR_HSV2BGR)


@pytest.fixture
def world(tmp_path, monkeypatch):
    rng = np.random.default_rng(7)
    names = [*RADIANT, *DIRE, "pudge", "medusa"]
    heroes = {
        str(i): {"id": i, "name": f"npc_dota_hero_{n}", "localized_name": {"zuus": "Zeus"}.get(n, n.title())}
        for i, n in enumerate(names, 1)
    }
    items = {
        k: {
            "id": i,
            "dname": k.replace("_", " ").title(),
            "cost": c,
            "components": ["part"],
            "abilities": [],
            "attrib": [],
        }
        for i, (k, c) in enumerate(ITEMS.items(), 1)
    }
    for name, data in (("heroes", heroes), ("items", items), ("abilities", {}), ("hero_abilities", {})):
        (tmp_path / f"{name}.json").write_text(json.dumps(data))
    for d in ("heroes", "icons", "items", "popularity"):
        (tmp_path / d).mkdir()
    for n in names:
        cv2.imwrite(str(tmp_path / "heroes" / f"{n}.png"), art(rng, 256, 144))
        icon = cv2.cvtColor(cv2.resize(art(rng, 96, 96), (32, 32)), cv2.COLOR_BGR2BGRA)
        cv2.imwrite(str(tmp_path / "icons" / f"{n}.png"), icon)
    for k in items:
        cv2.imwrite(str(tmp_path / "items" / f"{k}.png"), art(rng, 88, 64))
    (tmp_path / "popularity" / "axe.json").write_text(json.dumps({"mid_game_items": {"1": 90, "2": 60, "3": 99}}))
    monkeypatch.setattr(eyes, "ASSETS", tmp_path)
    monkeypatch.setattr(knowledge, "ASSETS", tmp_path)
    monkeypatch.setattr(eyes, "_icons", {})
    monkeypatch.setattr(knowledge, "_ABILITIES", {})
    return tmp_path


@pytest.fixture
def kb(world):
    return knowledge.Knowledge()


@pytest.fixture
def screen(world):
    """Build a frame: screen(dead=[...], hp=0.5, we_are='Dire', fallen={('Dire', 'mid T1')}, width=2560)"""

    def build(dead=(), hp=1.0, we_are="Radiant", fallen=(), on_map=None, width=1920, map_scale=1.0):
        f = np.full((1080, width, 3), 60, np.uint8)
        cx = width / 2
        for i, h in enumerate([*RADIANT, *DIRE]):
            p = cv2.resize(cv2.imread(str(world / "heroes" / f"{h}.png")), (64, 36), interpolation=cv2.INTER_AREA)
            if i in dead:
                p = cv2.cvtColor(cv2.cvtColor(p, cv2.COLOR_BGR2GRAY) // 2, cv2.COLOR_GRAY2BGR)
            x = int(cx + eyes.SIDE_X[i // 5] + (i % 5) * eyes.SLOT_W)
            f[4:40, x : x + 62] = p[:, 1:63]
        c = width // 2
        f[1018:1043, c - 178 : c - 178 + round(313 * hp)] = (40, 150, 60)
        for n, item in enumerate(("blink", "black_king_bar")):
            img = cv2.resize(cv2.imread(str(world / "items" / f"{item}.png")), (60, 44), interpolation=cv2.INTER_AREA)
            f[942:986, c + 152 + 65 * n : c + 212 + 65 * n] = img
        s = map_scale
        top = 1080 - round(280 * s)
        f[top:, : round(290 * s)] = (40, 35, 30)
        for side, towers in eyes.TOWERS.items():
            color = (0, 255, 0) if side == we_are else (0, 0, 255)
            for name, (x, y) in towers.items():
                if (side, name) not in fallen:
                    a, b = round(x * s), top + round(y * s)
                    f[b - 3 : b + 3, a - 3 : a + 3] = color
        for h, (x, y) in (on_map or {}).items():
            icon = cv2.resize(cv2.imread(str(world / "icons" / f"{h}.png")), (22, 22), interpolation=cv2.INTER_AREA)
            f[top + y - 11 : top + y + 11, x - 11 : x + 11] = icon
        return f

    return build
