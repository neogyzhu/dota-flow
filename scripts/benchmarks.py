"""Measure how strong teams really play, and write dotaflow/data/benchmarks.json. For developers, after a patch.

    .venv/bin/python scripts/benchmarks.py [days]

Downloads summaries of professional matches from OpenDota (no player names or ids are asked for or kept). The coach
itself only reads the finished file. See docs/decisions/0007.
"""

import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import httpx
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "dotaflow" / "data" / "benchmarks.json"
API = "https://api.opendota.com/api/explorer"
MINUTES = (2, 4, 5, 6, 8, 10, 12, 15, 20, 25, 30)
BUCKETS = ((0, 5), (5, 8), (8, 10), (10, 15), (15, 20), (20, 30), (30, 60))


def query(http, sql):
    for pause in (1, 10, 65, 65):
        time.sleep(pause)
        r = http.get(API, params={"sql": sql})
        if r.status_code == 200:
            return r.json()["rows"]
    raise SystemExit(f"OpenDota answered {r.status_code}: {r.text[:300]}")


def positions(rows):
    """Position 1-5 for one team, from the lane OpenDota saw each player in and their last hits at 10 minutes."""
    out = {}
    for lane, core, support in ((1, 1, 5), (3, 3, 4)):
        pair = sorted((r for r in rows if r["lane_role"] == lane), key=lambda r: -r["lh"][10])
        if len(pair) != 2:
            return None  # an unusual setup: leave it out instead of guessing
        out[pair[0]["player_slot"]], out[pair[1]["player_slot"]] = core, support
    mid = [r for r in rows if r["lane_role"] == 2]
    if len(mid) != 1:
        return None
    return out | {mid[0]["player_slot"]: 2}


def pct(values, *qs):
    return [round(float(np.percentile(values, q)), 1) for q in qs]


def fit_win(samples):
    """Chance to win from the score a player can see: kill lead, tower lead and the minute. Logistic regression."""
    ids = np.array([s[0] for s in samples])
    x = np.array([[k, t, k * m / 30, t * m / 30] for _, m, k, t, _ in samples], float)
    y = np.array([s[4] for s in samples], float)
    test = ids % 5 == 0  # split by match, never by moment
    w = np.zeros(x.shape[1])
    for _ in range(40):  # Newton steps; no constant, so an even game is exactly 50%
        p = 1 / (1 + np.exp(-x[~test] @ w))
        h = (x[~test] * (p * (1 - p))[:, None]).T @ x[~test] + np.eye(len(w)) * 1e-3
        w += np.linalg.solve(h, x[~test].T @ (y[~test] - p))
    p = 1 / (1 + np.exp(-x[test] @ w))
    table = []
    for lo in (0.5, 0.6, 0.7, 0.8, 0.9):
        m = (p >= lo) & (p < lo + 0.1)
        if m.sum() > 50:
            table.append([round(lo + 0.05, 2), round(float(y[test][m].mean()), 2), int(m.sum())])
    return {
        "weights": [round(float(v), 4) for v in w],
        "right_on_unseen_matches": round(float(((p > 0.5) == (y[test] > 0.5))[np.abs(p - 0.5) > 1e-9].mean()), 3),
        "predicted_vs_real": table,
    }


