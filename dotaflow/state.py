"""What we know about the match. Only facts seen on screen go in here; unknown stays None."""

import re
import threading
import time
from collections import Counter, deque

from . import playbook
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
        self.roster = {"Radiant": [], "Dire": []}  # names Dota told us, which may not have a portrait slot yet
        self.own = None  # gsi.Player: exact data about our hero, while Dota is sending it
        self.me_fed = None  # our hero according to Dota
        self.exact_sides, self.everyone, self.paused = set(), False, False
        self.me_votes, self.name_read = Counter(), None
        self.me_override = None
        self.on_hud, self._hud_used = None, None  # the hero selected on screen, and the one at the last correction
        self.map_side = None
        self.standing = {s: set(t) for s, t in TOWERS.items()}
        self._tower_up, self._tower_gone, self.towers_known = set(), {}, False
        self.seen = {}  # hero -> (x, y, monotonic time)
        self.icons_work = False
        self._clock = None  # (clock value, monotonic time)
        self.read, self._printed = {}, None  # _printed: the last clock exactly as read, and when
        self.items = []
        self.health, self.health_drop = None, 0.0
        self.events, self.samples = deque(maxlen=200), []
        self.triggers = []
        self.deaths = []  # (clock, what the situation was), for the review
        self.calls = deque(maxlen=40)
        self.plan = None
        self.lane_seen, self._lane_at = {}, 0.0  # hero -> how often it was seen in each lane early on
        self.position_override = None  # 1-5, chosen by the player
        self.fallen = deque(maxlen=20)  # (time, hero, where or None) for every death
        self.trail = deque(maxlen=40)  # once a second: own health and mana, heroes around us, enemies missing

    # ---------- identity ----------
    @property
    def me(self):
        if self.me_fed or self.me_override:
            return self.me_fed or self.me_override
        # The most-read name wins, so clicking on another hero for a moment does no harm.
        top = self.me_votes.most_common(1)
        return top[0][0] if top else None

    @property
    def side(self):
        for side, names in self.roster.items():
            if self.me in names:
                return side
        if self.me in self.heroes:
            return "Radiant" if self.heroes.index(self.me) < 5 else "Dire"
        return self.map_side

    def team(self, ours=True):
        if not self.side:
            return []
        side = self.side if ours else "Dire" if self.side == "Radiant" else "Radiant"
        seen = [h for h in (self.heroes[:5] if side == "Radiant" else self.heroes[5:]) if h]
        return (seen + [h for h in self.roster[side] if h not in seen])[:5]

    def is_dead(self, hero):
        if self.own and hero == self.me:
            return not self.own.alive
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
        """The player corrects us: take the hero they just clicked on, or else step to the next one in this match."""
        with self.lock:
            if self.own and not self.everyone:
                return self.me  # Dota itself told us: nothing to correct
            named = [*self.heroes, *self.roster["Radiant"], *self.roster["Dire"]]
            options = list(dict.fromkeys(h for h in named if h))
            clicked = self.on_hud if self.on_hud not in (self.me, self._hud_used) else None
            self._hud_used = self.on_hud  # pressing again without another click means: not this one either
            if clicked or options:
                i = options.index(self.me) + 1 if self.me in options else 0
                self.me_override = clicked or options[i % len(options)]
                self.me_fed = None
                self.plan = None
                self.calls.clear()
            return self.me_override

    # ---------- updates ----------
    def clock(self, now=None):
        if not self._clock:
            return None
        if self.paused:
            return self._clock[0]
        return self._clock[0] + (time.monotonic() if now is None else now) - self._clock[1]

    def event(self, text, trigger=True):
        with self.lock:
            c = self.clock()
            self.events.append((c, text))
            step("STATE", text + (" -> asking for a new call" if trigger else ""))
            if trigger:
                self.triggers.append(text)

    # ---------- Dota's data feed ----------
    def set_feed(self, s):
        """Merge what Dota sent. It is exact, so it wins over the screen for everything it covers."""
        with self.lock:
            p, joined = self._followed(s), s.spectating and not self.everyone
            if s.spectating:
                self.on_hud = next((x.hero for x in s.players.values() if x.selected), self.on_hud)
            self.paused, self.everyone = s.paused, s.spectating
            if s.clock is not None:
                self._clock = (s.clock, s.at)
            self.read |= {k: v for k, v in s.score.items() if v is not None}
            for side, names in s.roster.items():
                other = self.roster["Dire" if side == "Radiant" else "Radiant"]
                for n in names:  # an illusion can carry the other team's hero, so the first claim stands
                    if n not in self.roster[side] + other and len(self.roster[side]) < 5:
                        self.roster[side].append(n)
            if p:
                if self.me_fed != p.hero:
                    if self.me and self.me != p.hero:
                        step("GSI", f"Dota says you are {self.kb.name(p.hero)}, not {self.kb.name(self.me)}")
                        self.plan = None
                        self.calls.clear()
                    self.me_fed = p.hero
                before, self.own, self.map_side = self.own, p, p.side
                self.read |= {k: v for k, v in p.numbers.items() if v is not None}
                self.items = [k for k, _ in p.items + p.stored]
                self._match_portraits()
                if p.hero in self.heroes:
                    self.dead[self.heroes.index(p.hero)] = not p.alive
                if before and before.hero == p.hero and before.alive != p.alive:
                    self._life(p.hero, not p.alive)
            self._match_portraits()
            if self.everyone:
                for i, h in enumerate(self.heroes):
                    if h in s.players and h != self.me and self.dead[i] == s.players[h].alive:
                        self.dead[i] = not s.players[h].alive
                        if not joined:  # who was dead when we started watching is not news
                            self._life(h, self.dead[i])
            for side, names in s.towers.items():
                first = side not in self.exact_sides
                self.exact_sides.add(side)
                for t in self.standing[side] - names:
                    self.standing[side].discard(t)
                    if not first or (side, t) in self._tower_up:
                        self._tower_fell(side, t)
                self.standing[side] = set(names)
                self._tower_up |= {(side, t) for t in names}
            self._know_towers()
            if s.places:
                self.set_positions({h: self._nearest(h, spots) for h, spots in s.places.items()}, s.at)
                self.icons_work = s.has_map
            self._sample(s.at)

    def lose_feed(self):
        """Dota went silent. Drop what would go stale; the screen takes over from here."""
        with self.lock:
            # Enemies stay "last seen" where they were. Our own team isn't missing, we just can't see it any more.
            self.seen = {h: at for h, at in self.seen.items() if h in self.team(False)}
            self.icons_work = False
            self.own, self.paused, self.everyone = None, False, False
            self.exact_sides = set()

    def _followed(self, s):
        """The player we coach. When spectating: the player's choice, or the first hero they selected."""
        if not s.spectating:
            return next(iter(s.players.values()), None)
        top = [h for h, _ in self.me_votes.most_common(1)]
        chosen = [p.hero for p in s.players.values() if p.selected]
        return next((s.players[h] for h in (self.me_fed, self.me_override, *chosen, *top) if h in s.players), None)

    def _nearest(self, hero, spots):
        """Illusions share the hero's name. Keep following the icon closest to where the hero was."""
        x, y, _ = self.seen.get(hero, (*spots[0], 0))
        return min(spots, key=lambda p: (p[0] - x) ** 2 + (p[1] - y) ** 2)

    def _match_portraits(self):
        """Use Dota's names to correct portraits the screen got wrong and to fill one it could not recognise."""
        for side, first in (("Radiant", 0), ("Dire", 5)):
            slots, names = range(first, first + 5), self.roster[side]
            for i in slots:
                if self.heroes[i] and not self.possible(i, self.heroes[i]):
                    step("GSI", f"slot {i + 1} looked like {self.kb.name(self.heroes[i])}, who is not on that team")
                    self.heroes[i] = None
            left = [n for n in names if n not in self.heroes]
            gaps = [i for i in slots if not self.heroes[i]]
            if self.everyone or len(left) == len(gaps) == 1:
                for i, n in zip(gaps, left):
                    self.heroes[i] = n
                    step("STATE", f"{self.kb.name(n)} fills unrecognised slot {i + 1}")

    def possible(self, slot, hero):
        """Does this portrait fit with the names Dota gave us?"""
        ours, other = ("Radiant", "Dire") if slot < 5 else ("Dire", "Radiant")
        return hero not in self.roster[other] and (hero in self.roster[ours] or len(self.roster[ours]) < 5)

    def add_portraits(self, found):
        """Heroes recognised in the top bar. Returns True if anything is new."""
        with self.lock:
            before = list(self.heroes)
            for i, h in enumerate(found):
                if h and not self.heroes[i] and h not in self.heroes and self.possible(i, h):
                    self.heroes[i] = h
            self._match_portraits()
            self.place_me()
            return self.heroes != before

    def _tower_fell(self, side, t):
        self.event(f"{'Our' if side == self.side else 'Enemy'} {t} tower fell")

    def _know_towers(self):
        # Until every tower was either seen or missing long enough, we don't know the map yet.
        self.towers_known = all((s, t) in self._tower_up for s in TOWERS for t in self.standing[s])

    def _life(self, h, died):
        """A hero died or came back."""
        me, who = h == self.me, self.kb.name(h)
        if died:
            self.fallen.append((time.monotonic(), h, self.seen[h][:2] if h in self.seen else None))
        if died and me and self.clock() is not None:
            self.deaths.append((self.clock(), self._death_context()))
        if died:
            text = "You died" if me else f"{'Ally' if h in self.team() else 'Enemy'} {who} died"
            self.event(f"{text} ({self.numbers_in_words()})", trigger=me or not self._elsewhere(h))
        else:
            self.event("You respawned" if me else f"{who} respawned", trigger=me)

    def _elsewhere(self, h):
        """Is this another lane's business? A death far away is no reason to disturb a laning player."""
        a, b = self.seen.get(self.me), self.seen.get(h)
        return bool(a and b and (self.clock() or 0) < 600 and playbook.dist(a, b) > 3500)

    def set_dead(self, flags):
        with self.lock:
            for i, d in enumerate(flags):
                h = self.heroes[i]
                if self.everyone or (self.own and h == self.me):
                    continue  # Dota tells us exactly
                self._dead_count[i] = self._dead_count[i] + 1 if d != self.dead[i] else 0
                if h and self._dead_count[i] >= self.DEAD_TICKS:
                    self.dead[i], self._dead_count[i] = d, 0
                    self._life(h, d)

    def set_towers(self, result, now=None):
        if not result:
            return
        now = time.monotonic() if now is None else now
        with self.lock:
            if not self.own:
                self.map_side = result["side"]
            for side, names in result["standing"].items():
                if side in self.exact_sides:
                    continue
                for t in TOWERS[side]:
                    key = (side, t)
                    if t in names:
                        self._tower_up.add(key)
                        self._tower_gone.pop(key, None)
                        self.standing[side].add(t)
                    elif t in self.standing[side] and now - self._tower_gone.setdefault(key, now) > self.TOWER_GONE:
                        self.standing[side].discard(t)
                        if key in self._tower_up:  # towers lost before we started are not news
                            self._tower_fell(side, t)
            self._know_towers()

    def set_positions(self, found, now=None):
        now = time.monotonic() if now is None else now
        with self.lock:
            self.icons_work = self.icons_work or bool(found)
            self.seen.update({h: (*xy, now) for h, xy in found.items()})
            c = self.clock(now)
            if c is not None and playbook.CREEPS_MEET <= c <= 300 and now - self._lane_at >= 1:
                self._lane_at = now
                for h, xy in found.items():
                    mates = self.team() if h in self.team() else self.team(False)
                    group = sum(playbook.dist(xy, found[x]) < playbook.NEAR for x in mates if x in found)
                    if c < 90 and group >= 3:
                        continue  # still together after a fight at level 1: that is nobody's lane
                    if lane := playbook.lane_at(*xy):
                        self.lane_seen.setdefault(h, Counter())[lane] += 1

    def set_read(self, r, now=None):
        """A reading of the HUD numbers. Implausible values are dropped, not stored."""
        now = time.monotonic() if now is None else now
        with self.lock:
            c = parse_clock(r.get("clock"))
            c, counting = self._signed(c, now)
            if counting:
                self._clock = (c, now)
            elif c is not None:
                old = self.clock(now)
                # A big jump must be seen twice, so one misread digit can't move the clock.
                if old is None or abs(c - old) < 20 or abs(c - self.read.get("_jump", 1e9)) < 20:
                    self._clock = (c, now)
                self.read["_jump"] = c
            self.name_read = r.get("name_read") or self.name_read
            hero = r.get("hero")
            # A special portrait (arcana, persona) can hide our own hero in the top bar. Trust the printed name then.
            if hero and (hero in self.heroes or None in self.heroes):
                before, self.on_hud = self.me, hero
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
            self._sample(now)

    def _signed(self, c, now):
        """Before the creeps the clock counts down. Without this, 0:40 left would look like 0:40 played.
        Returns (clock, whether it is certainly counting down)."""
        before, self._printed = self._printed, (c, now)
        if c is None or not before or before[0] is None or not 0 <= c <= before[0] - 2 or before[0] > 100:
            return c, False
        return (-c, True) if abs(before[0] - c - (now - before[1])) < 2.5 else (c, False)

    def _sample(self, now):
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

    # ---------- what the playbook asks ----------
    def score_lead(self):
        a, b = (self.read.get(k) for k in ("score_radiant", "score_dire"))
        if a is None or b is None:
            return 0
        return a - b if self.side == "Radiant" else b - a

    def health_now(self):
        if self.health is not None:
            return self.health
        hp, top = self.read.get("hp"), self.read.get("hp_max")
        return hp / top if hp is not None and top else None

    def teleport_ready(self):
        return bool(self.read.get("tp")) and not (self.own and self.own.tp_cooldown)

    def has(self, *items):
        """True or False when we know, None when we only have the screen, which can miss an item."""
        return True if any(i in self.items for i in items) else False if self.own else None

    def died_near(self, at, now):
        return any(now - t < 8 and xy and playbook.dist(xy, at) < playbook.NEAR for t, _, xy in self.fallen)

    def tower_threat(self, now=None):
        """Our tower with at least two enemies in front of it, or None."""
        now = time.monotonic() if now is None else now
        here = [self.seen[h] for h in self.team(False) if h in self.seen and not self.is_dead(h)]
        for t in sorted(self.standing.get(self.side, ())):
            spot = TOWERS[self.side][t]
            if sum(now - s[2] < 4 and playbook.dist(s, spot) < 1000 for s in here) >= 2:
                return t
        return None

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

    def _own_kit(self, own):
        kb = self.kb
        items = [kb.item_name(k) + (f" (cooldown {cd} s)" if cd else "") for k, cd in own.items]
        out = ["YOUR ITEMS " + (", ".join(items) or "none")]
        if own.stored:
            out.append("IN BACKPACK OR STASH, not usable now: " + ", ".join(kb.item_name(k) for k, _ in own.stored))
        ready, waiting = [], []
        for key, level, cooldown, castable, passive in own.spells:
            name = kb.spell_name(key, own.hero)
            if not name or not level or passive:
                continue  # cosmetics, hidden, not learned, or nothing to press
            if cooldown:
                waiting.append(f"{name} ({cooldown} s)")
            elif castable or not own.alive:
                ready.append(name)
            else:
                waiting.append(f"{name} (no mana or disabled)")
        if ready or waiting:
            out.append(f"YOUR SPELLS ready: {', '.join(ready) or 'none'}; not ready: {', '.join(waiting) or 'none'}")
        return out

    def facts(self, s=None):
        """Everything we know, in words. `s` is the playbook's view of this moment."""
        with self.lock:
            now, r, kb = time.monotonic(), self.read, self.kb
            c = self.clock(now)
            enemy_side = "Dire" if self.side == "Radiant" else "Radiant"
            s = s or playbook.assess(self, now)
            out = [f"CLOCK {mmss(c)}"] if c is not None else []
            out += playbook.describe(self, s)
            ours, theirs = (
                ("score_radiant", "score_dire") if self.side == "Radiant" else ("score_dire", "score_radiant")
            )
            if r.get(ours) is not None and r.get(theirs) is not None:
                out.append(f"KILLS us {r[ours]} - {r[theirs]} them")
            out.append(f"ALIVE {self.numbers_in_words()}")
            own = self.own
            me = [f"YOU are {kb.name(self.me)} on {self.side}"]
            if self.is_dead(self.me):
                me.append("DEAD right now" + (f", back in {own.respawn} s" if own and own.respawn else ""))
            elif self.health is not None:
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
            elif own and own.tp_cooldown:
                me.append(f"teleport on cooldown for {own.tp_cooldown} s")
            if own and own.buyback and c and c > 900:
                cost, wait = own.buyback
                rich = (r.get("gold") or 0) >= cost
                ready = f"not for {mmss(wait)}" if wait else "ready" if rich else "too expensive now"
                me.append(f"buyback {ready} ({cost} gold)")
            me.append(self.where(self.me, now) if self.me in self.seen else "position unknown")
            out.append(", ".join(me))
            if own:
                out += self._own_kit(own)
            else:
                out.append("YOUR ITEMS " + (", ".join(map(kb.item_name, self.items)) or "none recognised"))
            for title, team in (("OUR TEAMMATES", self.team()), ("THEIR HEROES (enemies)", self.team(False))):
                who = [f"{kb.name(h)} {self.where(h, now)}" for h in team if h != self.me]
                if len(team) < 5:
                    who.append(f"{5 - len(team)} hero not recognised")
                out.append(f"{title} " + ("; ".join(who) or "unknown"))
            if self.towers_known:
                if not s.laning:  # naming targets this early only tempts the model
                    out.append("THEIR outermost towers: " + ", ".join(self.next_towers(enemy_side)))
                out.append("OUR outermost towers: " + ", ".join(self.next_towers(self.side)))
                down = [9 - len(self.standing[s]) for s in (enemy_side, self.side)]
                out.append(f"TOWERS destroyed: we took {down[0]}, they took {down[1]}")
            if c is not None:
                soon = [f"{n} in {mmss(t)}" for n, t in kb.upcoming(c) if playbook.relevant(n, s)]
                out.append("COMING UP " + (", ".join(soon) or "nothing in the next 2 minutes"))
            if self.events:
                out.append(
                    "JUST HAPPENED " + "; ".join(f"{mmss(a) if a else '?'} {t}" for a, t in list(self.events)[-6:])
                )
            return "\n".join(out)
