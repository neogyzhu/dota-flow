"""Real model, real frames: scores what the coach sees and prints what it would say."""

import json
import time

import cv2

from .config import ASSETS, DATA
from .eyes import Eyes, to1080
from .install import fetch
from .state import Match


def run(brain, kb, advice=True):
    spec = json.loads((DATA / "eval_frames.json").read_text(encoding="utf-8"))
    eyes = Eyes(kb)
    score = {k: [0, 0, 0] for k in ("heroes", "deaths", "items", "numbers")}  # right, missing, wrong

    def mark(kind, got, want, label):
        i = 0 if got == want else 1 if got in (None, False) else 2
        score[kind][i] += 1
        if i:
            print(f"  {('', 'missing', 'WRONG')[i]} {label}: got {got}, should be {want}")

    for spec_frame in spec["frames"]:
        f = to1080(cv2.imread(str(fetch(spec["base"] + spec_frame["file"], ASSETS / "eval" / spec_frame["file"]))))
        want = spec_frame["read"]
        print(f"\n=== {want['clock']} {spec_frame['me'] or '(own hero not recognisable)'}")
        heroes, dead, items = eyes.heroes(f), eyes.dead(f), eyes.inventory(f)
        for i, h in enumerate(spec_frame["heroes"]):
            mark("heroes", heroes[i], h, f"hero {i}")
            mark("deaths", dead[i], i in spec_frame["dead"], f"death {i}")
        for i in set(items) | set(spec_frame["items"]):
            got, real = items.count(i), spec_frame["items"].count(i)
            mark("items", got if got >= real else None, real, i)
        answer = brain.read(eyes.number_sheet(f), heroes)
        for k, v in want.items():
            mark("numbers", answer[k], v, k)
        seen = Match(kb)  # the match decides: the player may be looking at a unit that isn't in it
        seen.heroes = heroes
        seen.set_read(answer)
        mark("numbers", seen.me, spec_frame["me"], "own hero")
        if not advice or not spec_frame["me"]:
            continue
        m = Match(kb)
        m.heroes, m.me_override, m.items = heroes, spec_frame["me"], items
        m.dead = dead
        m.set_read(answer)
        m.map_side = "Radiant" if spec_frame["heroes"].index(m.me) < 5 else "Dire"  # normally read from the towers
        m.place_me()
        print(m.facts())
        t = time.monotonic()
        m.plan = brain.strategy(m, eyes.minimap(f))
        print(f"\nPLAN ({time.monotonic() - t:.1f}s)\n" + json.dumps(m.plan, indent=1, ensure_ascii=False))
        for trigger in (None, "Enemy died" if any(dead) else None):
            t = time.monotonic()
            call = brain.call(m, eyes.scene(f), eyes.minimap(f), trigger)
            print(f"\nCALL ({time.monotonic() - t:.1f}s)\n" + json.dumps(call, indent=1, ensure_ascii=False))
            if call:
                m.calls.append(call)
            if not any(dead):
                break
    print("\nPERCEPTION      right  missing  wrong")
    for k, (a, b, c) in score.items():
        print(f"  {k:12} {a:6} {b:8} {c:6}")