def main(days):
    since = int(time.time()) - days * 86400
    where = f"m.start_time > {since} and m.objectives is not null"
    http = httpx.Client(timeout=120, headers={"User-Agent": "python-httpx"})
    players, matches, fights = [], {}, []
    for part in range(8):  # in slices: the server stops long questions
        cut = f"{where} and m.match_id % 8 = {part}"
        players += query(
            http,
            "select p.match_id, p.player_slot, p.hero_id, p.lane_role, p.lh_t[1:31] lh, p.gold_t[1:31] gold, "
            "p.kills_log, p.obs_placed, p.camps_stacked, p.rune_pickups "
            f"from player_matches p join matches m using (match_id) where {cut} and array_length(p.lh_t, 1) > 11",
        )
        for r in query(http, f"select m.match_id, m.radiant_win, m.duration, m.objectives from matches m where {cut}"):
            matches[r["match_id"]] = r
        fights += query(
            http,
            "select m.match_id, (f->>'start')::int s, (f->>'deaths')::int d, "
            "(select json_agg((x->>'damage')::int > 0 or (x->>'deaths')::int > 0) "
            "from json_array_elements(f->'players') x) j "
            f"from matches m, unnest(m.teamfights) f where {cut}",
        )
        print(f"  {len(matches)} matches")

    teams, role = defaultdict(list), {}
    for p in players:
        teams[p["match_id"], p["player_slot"] < 128].append(p)
    for (match, _), rows in teams.items():
        if len(rows) == 5 and (who := positions(rows)):
            role |= {(match, slot): pos for slot, pos in who.items()}

    lh, worth, wards, stacks = (defaultdict(list) for _ in range(4))
    heroes = defaultdict(lambda: [0] * 5)
    kill_rows = defaultdict(list)
    early = defaultdict(int)
    for p in players:
        match, pos = p["match_id"], role.get((p["match_id"], p["player_slot"]))
        for k in p["kills_log"] or []:
            if "npc_dota_hero" in k["key"]:
                kill_rows[match].append((k["time"], p["player_slot"] < 128))
                if pos and k["time"] < 600:
                    early[pos] += 1
        if not pos:
            continue
        heroes[p["hero_id"]][pos - 1] += 1
        for m in MINUTES:
            if len(p["lh"]) > m:
                lh[pos, m].append(p["lh"][m])
                worth[pos, m].append(p["gold"][m])
        wards[pos].append(p["obs_placed"] or 0)
        stacks[pos].append(p["camps_stacked"] or 0)

    joined, seen = defaultdict(int), defaultdict(int)
    for f in fights:
        for i, here in enumerate(f["j"] or []):
            pos = role.get((f["match_id"], i if i < 5 else i + 123))
            for b in BUCKETS:
                if pos and b[0] * 60 <= f["s"] < b[1] * 60:
                    seen[pos, b] += 1
                    joined[pos, b] += bool(here)

    first, samples = defaultdict(list), []
    for match, m in matches.items():
        falls = [(o["time"], o.get("key") or "") for o in m["objectives"] if o["type"] == "building_kill"]
        towers = sorted((t, k) for t, k in falls if "tower" in k)
        rosh = [o["time"] for o in m["objectives"] if o["type"] == "CHAT_MESSAGE_ROSHAN_KILL"]
        for name, times in (
            ("roshan", rosh),
            ("any tier 1 tower", [t for t, k in towers if "tower1" in k]),
            ("mid tier 1 tower", [t for t, k in towers if "tower1_mid" in k]),
            ("any tier 2 tower", [t for t, k in towers if "tower2" in k]),
            ("high ground", [t for t, k in towers if "tower3" in k]),
        ):
            if times:
                first[name].append(min(times) / 60)
        for minute in range(5, min(50, m["duration"] // 60), 3):
            t = minute * 60
            kills = sum(1 if radiant else -1 for at, radiant in kill_rows[match] if at <= t)
            lead = sum(1 if "badguys" in k else -1 for at, k in towers if at <= t)
            samples.append((match, minute, kills, lead, m["radiant_win"]))

    size = len(matches)
    OUT.write_text(
        json.dumps(
            {
                "_comment": "Made by scripts/benchmarks.py from professional matches. Do not edit by hand.",
                "source": f"OpenDota, {size} professional matches, {days} days up to {time.strftime('%Y-%m-%d')}",
                "first_event_minutes": {
                    k: dict(zip(("p5", "p25", "p50"), pct(v, 5, 25, 50))) for k, v in first.items()
                },
                "last_hits": {p: {m: pct(lh[p, m], 25, 50, 75) for m in MINUTES} for p in range(1, 6)},
                "net_gold": {p: {m: pct(worth[p, m], 25, 50, 75) for m in MINUTES} for p in range(1, 6)},
                "fight_joined": {
                    p: {f"{b[0]}-{b[1]}": round(joined[p, b] / max(1, seen[p, b]), 2) for b in BUCKETS}
                    for p in range(1, 6)
                },
                "kills_before_10": {p: round(early[p] / max(1, len(wards[p])), 2) for p in range(1, 6)},
                "observer_wards": {p: pct(wards[p], 50)[0] for p in range(1, 6)},
                "camps_stacked": {p: pct(stacks[p], 50)[0] for p in range(1, 6)},
                "win_model": fit_win(samples),
                "hero_positions": {h: v for h, v in sorted(heroes.items()) if sum(v) >= 5},
            },
            indent=1,
        )
        .replace("\n    ", " ")
        .replace("\n   ]", "]"),
        encoding="utf-8",
    )
    print(f"wrote {OUT.name}: {len(role) // 5} teams with clear positions, {len(fights)} fights")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else 90)
