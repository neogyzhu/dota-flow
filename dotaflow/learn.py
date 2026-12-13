"""Learning from the player's own matches: grade every call by what happened after it, and turn patterns into lessons.

Step one of docs/TRAINING.md. Nothing here changes the model. It measures which advice goes well for this player, and
tells the model about differences that are too big to be luck.
"""

import json
import math
from collections import defaultdict

from . import playbook
from .config import SESSIONS
from .trace import step

LOOKS = (60, 150)  # seconds after a call at which we look at the result
ENOUGH = 30  # calls of one kind before we draw any conclusion


def photo(m, s, now):
    """The numbers a call is judged by."""
    r = m.read
    foe = "Dire" if m.side == "Radiant" else "Radiant"
    return {
        "minute": round(s.minute, 2),
        "last_hits": r.get("last_hits"),
        "deaths": r.get("deaths"),
        "kills": r.get("kills"),
        "assists": r.get("assists"),
        "lead": m.score_lead(),
        "towers": len(m.standing[m.side]) - len(m.standing[foe]) if m.towers_known else 0,
        "health": m.health_now(),
        "at": m.seen[m.me][:2] if m.me in m.seen else None,
    }


def followed(action, a, b, fight_at):
    """Did the player do it? Only for moves where the numbers show it; None means we can't tell."""
    if action in ("farm_lane", "farm_jungle") and None not in (a["last_hits"], b["last_hits"]):
        return b["last_hits"] - a["last_hits"] >= 4
    if action in ("join_fight", "skip_fight") and fight_at and b["at"]:
        there = playbook.dist(b["at"], fight_at) < 2 * playbook.NEAR
        return there == (action == "join_fight")
    if action in ("play_safe", "heal") and None not in (a["deaths"], b["deaths"]):
        return b["deaths"] == a["deaths"]
    return None


class Grades:
    """Waits for the result of each call and writes it to the session log."""

    def __init__(self, recorder):
        self.rec, self.open = recorder, []

    def add(self, m, s, call, now):
        at = s.fight.at if s.fight else None
        self.open.append(
            {
                "m": m,
                "me": m.me,
                "at": now,
                "call": call,
                "s": s,
                "then": photo(m, s, now),
                "fight": at,
                "looks": list(LOOKS),
            }
        )

    def check(self, m, s, now):
        for g in list(self.open):
            if g["m"] is not m or g["me"] != m.me:  # another match, or the player corrected their hero
                self.open.remove(g)
            elif now - g["at"] >= g["looks"][0]:
                self.save(g, photo(m, s, now), g["looks"].pop(0))
                if not g["looks"]:
                    self.open.remove(g)

    def save(self, g, after, seconds):
        a, s = g["then"], g["s"]
        diff = {
            k: after[k] - a[k] if None not in (after[k], a[k]) else None
            for k in ("last_hits", "deaths", "lead", "towers")
        }
        row = {
            "after": seconds,
            "position": s.position,
            "phase": s.phase,
            "state": s.state,
            "minute": a["minute"],
            "action": g["call"]["action"],
            "call": g["call"]["call"],
            "followed": followed(g["call"]["action"], a, after, g["fight"]),
            "died": bool(diff["deaths"]),
            "last_hits": diff["last_hits"],
            "lead": diff["lead"],
            "towers": diff["towers"],
        }
        self.rec.save("outcome", row)
        if seconds == LOOKS[0]:
            said = {True: "followed", False: "not followed", None: "can't tell if followed"}[row["followed"]]
            result = "you died" if row["died"] else "you lived"
            step("LEARN", f"{seconds} s after '{row['call']}': {said}, {result}, kill lead {diff['lead']:+d}")

    def finish(self, m, feed):
        """The match ended: keep the result next to everything we said."""
        self.open = []
        winner = str(((feed.raw or {}).get("map") or {}).get("win_team", "")).title() if feed else ""
        won = winner == m.side if winner in ("Radiant", "Dire") and m.side else None
        self.rec.save("result", {"won": won, "hero": m.me, "minutes": round((m.clock() or 0) / 60, 1)})


# ---------- over many matches ----------
def rows(folder=SESSIONS):
    for log in sorted(folder.glob("*/log.jsonl")):
        for line in log.read_text(encoding="utf-8").splitlines():
            try:
                r = json.loads(line)
            except ValueError:
                continue  # the PC was switched off while writing
            if r.get("kind") == "outcome" and r.get("after") == LOOKS[0]:
                yield r


def lessons(outcomes):
    """{position/phase: [sentence]}. Compares one kind of call with all other calls in the same position and stage."""
    groups = defaultdict(lambda: defaultdict(list))
    for r in outcomes:
        if r["followed"] is not False:  # advice that was ignored says nothing about the advice
            groups[f"{r['position']}/{r['phase']}"][r["action"]].append(r["died"])
    out = {}
    for where, by_action in groups.items():
        for action, died in by_action.items():
            rest = [d for a, ds in by_action.items() if a != action for d in ds]
            if len(died) < ENOUGH or len(rest) < ENOUGH:
                continue
            p, q = sum(died) / len(died), sum(rest) / len(rest)
            pool = (sum(died) + sum(rest)) / (len(died) + len(rest))
            spread = math.sqrt(max(pool * (1 - pool), 1e-9) * (1 / len(died) + 1 / len(rest)))
            if abs(p - q) > 2.6 * spread:  # about 1 in 100 by luck; we look at many pairs
                verdict = "be stricter before advising it" if p > q else "it keeps this player alive"
                out.setdefault(where, []).append(
                    f"After '{action}' the player died within a minute in {p:.0%} of {len(died)} cases, "
                    f"after other calls in {q:.0%}: {verdict}."
                )
    return out


def load(folder=SESSIONS):
    path = folder / "lessons.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def report(folder=SESSIONS):
    """`dotaflow learn`: show what the recorded matches say and store the lessons for the next match."""
    data = list(rows(folder))
    table = defaultdict(list)
    for r in data:
        table[(r["position"] or 0, r["phase"], r["action"])].append(r)
    print(f"{len(data)} graded calls\n\npos stage  move            calls  followed  died   kill lead")
    for (p, phase, action), rs in sorted(table.items()):
        known = [r["followed"] for r in rs if r["followed"] is not None]
        share = f"{sum(known) / len(known):.0%}" if known else "?"
        died, lead = sum(r["died"] for r in rs) / len(rs), sum(r["lead"] or 0 for r in rs) / len(rs)
        print(f"{p:3} {phase:6} {action:14} {len(rs):6} {share:>9} {died:5.0%} {lead:+10.2f}")
    found = lessons(data)
    folder.mkdir(exist_ok=True)
    (folder / "lessons.json").write_text(json.dumps(found, indent=1), encoding="utf-8")
    print("\nLessons the coach will use from now on:")
    for where, texts in found.items():
        for t in texts:
            print(f"- {where}: {t}")
    if not found:
        print(f"- none yet. A lesson needs at least {ENOUGH} calls of one kind and a difference that isn't luck.")
