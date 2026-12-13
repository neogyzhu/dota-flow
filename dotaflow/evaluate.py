"""Real model, real frames: scores what the coach sees and prints what it would say."""

import json
import time
from collections import Counter

import cv2
import numpy as np

from . import playbook
from .config import ASSETS, DATA
from .eyes import PLACES, TOWERS, Eyes, to1080
from .install import fetch
from .state import Match, parse_clock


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
            call = brain.call(m, eyes.minimap(f), trigger)
            print(f"\nCALL ({time.monotonic() - t:.1f}s)\n" + json.dumps(call, indent=1, ensure_ascii=False))
            if call:
                m.calls.append(call)
            if not any(dead):
                break
    print("\nPERCEPTION      right  missing  wrong")
    for k, (a, b, c) in score.items():
        print(f"  {k:12} {a:6} {b:8} {c:6}")


# ---------- does the advice fit the situation? ----------
def situation(kb, spec):
    """A Match set up by hand from data/scenarios.json, as if it had been watched."""
    m, now = Match(kb), time.monotonic()
    m.heroes = spec["us"] + spec["them"] if spec["side"] == "Radiant" else spec["them"] + spec["us"]
    m.me_override, m.map_side, m.icons_work = spec["me"], spec["side"], True
    m.position_override = spec.get("position")
    m._clock = (parse_clock(spec["clock"]), now)
    for side in TOWERS:
        m.standing[side] = set(TOWERS[side]) - set(spec.get("fallen", {}).get(side, []))
        m._tower_up |= {(side, t) for t in m.standing[side]}
    m.towers_known = True
    for hero, place in spec["seen"].items():
        where, _, ago = place.partition("@")
        x, y = PLACES[where] if where in PLACES else TOWERS[where.split()[0]][where.split(" ", 1)[1]]
        # Heroes at the same place stand next to each other, not inside each other.
        k = list(spec["seen"]).index(hero)
        m.seen[hero] = (x + (k % 3 - 1) * 7, y + (k // 3 % 3 - 1) * 7, now - float(ago or 0))
    m.dead = [h in spec.get("dead", []) for h in m.heroes]
    a, b = spec.get("kills", [3, 3])
    ours, theirs = ("score_radiant", "score_dire") if spec["side"] == "Radiant" else ("score_dire", "score_radiant")
    m.read = {ours: a, theirs: b, "tp": 1} | spec["numbers"]
    m.health = spec.get("health", 0.9)
    m.lane_seen = {h: Counter({lane: 15}) for h, lane in spec.get("lanes", {}).items()}  # as if watched since 0:30
    return m


def draw(m):
    """The minimap as the model would see it: squares are towers, dots are heroes, green is us."""
    img, now = np.full((280, 290, 3), (45, 50, 40), np.uint8), time.monotonic()
    cv2.line(img, (30, 60), (245, 215), (90, 80, 50), 14)  # river
    for side, names in m.standing.items():
        for t in names:
            x, y = TOWERS[side][t]
            cv2.rectangle(img, (x - 4, y - 4), (x + 4, y + 4), (0, 220, 0) if side == m.side else (0, 0, 220), -1)
    for h, (x, y, at) in m.seen.items():
        if now - at < 3 and not m.is_dead(h):
            cv2.circle(img, (x, y), 7, (120, 255, 120) if h in m.team() else (120, 120, 255), -1)
    return cv2.resize(img, (480, 464), interpolation=cv2.INTER_CUBIC)


def scenarios(brain, kb, times=1):
    """Every situation in data/scenarios.json: is the first answer allowed, is the shown one, and is it varied?"""
    specs = json.loads((DATA / "scenarios.json").read_text(encoding="utf-8"))["scenarios"]
    total = dict.fromkeys(("calls", "first_ok", "shown", "keep", "silent", "wanted", "plans", "plan_first_ok"), 0)
    for spec in specs:
        print(f"\n=== {spec['name']}")
        for _ in range(times):
            m = situation(kb, spec)
            s = playbook.assess(m, time.monotonic())
            if not total["calls"]:
                print(m.facts(s))
            planned = len(brain.tried["plan"])
            m.plan = brain.strategy(m, draw(m), s=s)
            total["plans"] += 1
            total["plan_first_ok"] += all(list(brain.tried["plan"])[planned:])
            print(f"  plan  [{m.plan['focus']}] {m.plan['headline']} | {m.plan['my_job']} | where: {m.plan['where']}")
            print(f"        fight when: {m.plan['fight_when']} | avoid: {m.plan['avoid']}")
            fresh, s = situation(kb, spec), None  # the plan took a while, and sightings must not age meanwhile
            fresh.plan, m = m.plan, fresh
            before = len(brain.tried["call"])
            out = brain.call(m, draw(m), spec.get("trigger"), s=s)
            total["calls"] += 1
            tries = list(brain.tried["call"])[before:]
            action = out["action"] if out else "silent"
            total["first_ok"] += not tries or tries[0]
            total["keep"] += action == "keep"
            total["silent"] += action == "silent"
            total["shown"] += action not in ("keep", "silent")
            total["wanted"] += action in spec["fits"]
            mark = "ok " if action in spec["fits"] else "ODD"
            print(
                f"  call  {mark} [{action}] {out.get('call', '') if out else ''} | {out.get('why', '') if out else ''}"
            )
    n = total["calls"]
    print(f"\nADVICE RULES, {n} calls: {total['first_ok']} allowed at the first try, {total['shown']} shown, ", end="")
    print(
        f"{total['keep']} nothing new, {total['silent']} withheld. Fits the situation: {total['wanted']} of {n}. ",
        end="",
    )
    print(f"Plans allowed at the first try: {total['plan_first_ok']}")
    return total
