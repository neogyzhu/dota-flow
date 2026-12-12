"""What we know about the match. Only facts seen on screen go in here; unknown stays None."""

import re
import threading
import time
from collections import Counter, deque

from .eyes import TOWERS, place_name
from .trace import step


def mmss(s):
    s = int(s)
    return f"{'-' if s < 0 else ''}{abs(s) // 60}:{abs(s) % 60:02d}"


def parse_clock(text):
    try:
        m, s = str(text).strip().split(":")
        sign = -1 if m.startswith("-") else 1
        return sign * (abs(int(m)) * 60 + int(s)) if 0 <= int(s) < 60 else None
    except ValueError:
        return None


class Match:
    DEAD_TICKS = 3  # consecutive looks before a death counts, so one odd frame is ignored
    TOWER_GONE = 8.0  # seconds a tower must be missing: heroes and creeps often cover its icon

    def __init__(self, kb):
        self.kb, self.lock = kb, threading.RLock()
        self.heroes = [None] * 10
        self.dead = [False] * 10
        self._dead_count = [0] * 10
        self.me_votes, self.name_read = Counter(), None
        self.me_override = None
        self.map_side = None
        self.standing = {s: set(t) for s, t in TOWERS.items()}
        self._tower_up, self._tower_gone, self.towers_known = set(), {}, False
        self.seen = {}  # hero -> (x, y, monotonic time)
        self.icons_work = False
        self._clock = None  # (clock value, monotonic time)
        self.read = {}
        self.items = []
        self.health, self.health_drop = None, 0.0
        self.events, self.samples = deque(maxlen=200), []
        self.triggers = []
        self.deaths = []  # (clock, what the situation was), for the review
        self.calls = deque(maxlen=40)
        self.plan = None

    # ---------- identity ----------
    @property
    def me(self):
        if self.me_override:
            return self.me_override
        # The most-read name wins, so clicking on another hero for a moment does no harm.
        top = self.me_votes.most_common(1)
        return top[0][0] if top else None

    @property
    def side(self):
        if self.me in self.heroes:
            return "Radiant" if self.heroes.index(self.me) < 5 else "Dire"
        return self.map_side

    def team(self, ours=True):
        if not self.side:
            return []
        first = (self.side == "Radiant") == ours
        return [h for h in (self.heroes[:5] if first else self.heroes[5:]) if h]

    def is_dead(self, hero):
        return hero in self.heroes and self.dead[self.heroes.index(hero)]

    def ready(self):
        return not self.missing()

    def missing(self):
        """What the coach still needs before it can give advice, in words for the player."""
        out = []
        if not self.me:
            seen = f'last name read: "{self.name_read}"' if self.name_read else "no hero name read yet"
            out.append(f"your hero ({seen}). Click your hero, or press Ctrl+Alt+N")
        elif not self.side:
            out.append(
                f"your side: {self.kb.name(self.me)} is not recognised in the top bar and the minimap is unreadable"
            )
        elif not self.team(False):
            out.append("at least one enemy hero in the top bar")
        return out

    def place_me(self):
        """Our hero was read by name but not recognised in the top bar: fill the gap if only one fits."""
        if self.me and self.me not in self.heroes and self.map_side:
            first = 0 if self.map_side == "Radiant" else 5
            gaps = [i for i in range(first, first + 5) if not self.heroes[i]]
            if len(gaps) == 1:
                self.heroes[gaps[0]] = self.me
                step("STATE", f"{self.kb.name(self.me)} must be the unrecognised portrait in slot {gaps[0] + 1}")

    def next_hero(self):
        """The player corrects us: step through the heroes in this match."""
        with self.lock:
            options = [h for h in self.heroes if h]
            if options:
                i = options.index(self.me) + 1 if self.me in options else 0
                self.me_override = options[i % len(options)]
                self.plan = None
                self.calls.clear()
            return self.me_override

    # ---------- updates ----------
    def clock(self, now=None):
        if not self._clock:
            return None
        return self._clock[0] + (time.monotonic() if now is None else now) - self._clock[1]

    def event(self, text, trigger=True):
        with self.lock:
            c = self.clock()
            self.events.append((c, text))
            step("STATE", text + (" -> asking for a new call" if trigger else ""))
            if trigger:
                self.triggers.append(text)

    def set_dead(self, flags):
        with self.lock:
            for i, d in enumerate(flags):
                h = self.heroes[i]
                self._dead_count[i] = self._dead_count[i] + 1 if d != self.dead[i] else 0
                if h and self._dead_count[i] >= self.DEAD_TICKS:
                    self.dead[i], self._dead_count[i] = d, 0
                    who = "You" if h == self.me else self.kb.name(h)
                    ours = h in self.team()
                    if d and h == self.me and self.clock() is not None:
                        self.deaths.append((self.clock(), self._death_context()))
                    if d:
                        text = "You died" if h == self.me else f"{'Ally' if ours else 'Enemy'} {who} died"
                        self.event(f"{text} ({self.numbers_in_words()})")
                    else:
                        self.event("You respawned" if h == self.me else f"{who} respawned", trigger=h == self.me)

    def set_towers(self, result, now=None):
        if not result:
            return
        now = time.monotonic() if now is None else now
        with self.lock:
            self.map_side = result["side"]
            for side, names in result["standing"].items():
                for t in TOWERS[side]:
                    key = (side, t)
                    if t in names:
                        self._tower_up.add(key)
                        self._tower_gone.pop(key, None)
                        self.standing[side].add(t)
                    elif t in self.standing[side] and now - self._tower_gone.setdefault(key, now) > self.TOWER_GONE:
                        self.standing[side].discard(t)
                        if key in self._tower_up:  # towers lost before we started are not news
                            self.event(f"{'Our' if side == self.side else 'Enemy'} {t} tower fell")
            # Until every tower was either seen or missing long enough, we don't know the map yet.
            self.towers_known = all((s, t) in self._tower_up for s in TOWERS for t in self.standing[s])

    def set_positions(self, found, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            self.icons_work = self.icons_work or bool(found)
            self.seen.update({h: (*xy, now) for h, xy in found.items()})

    def set_read(self, r, now=None):
        """A reading of the HUD numbers. Implausible values are dropped, not stored."""
        now = time.monotonic() if now is None else now
        with self.lock:
            c = parse_clock(r.get("clock"))
            if c is not None:
                old = self.clock(now)
                # A big jump must be seen twice, so one misread digit can't move the clock.
                if old is None or abs(c - old) < 20 or abs(c - self.read.get("_jump", 1e9)) < 20:
                    self._clock = (c, now)
                self.read["_jump"] = c
            self.name_read = r.get("name_read") or self.name_read
            hero = r.get("hero")
            # A special portrait (arcana, persona) can hide our own hero in the top bar. Trust the printed name then.
            if hero and (hero in self.heroes or None in self.heroes):
                before = self.me
                self.me_votes[hero] += 1
                if before and self.me != before:
                    self.plan = None  # it was made for the wrong hero
            for k, hi in (("gold", 99999), ("level", 30), ("kills", 99), ("deaths", 99), ("assists", 99)):
                if isinstance(r.get(k), int) and 0 <= r[k] <= hi:
                    self.read[k] = r[k]
            for k in ("last_hits", "denies", "score_radiant", "score_dire", "hp", "hp_max", "mana", "mana_max"):
                if isinstance(r.get(k), int) and r[k] >= 0:
                    self.read[k] = r[k]
            if isinstance(r.get("tp"), int) and 0 <= r["tp"] <= 9:  # more than that is the cooldown, not the count
                self.read["tp"] = r["tp"]
            c = self.clock(now)
            if c is not None and c > 0 and (not self.samples or c - self.samples[-1]["clock"] >= 60):
                keys = ("level", "last_hits", "deaths", "gold")
                self.samples.append({"clock": c, "items": len(self.items)} | {k: self.read.get(k) for k in keys})

    # ---------- for the match review ----------
    def _death_context(self):
        now = time.monotonic()
        bits = [self.numbers_in_words()]
        if self.me in self.seen:
            bits.append("you were " + self.where(self.me, now).replace("MISSING", "last seen"))
        away = [h for h in self.team(False) if not self.is_dead(h) and now - self.seen.get(h, (0, 0, now))[2] > 8]
        if away:
            bits.append("not visible before it: " + ", ".join(map(self.kb.name, away)))
        if (self.read.get("gold") or 0) > 1500:
            bits.append(f"{self.read['gold']} gold unspent")
        return "; ".join(bits)

    def moments(self):
        """{'18:20': what happened}: the only things a review may talk about. Recorded, never guessed."""
        out = {mmss(c): f"You died. Situation: {text}" for c, text in self.deaths}
        rich = []
        for s in [*self.samples, {"clock": 0, "gold": 0}]:
            if (s["gold"] or 0) >= 2500:
                rich.append(s)
                continue
            if len(rich) >= 2:
                low = min(x["gold"] for x in rich)
                out[mmss(rich[0]["clock"])] = f"You held {low} gold or more until {mmss(rich[-1]['clock'])}"
            rich = []
        if self.towers_known:
            fell = [c for c, t in self.events if c and t.startswith("Enemy") and t.endswith("tower fell")]
            last = -999
            for c, t in self.events:
                up = re.search(r"^Enemy .* died .*UP ([2-5])", t)
                if c and up and c - last > 120 and not any(0 <= f - c <= 90 for f in fell):
                    out[mmss(c)] = f"Your team was {up[1]} heroes up and no enemy tower fell in the next 90 seconds"
                    last = c
        return out

    # ---------- derived facts ----------
    def numbers(self):
        # Count slots, not names: a hero we can't recognise is still alive and dangerous.
        radiant, dire = 5 - sum(self.dead[:5]), 5 - sum(self.dead[5:])
        ours, theirs = (radiant, dire) if self.side == "Radiant" else (dire, radiant)
        return f"{ours} v {theirs} alive"

    def numbers_in_words(self):
        """For the model: small models misread '4 v 5' about half the time."""
        ours, theirs = (int(x) for x in self.numbers().split()[:3:2])
        gap = ours - theirs
        verdict = "EVEN" if not gap else f"we are {'UP' if gap > 0 else 'DOWN'} {abs(gap)}"
        return f"we have {ours} heroes alive, they have {theirs}: {verdict}"

    def next_towers(self, side):
        """The outermost tower still standing in each lane."""
        out = []
        for lane in ("top", "mid", "bot"):
            left = sorted(t for t in self.standing[side] if t.startswith(lane))
            out.append(left[0] if left else f"{lane} barracks open")
        return out

    def where(self, hero, now=None):
        now = time.monotonic() if now is None else now
        if self.is_dead(hero):
            return "DEAD"
        if hero not in self.seen:
            return "not seen yet" if self.icons_work else "position unknown"
        x, y, t = self.seen[hero]
        ago = now - t
        return f"near {place_name(x, y)}" if ago < 3 else f"MISSING {int(ago)}s, last seen near {place_name(x, y)}"

    def facts(self):
        with self.lock:
            now, r, kb = time.monotonic(), self.read, self.kb
            c = self.clock(now)
            enemy_side = "Dire" if self.side == "Radiant" else "Radiant"
            out = []
            if c is not None:
                phase = "laning" if c < 600 else "mid game" if c < 1500 else "late game"
                out.append(f"CLOCK {mmss(c)} ({phase})")
            ours, theirs = (
                ("score_radiant", "score_dire") if self.side == "Radiant" else ("score_dire", "score_radiant")
            )
            if r.get(ours) is not None and r.get(theirs) is not None:
                out.append(f"KILLS us {r[ours]} - {r[theirs]} them")
            out.append(f"ALIVE {self.numbers_in_words()}")
            me = [f"YOU are {kb.name(self.me)} on {self.side}" + (", DEAD right now" if self.is_dead(self.me) else "")]
            if self.health is not None:
                me.append(f"health {self.health:.0%}")
            elif r.get("hp") is not None and r.get("hp_max"):
                me.append(f"health {r['hp'] / r['hp_max']:.0%}")
            if r.get("mana") is not None and r.get("mana_max"):
                me.append(f"mana {r['mana'] / r['mana_max']:.0%}")
            for k, label in (("level", "level"), ("gold", "gold"), ("last_hits", "last hits")):
                if r.get(k) is not None:
                    me.append(f"{label} {r[k]}")
            if r.get("kills") is not None and r.get("deaths") is not None:
                me.append(f"KDA {r['kills']}/{r['deaths']}/{r.get('assists', '?')}")
            if r.get("tp") == 0:
                me.append("NO teleport scroll")
            me.append(self.where(self.me, now) if self.me in self.seen else "position unknown")
            out.append(", ".join(me))
            out.append("YOUR ITEMS " + (", ".join(map(kb.item_name, self.items)) or "none recognised"))
            for title, team in (("OUR TEAMMATES", self.team()), ("THEIR HEROES (enemies)", self.team(False))):
                who = [f"{kb.name(h)} {self.where(h, now)}" for h in team if h != self.me]
                if len(team) < 5:
                    who.append(f"{5 - len(team)} hero not recognised")
                out.append(f"{title} " + ("; ".join(who) or "unknown"))
            if self.towers_known:
                out.append("ENEMY TOWERS you can take next: " + ", ".join(self.next_towers(enemy_side)))
                out.append("OUR outermost towers: " + ", ".join(self.next_towers(self.side)))
                down = [9 - len(self.standing[s]) for s in (enemy_side, self.side)]
                out.append(f"TOWERS destroyed: we took {down[0]}, they took {down[1]}")
            if c is not None:
                soon = [f"{n} in {mmss(t)}" for n, t in kb.upcoming(c)]
                out.append("COMING UP " + (", ".join(soon) or "nothing in the next 2 minutes"))
            if self.events:
                out.append(
                    "JUST HAPPENED " + "; ".join(f"{mmss(a) if a else '?'} {t}" for a, t in list(self.events)[-6:])
                )
            return "\n".join(out)
