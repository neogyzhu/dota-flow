"""The harness around the model: our position, the stage of the game, what is sensible now, what must not be said.

Code decides which moves are possible. The model picks one and explains it. Code checks the words before they are shown.
Knowledge is in data/playbook.json, measured timings in data/benchmarks.json. See docs/decisions/0007.
"""

import json
import math
import re
from dataclasses import dataclass, field
from itertools import permutations

from .config import DATA
from .eyes import PLACES, TOWERS, place_name

PLAYBOOK = json.loads((DATA / "playbook.json").read_text(encoding="utf-8"))
NUMBERS = json.loads((DATA / "benchmarks.json").read_text(encoding="utf-8"))
NAMES = {int(k): v for k, v in PLAYBOOK["names"].items()}
EARLIEST = {k: v["p5"] for k, v in NUMBERS["first_event_minutes"].items()}  # 95% of real matches are later than this

UNITS = 64.0  # Dota units per minimap pixel
SPEED = 330.0  # units per second, a hero with boots
NEAR = 1500.0  # close enough to act together
LANES = {
    "top": [(36, 192), (37, 152), (40, 110), (43, 62), (57, 44), (137, 45), (195, 48)],
    "mid": [(66, 202), (206, 79)],
    "bot": [(77, 234), (133, 237), (215, 239), (234, 224), (237, 174), (239, 133), (238, 92)],
}
LANE_WORD = {"top": "top", "mid": "mid", "bot": "bottom"}
SAFE_LANE = {"Radiant": "bot", "Dire": "top"}
CREEPS_MEET = 30  # seconds on the clock. Where heroes stand before that says nothing about their lane
LANE_SEEN = 5  # looks, one a second, before we believe somebody is laning there
LANING = ("start", "lane")
FARM_PLACES = (
    "Radiant jungle (top side)",
    "Radiant jungle (bottom side)",
    "Dire jungle (top side)",
    "Dire jungle (bottom side)",
    "top lane",
    "bottom lane",
    "mid river",
)


def dist(a, b):
    """Dota units between two minimap points."""
    return math.hypot(a[0] - b[0], a[1] - b[1]) * UNITS


def lane_at(x, y):
    """Which lane a minimap point is on, or None for jungle, river and base."""
    best = (13, None)
    for lane, pts in LANES.items():
        for (ax, ay), (bx, by) in zip(pts, pts[1:]):
            k = max(0, min(1, ((x - ax) * (bx - ax) + (y - ay) * (by - ay)) / ((bx - ax) ** 2 + (by - ay) ** 2)))
            best = min(best, (math.hypot(x - ax - k * (bx - ax), y - ay - k * (by - ay)), lane), key=lambda b: b[0])
    return best[1]


def laning_in(m, hero):
    """The lane a hero really went to, whatever people usually play it as. None until we have seen it."""
    seen = m.lane_seen.get(hero)
    return max(seen, key=seen.get) if seen and sum(seen.values()) >= LANE_SEEN else None


def lane_of(position, side):
    safe = SAFE_LANE[side]
    return {1: safe, 5: safe, 2: "mid"}.get(position, "top" if safe == "bot" else "bot")


# ---------- who plays what ----------
def positions(m, ours=True):
    """{hero: (position, how sure 0-1)} for one team, from what strong teams pick the hero for and its lane."""
    side = m.side if ours else ("Dire" if m.side == "Radiant" else "Radiant")
    team = m.team(ours)
    if not team or not side:
        return {}

    # Our own last hits tell core from support, also when we start in the middle of a match.
    minute, farm = (m.clock() or 0) / 60, m.read.get("last_hits")
    core = None if minute < 4 or farm is None else farm > 0.4 * expected(1, min(minute, 30))

    def score(hero, p):
        counts = NUMBERS["hero_positions"].get(str(m.kb.heroes.get(hero, {}).get("id")), [0] * 5)
        s = math.log((counts[p - 1] + 1) / (sum(counts) + 5))
        seen = m.lane_seen.get(hero)
        if seen and (n := sum(seen.values())) >= LANE_SEEN:
            s += 3 * math.log(0.06 + 0.88 * seen[lane_of(p, side)] / n)
        if hero == m.me and core is not None:
            s += math.log(0.95 if core == (p <= 3) else 0.05)
        return s

    table = {h: [score(h, p) for p in range(1, 6)] for h in team}
    votes, total, best = {h: [0.0] * 5 for h in team}, 0.0, (0.0, ())
    for order in permutations(range(5), len(team)):
        w = math.exp(sum(table[h][p] for h, p in zip(team, order)))
        total, best = total + w, max(best, (w, order))
        for h, p in zip(team, order):
            votes[h][p] += w
    out = {h: (p + 1, votes[h][p] / total) for h, p in zip(team, best[1])}
    if ours and m.position_override and m.me in out:
        old, new = out[m.me][0], m.position_override
        for h, (p, sure) in out.items():
            if p == new:
                out[h] = (old, sure)  # swap, so nobody shares a position
        out[m.me] = (new, 1.0)
    return out


def win_chance(minute, kills, towers):
    """From the score alone, learned from real matches. Tells ahead from behind; too rough to show as a number."""
    a, b, c, d = NUMBERS["win_model"]["weights"]
    z = a * kills + b * towers + (c * kills + d * towers) * minute / 30
    return 1 / (1 + math.exp(-max(-30, min(30, z))))


# ---------- reading the map ----------
@dataclass
class Fight:
    place: str
    at: tuple
    ours: int
    theirs: int
    missing: int  # enemies who could still turn up
    seconds: float  # until we can be there
    by_teleport: bool
    inside: bool

    @property
    def key(self):
        return self.place


def unseen(m, hero, now, seconds):
    """Missing from the map. If we can't read the minimap at all, nobody is missing: we just don't know."""
    return now - m.seen[hero][2] > seconds if hero in m.seen else m.icons_work


def find_fight(m, now):
    """The biggest group where both teams are together right now. Lane partners facing each other don't count."""
    fresh = {h: s[:2] for h, s in m.seen.items() if now - s[2] < 3 and not m.is_dead(h)}
    ours, theirs = ([h for h in m.team(side) if h in fresh] for side in (True, False))
    best = None
    for e in theirs:
        a = [h for h in ours if dist(fresh[h], fresh[e]) < NEAR]
        b = [h for h in theirs if dist(fresh[h], fresh[e]) < NEAR]
        if (
            a
            and (len(a) + len(b) >= 5 or (len(a) + len(b) >= 3 and m.died_near(fresh[e], now)))
            and len(a) + len(b) > (best[0] if best else 0)
        ):
            best = (len(a) + len(b), a, b, fresh[e])
    if not best or m.me not in m.seen:
        return None
    _, a, b, at = best
    me, inside = m.seen[m.me][:2], m.me in a
    walk = dist(me, at) / SPEED
    seconds, by_teleport = walk, False
    if m.teleport_ready():
        towers = [TOWERS[m.side][t] for t in m.standing[m.side]]
        if towers and (tp := 5 + min(dist(t, at) for t in towers) / SPEED) < walk - 4:
            seconds, by_teleport = tp, True
    away = [h for h in m.team(False) if h not in fresh and not m.is_dead(h) and unseen(m, h, now, 3)]
    return Fight(place_name(*at), at, len(a), len(b), len(away), 0 if inside else seconds, by_teleport, inside)


def safety(m, now):
    """Where to farm and where not, only from where enemies were last seen: {place: None if fine, or the reason}."""
    enemies = [h for h in m.team(False) if not m.is_dead(h)]
    missing = [h for h in enemies if unseen(m, h, now, 8)]
    foe = "Dire" if m.side == "Radiant" else "Radiant"
    out = {}
    for place in FARM_PLACES:
        spot, seen, maybe = PLACES[place], [], []
        for h in enemies:
            if h in m.seen:
                x, y, t = m.seen[h]
                d, ago = dist((x, y), spot), now - t
                if ago < 8 and d < 2200:
                    seen.append(h)
                elif 8 <= ago < 40 and d - min(ago, 15) * SPEED * 0.6 < 1000:  # rarely straight there
                    maybe.append(h)
        theirs = place.startswith(foe) or "river" in place or (lane_side(place, m) == foe)
        names = " and ".join(m.kb.name(h) for h in (seen + maybe)[:3])
        if seen or len(maybe) >= (1 if theirs else 2):
            out[place] = names + (" there now" if seen and not maybe else " could be there")
        elif theirs and len(missing) >= 3:
            out[place] = f"their side, and {len(missing)} enemies are missing"
        else:
            out[place] = None
    return out


def lane_side(place, m):
    """A side lane belongs to the team whose safe lane it is."""
    lane = {"top lane": "top", "bottom lane": "bot"}.get(place)
    return next((s for s, safe in SAFE_LANE.items() if safe == lane), None)


# ---------- the situation ----------
@dataclass
class Situation:
    position: int | None = None
    sure: float = 0.0
    team: dict = field(default_factory=dict)
    enemies: dict = field(default_factory=dict)
    phase: str = "lane"
    minute: float = 0.0
    lane: str | None = None
    state: str = "even"
    up: int = 0  # heroes alive, ours minus theirs
    fight: Fight | None = None
    places: dict = field(default_factory=dict)
    missing: list = field(default_factory=list)
    close: tuple = (1, 0)  # our heroes and their visible heroes around us, with us
    rune: tuple | None = None  # (name, seconds)
    actions: dict = field(default_factory=dict)
    why_not: dict = field(default_factory=dict)  # closed action -> reason, for the log and corrections

    @property
    def laning(self):
        return self.phase in LANING

    @property
    def job(self):
        return (
            PLAYBOOK["start"] if self.phase == "start" else PLAYBOOK["positions"][str(self.position or 1)][self.phase]
        )


def assess(m, now):
    """Everything the harness knows about this moment."""
    s, clock = Situation(), m.clock(now)
    s.minute = max(0.0, (clock or 0) / 60)
    s.team, s.enemies = positions(m), positions(m, False)
    s.position, s.sure = s.team.get(m.me, (None, 0.0))
    # Where the player went beats what the hero is usually played as. Until they are in a lane we say we don't know it,
    # because a wrong guess here makes every other rule argue against the player.
    s.lane = laning_in(m, m.me)
    if not s.lane and s.position and (m.position_override or s.minute >= 1.5):
        s.lane = lane_of(s.position, m.side)
    own_tower = s.lane is None or f"{s.lane} T1" in m.standing[m.side]
    s.phase = (
        "start"
        if clock is not None and clock < CREEPS_MEET
        else "lane"
        if s.minute < EARLIEST["any tier 1 tower"] or (s.minute < 10 and own_tower)
        else "early"
        if s.minute < EARLIEST["roshan"]
        else "mid"
        if s.minute < 32
        else "late"
    )
    ours, theirs = (int(x) for x in m.numbers().split()[:3:2])
    s.up = ours - theirs
    kills = m.score_lead()
    foe = "Dire" if m.side == "Radiant" else "Radiant"
    towers = len(m.standing[m.side]) - len(m.standing[foe]) if m.towers_known else 0
    chance = win_chance(s.minute, kills, towers)
    s.state = "ahead" if chance > 0.68 else "behind" if chance < 0.32 else "even"
    s.fight = find_fight(m, now)
    s.places = safety(m, now)
    s.missing = [
        (h, int(now - m.seen[h][2]) if h in m.seen else None)
        for h in m.team(False)
        if not m.is_dead(h) and unseen(m, h, now, 12)
    ]
    if m.me in m.seen:
        here = m.seen[m.me][:2]
        fresh = {h for h, (x, y, t) in m.seen.items() if now - t < 3 and not m.is_dead(h) and dist((x, y), here) < NEAR}
        s.close = (max(1, sum(h in fresh for h in m.team())), sum(h in fresh for h in m.team(False)))
    runes = [(n, t) for n, t in m.kb.upcoming(m.clock(now) or 0, 45) if "rune" in n or "shrine" in n]
    s.rune = next(((n, t) for n, t in runes if relevant(n, s)), None)
    sensible(m, s)
    return s


def relevant(name, s):
    """Is this timer this position's business now?"""
    p, lane = s.position or 1, s.laning
    if "water" in name:
        return p == 2
    if "power" in name:
        return p == 2 or (p == 4 and lane) or not lane
    if "bounty" in name:
        return p in (2, 4, 5) or not lane
    if "wisdom" in name:
        return p in (3, 4, 5)
    if "Tormentor" in name:
        return not lane
    return True


def reachable(m):
    """Is any enemy in sight, close enough to fight, and not at home in their base?"""
    if m.me not in m.seen:
        return False
    here, now = m.seen[m.me], max(t for *_, t in m.seen.values())
    home = PLACES["Dire base" if m.side == "Radiant" else "Radiant base"]
    spots = [m.seen[h] for h in m.team(False) if h in m.seen and not m.is_dead(h) and now - m.seen[h][2] < 8]
    return any(dist(x, here) < 5000 and dist(x, home) > 2200 for x in spots)


def sensible(m, s):
    """Fill `actions` with the moves that make sense for this position right now. Each has its own conditions."""
    p, lane, health = s.position or 1, s.phase == "lane", m.health_now()
    core, with_us, against = p <= 3, *s.close
    weak = health is not None and health < 0.4
    strong = health is None or health > 0.6
    fight, gone = s.fight, len(s.missing)

    def move(name, meaning, ok, reason="not now"):
        if ok:
            s.actions[name] = meaning
        else:
            s.why_not[name] = reason

    move("keep", "nothing new is worth saying: the player goes on with the current job", True)
    if s.phase == "start":
        opening(m, s, move, strong)
        return
    own = LANE_WORD.get(s.lane, "your")
    move(
        "farm_lane",
        f"last hits and wave control{f' in the {own} lane' if lane else ', push a wave that is safe'}",
        core,
    )
    move(
        "farm_jungle",
        "camps on our side, between waves",
        core and (not lane or (p == 1 and s.minute >= 5)),
        "too early",
    )
    move("trade", "trade hits in your own lane", lane and strong and against > 0, "nobody to trade with, or low health")
    move(
        "lane_kill",
        "kill an enemy who is in your own lane right now",
        lane and strong and 0 < against and (against < with_us or (against == with_us and p in (2, 3, 4))) and gone < 3,
        "no safe kill in the lane",
    )
    move(
        "play_safe",
        "give ground: stay back until it is clear where they are",
        weak or against > with_us or gone >= (3 if lane else 4) or (s.up < 0 and not lane),
        "nothing dangerous is happening",
    )
    move("heal", "leave and recover first", weak, "health is fine")
    cost, gold = (m.plan or {}).get("item_cost"), m.read.get("gold")
    move("buy", "buy the planned item now", bool(cost and gold is not None and gold >= cost), "not enough gold")
    move("rune", f"get ready for the {s.rune[0] if s.rune else 'rune'}", bool(s.rune), "no rune soon for this position")
    move(
        "ward",
        "place vision, naming the place",
        not core and (m.has("ward_observer", "ward_dispenser") is not False),
        "no wards",
    )
    move(
        "stack_pull",
        "stack or pull a camp",
        (not core and s.minute >= 1) or (p == 3 and lane and s.minute >= 3),
        "not your job now",
    )
    move(
        "rotate",
        "go and help another lane with a clear target, then come back",
        not weak
        and ((p == 2 and s.minute >= 5.5) or (p == 4 and s.minute >= 3.5) or (p == 5 and s.minute >= 5))
        and s.phase in ("lane", "early"),
        "leaving the lane now costs more than it brings",
    )
    if fight and not fight.inside:
        even = fight.ours + 1 >= fight.theirs + (1 if fight.missing >= 3 and not lane else 0)
        reach = 7 if lane and p in (1, 3) else 14 if lane else 10 if p == 1 and s.phase == "early" else 16
        move(
            "join_fight",
            f"go to the fight near {fight.place}",
            strong and even and fight.seconds <= reach,
            "too far away or bad odds",
        )
        move("skip_fight", "don't go to that fight, use the time for something better, and say what", True)
    if fight and fight.inside:
        good = strong and fight.ours >= fight.theirs
        move("join_fight", "stay in this fight with your team and win it", good, "bad odds")
        move("leave_fight", "get out of this fight now", not good or fight.missing >= 3, "the odds are fine")
    move(
        "start_fight",
        "start a fight together with named teammates who are close",
        not lane
        and strong
        and reachable(m)
        and with_us >= max(2, against)
        and s.up >= 0
        and (p in (2, 3, 4) or s.phase in ("mid", "late"))
        and s.state != "behind",
        "no good odds for starting a fight",
    )
    free = s.up >= 1 or (3 <= len([h for h in m.team(False) if h in m.seen]) and gone == 0 and against == 0)
    move(
        "take_tower",
        "take a tower now, naming it",
        (lane and core and s.minute >= EARLIEST["any tier 1 tower"] and against == 0 and free)
        or (not lane and (s.up >= 1 or (free and s.state != "behind"))),
        "no numbers advantage, so nobody should be sieging",
    )
    rosh_hero = any("rosh" in m.kb.notes.get(h, {}).get("tags", []) for h in m.team())
    move(
        "roshan",
        "take Roshan",
        (s.minute >= EARLIEST["roshan"] and (s.up >= 1 or s.state == "ahead"))
        or (s.minute >= 14 and rosh_hero and s.up >= 2),
        f"real teams almost never take Roshan before {EARLIEST['roshan']:.0f} minutes or without an advantage",
    )
    move(
        "high_ground",
        "siege their base",
        s.minute >= EARLIEST["high ground"] and s.up >= 2,
        "not without two more heroes alive",
    )
    move(
        "smoke",
        "use smoke with named teammates to find a kill",
        not lane and strong and s.up >= 0 and (p != 1 or s.phase != "early"),
        "not during laning or outnumbered",
    )
    if weak and (gone >= 2 or against):  # one hit from dying: nothing else is worth discussing
        for name in ("keep", "farm_lane", "farm_jungle", "stack_pull", "ward", "rune", "rotate"):
            if s.actions.pop(name, None):
                s.why_not[name] = "health is too low with enemies close or missing"
    if s.up >= 2 and {"take_tower", "roshan", "high_ground"} & set(s.actions) and not lane:
        for name in ("keep",) if p == 1 else ("keep", "farm_lane", "farm_jungle", "stack_pull"):
            s.actions.pop(name, None)  # an advantage lasts half a minute, so there is always something to say
            s.why_not[name] = "we are two or more heroes up: say what to do with it"
    if gone >= 4 and not lane and s.actions.pop("farm_lane", None):
        s.why_not["farm_lane"] = "four or more enemies are missing, so no lane is safe to push"
    threat = m.tower_threat()
    move(
        "defend",
        f"defend our {threat}" if threat else "defend a tower",
        bool(threat) and (not lane or (s.lane or "") in threat),
        "no tower of yours is under attack",
    )


def opening(m, s, move, strong):
    """Before the creeps: fight at level 1 with those who are there, or walk to the lane. Nothing else exists yet."""
    fight, (with_us, against) = s.fight, s.close
    inside = bool(fight and fight.inside)
    good = strong and with_us >= max(2, against)
    move(
        "go_lane",
        "walk to the player's own lane in time for the first creeps",
        not (inside and good),
        "the team is fighting right here",
    )
    move(
        "start_fight",
        f"fight at level 1 with the teammates who are here: {with_us} of us, {against} of them in sight",
        good and (against > 0 or with_us >= 3),
        "not enough teammates here for a fight",
    )
    if fight:
        even = strong and fight.ours + (0 if inside else 1) >= fight.theirs
        move(
            "join_fight", f"fight near {fight.place} with the team", even and fight.seconds <= 10, "bad odds or too far"
        )
        move("leave_fight" if inside else "skip_fight", "don't take this fight", not even, "the odds are fine")
    move("play_safe", "step back to the teammates", not strong or against > with_us, "nothing dangerous is happening")
    move(
        "ward",
        "place vision, naming the place",
        s.position in (4, 5) and m.has("ward_observer", "ward_dispenser") is not False,
    )
    for name in ("farm_lane", "farm_jungle", "take_tower", "roshan", "high_ground", "smoke", "rotate", "heal", "buy"):
        s.why_not[name] = "the first creeps are not here yet"


# ---------- in words, for the model ----------
def describe(m, s):
    """Lines for the facts."""
    kb, out = m.kb, []
    sure = "" if s.sure > 0.6 else ", not certain"
    if s.position:
        lane = f", {LANE_WORD[s.lane]} lane" if s.laning and s.lane else ""
        if s.laning and not s.lane:
            sure = ". This is a guess from the hero, and the player's lane is not known yet"
        out.append(f"YOUR POSITION {s.position}, {NAMES[s.position]}{lane}{sure}")
        mates = [f"{kb.name(h)} {NAMES[p]}" for h, (p, _) in sorted(s.team.items(), key=lambda x: x[1][0]) if h != m.me]
        out.append("TEAM ROLES " + ", ".join(mates))
    out.append("STAGE " + PLAYBOOK["phases"][s.phase])
    have = m.read.get("last_hits")
    if s.position and s.position <= 3 and have is not None and 2 <= s.minute <= 30:
        out.append(
            f"LAST HITS {have}. Professionals in this position have about {expected(s.position, s.minute)} by now"
        )
    out.append(f"GAME STATE {s.state}")
    if s.phase == "start":
        out.append(f"AROUND YOU {s.close[0]} of our heroes including you, {s.close[1]} of theirs in sight")
    if s.fight:
        f = s.fight
        more = f", {f.missing} more enemies not visible" if f.missing else ""
        how = (
            "you are in it"
            if f.inside
            else f"you can be there in {f.seconds:.0f} s {'by teleport' if f.by_teleport else 'on foot'}"
        )
        out.append(f"FIGHT NOW near {f.place}: {f.ours} of ours against {f.theirs} of theirs{more}; {how}")
    if s.missing:
        out.append(
            "ENEMIES MISSING " + ", ".join(f"{kb.name(h)}{f' {t} s' if t is not None else ''}" for h, t in s.missing)
        )
    if not s.laning and m.icons_work:  # without a readable minimap nothing can be called safe
        good = [p for p, why in s.places.items() if not why]
        bad = [f"{p} ({why})" for p, why in s.places.items() if why]
        out += [f"SAFE PLACES TO FARM {', '.join(good)}"] if good else []
        out += [f"PLACES TO AVOID {'; '.join(bad)}"] if bad else []
    return out


def expected(position, minute):
    table = NUMBERS["last_hits"][str(position)]
    xs = sorted(map(int, table))
    lo, hi = max([x for x in xs if x <= minute], default=xs[0]), min([x for x in xs if x >= minute], default=xs[-1])
    a, b = table[str(lo)][1], table[str(hi)][1]
    return round(a if lo == hi else a + (b - a) * (minute - lo) / (hi - lo))


def card(s):
    """This position in this stage, for the system prompt."""
    j, known = s.job, s.position and not (s.laning and not s.lane)
    return "\n".join(
        [
            f"THE PLAYER IS POSITION {s.position}, THE {NAMES[s.position].upper()}"
            if known
            else "THE PLAYER'S LANE IS NOT KNOWN YET. Say 'your lane', never top, mid or bottom lane.",
            PLAYBOOK["phases"][s.phase],
            f"The job now: {j['job']}",
            f"Good advice now: {j['good']}",
            f"Wrong advice now: {j['never']}",
            PLAYBOOK["states"][s.state] if not s.laning else "",
            *PLAYBOOK["map_rules"][: 2 if s.laning else 4],
        ]
    )


def focus(s):
    """What a plan may aim for. The same idea as `sensible`, but for minutes instead of seconds."""
    p, early = s.position or 1, s.phase == "early"
    if s.phase == "start":
        lane = "walk to your lane with your lane partner"
        return (
            [lane, "stay with the group and fight at level 1"]
            if s.close[0] < 3
            else [
                "fight at level 1 with the group, then go to your lane",
                lane,
            ]
        )
    if s.laning and not s.lane:
        return ["get to your lane and win the first waves", "stay alive and get the first levels"]
    if s.laning:
        own = {
            1: ["farm the lane safely", "survive a hard lane and farm what is left", "win the lane with good trades"],
            2: ["win last hits and runes in mid", "survive a hard mid lane", "use a rune to help a side lane"],
            3: [
                "pressure their carry",
                "survive a hard lane and get levels",
                "win the lane with a kill when they are weak",
            ],
            4: ["help the offlaner win the lane", "help mid around the runes", "keep vision and stack camps"],
            5: [
                "protect the carry's farm",
                "keep vision and pull or stack",
                "help another lane with a teleport, then return",
            ],
        }
        return own[p]
    strong = s.up >= 2 or (s.state == "ahead" and s.up >= 0)  # time to use it, whatever the position
    out = []
    if not strong:
        out += ["avoid fights and play near our side", "fight together only when they come to us"]
        out += ["defend and wait for our strong moment"] if s.state == "behind" or s.up < 0 else []
    if p == 1 or (p <= 3 and not strong):
        out += ["farm the safe side", "push the far lane, then take the jungle", "finish the next big item"]
    if p > 3:
        out += ["vision for the next area we want", "stay near a core and protect him"]
        out += [] if strong else ["stack camps and watch the farming core"]
    if s.state != "behind" or s.up > 0:
        if p != 1 or not early:
            out += ["smoke and catch someone alone", "start fights with the team"]
        out.append("take an open tower together")
        if strong:
            out += ["take over their jungle", "push all lanes before the next fight"]
        if s.minute >= EARLIEST["roshan"] - 1:
            out.append("set up Roshan with vision")
    if s.minute >= EARLIEST["high ground"] and (s.state == "ahead" or s.up >= 2):
        out.append("siege their base together")
    if s.phase in ("mid", "late") and not strong:
        out.append("trade sides of the map instead of fighting")
    return out


# ---------- the check ----------
FIGHTING = ("lane_kill", "join_fight", "start_fight", "smoke", "rotate")
NEGATED = re.compile(
    r"\b(?:don't|do not|never|no|not|avoid|without|instead of|leave|skip|ignore|away from|stay out)\b",
    re.I,
)
SIEGE = re.compile(  # "last hit creeps near T1" is farming, "hit T1" is not
    r"\b(?:take|push|hit|siege|kill|destroy|break|get|attack|down|pressure|force)\w*\b"
    r"(?:(?!\b(?:near|to|at|by|under|behind|creeps?|waves?)\b)[^.;,]){0,28}\b(?:towers?|T[1-4]|barracks|rax)\b"
    r"|\btowers? (?:is|are) (?:free|open)",
    re.I,
)
KILL = re.compile(
    r"\b(?:kill|gank|dive|jump|catch|attack|engage|initiate|collapse|burst|focus|go on|hunt)\b"
    r"(?! (?:the |every |all |each |more |your )*(?:\w+ )?(?:creeps?|waves?|camps?|neutrals?|couriers?|wards?|jungle))",
    re.I,
)
BASE = r"high ground|(?:their|enemy) base|\b(?:dive|siege|attack|push|hit|enter) (?:into )?the base|barracks|\bthrone\b"
HIDING = re.compile(
    r"\b(?:under|behind) (?:(?:your|our|the|my) )?(?:own )?(?:\w+ )?(?:tower|T[1-4])\b"
    r"|\b(?:stay|sit|hide|stand|remain|wait|hold|go|run|move|back|retreat|return|walk)\b[^.;,]{0,20}"
    r"\b(?:near|at|by|to|next to) (?:your|our|the|my) (?:own )?(?:\w+ )?(?:tower|T[1-4])\b",
    re.I,
)
# Nobody is safe because enemies can't be seen. Small models get this backwards.
BACKWARDS = re.compile(
    r"\b(?:missing|not visible|unseen|disappeared)\b[^.;]{0,40}\b(?:free|safe|open|empty)\b"
    r"|\b(?:free|safe|open|empty)\b[^.;]{0,30}\b(?:missing|not visible|unseen)\b",
    re.I,
)
GO_HOME = re.compile(
    r"\b(?:back|return|go|retreat|run|walk|teleport|tp)\b[^.;,]{0,12}\b(?:to|into) "
    r"(?:(?:the|our|your) )?(?:base|fountain)\b",
    re.I,
)
FINE = re.compile(r"\b(?:not|never|isn't|until|unless|un|stay|play|be|keep|no)\b", re.I)
OTHER_LANE = {
    "top": re.compile(r"\btop\b", re.I),
    "mid": re.compile(r"\bmid\b(?![- ]?game)", re.I),
    "bot": re.compile(r"\bbot(?:tom)?\b", re.I),
}


def orders(text):
    """Only the parts that tell the player to do something. "Don't take the tower yet" is fine advice."""
    parts = re.split(r"[.;,:]|\b(?:and|then|but)\b", text)
    parts = [
        re.split(r"\b(?:until|before)\b", p, flags=re.I)[0] for p in parts
    ]  # "farm mid until 6" is an order to farm
    return ". ".join(p.strip() for p in parts if p.strip() and not NEGATED.search(p))


def backwards(text):
    wrong = BACKWARDS.search(text) and not FINE.search(text)
    return ["missing enemies make a place dangerous, not free"] if wrong else []


def chased_away(s, text):
    """Is a laning player told to stay away from their own lane? `Don't leave top` is fine, `avoid top` is not."""
    if s.phase != "lane" or not s.lane:
        return []
    text = re.sub(r"\b(?:don't|do not|never|not) (?:leave|abandon|give up)\b", "", text, flags=re.I)
    word = LANE_WORD[s.lane]
    away = r"\b(?:don't|do not|never|not|avoid|leave|skip|away from|out of)\b(?:(?!\b(?:past|beyond)\b)[^.;,]){0,25}"
    if re.search(away + rf"\b{word}\b" + r"(?! (?:river|jungle|rune|side|T\d|tower))", text, re.I):
        return [f"{word} is the player's own lane: help them there instead of sending them away"]
    return []


def check(m, s, text, action=None, plan=False):
    """Why this text must not be shown now. Empty means it is fine. The reasons go back to the model for a second try.
    A plan looks minutes ahead, so there the clock decides and not who is alive this second."""
    bad, lane, says = [], s.phase == "lane", orders(text)
    can = set(s.actions)
    if plan:
        can |= {"start_fight", "join_fight"} if not lane else set()
        can |= {"smoke", "take_tower"} if not s.laning else set()
        can |= {"roshan"} if s.minute >= EARLIEST["roshan"] - 1 else set()
        can |= {"high_ground"} if s.minute >= EARLIEST["high ground"] else set()
        can |= {"lane_kill"} if lane and s.position in (2, 3, 4) else set()
    if action and action not in can:
        bad.append(f"'{action}' is not possible now: {s.why_not.get(action, 'unknown move')}")
    if "<" in text or ">" in text:
        bad.append("write real names and places instead of <>")
    bad += backwards(text)
    if re.search(r"\brosh", says, re.I) and "roshan" not in can:
        bad.append(f"don't mention Roshan: {s.why_not['roshan']}")
    if SIEGE.search(says) and not {"take_tower", "high_ground", "defend"} & can:
        bad.append("don't talk about taking towers: " + s.why_not["take_tower"])
    if (
        re.search(
            BASE,
            says,
            re.I,
        )
        and "high_ground" not in can
    ):
        bad.append("their base is out of reach now")
    if KILL.search(says) and not ({action} if action else can) & set(FIGHTING):
        bad.append(
            "don't send the player into a kill: "
            + s.why_not.get("lane_kill" if lane else "start_fight", "this is not a fighting move")
        )
    if s.laning and "heal" not in s.actions and GO_HOME.search(says) and not {action} & {"buy", "defend"}:
        bad.append("don't send the player to the base: nothing is wrong with them")
    if action not in ("play_safe", "heal", "leave_fight", "skip_fight"):
        bad += chased_away(s, text)
    if s.laning and not s.lane:
        if re.search(r"\b(?:farm|last hits?|win|hold|return)\b[^.;,]{0,20}\b(?:top|mid|bot(?:tom)?)\b", says, re.I):
            bad.append("we don't know yet which lane is the player's: say 'your lane'")
    if (
        s.phase != "start"
        and HIDING.search(says)
        and not ({action} if action else can)
        & {
            "play_safe",
            "heal",
            "defend",
            "take_tower",
            "high_ground",
        }
    ):
        bad.append("don't send the player to a tower: nothing dangerous is happening")
    if re.search(r"\bsmoke\b", says, re.I) and "smoke" not in can:
        bad.append("smoke makes no sense now")
    if (
        lane
        and s.lane
        and s.position != 2
        and "rotate" not in ({action} if action else can)
        and action not in ("join_fight", "skip_fight", "rune")
    ):
        away = [LANE_WORD[k] for k, r in OTHER_LANE.items() if k != s.lane and r.search(says)]
        if away:
            bad.append(f"stay with the player's own lane ({LANE_WORD[s.lane]}), don't mention {' or '.join(away)}")
        partner = {1: 5, 5: 1, 3: 4, 4: 3}.get(s.position)
        far = [h for h, (p, _) in s.team.items() if h != m.me and p != partner and named(m, h, says)]
        if far:
            bad.append(f"{', '.join(m.kb.name(h) for h in far)} is in another lane and can't help now")
    if action not in ("lane_kill", "join_fight", "start_fight"):
        spells = [a for a in m.kb.ability_names(m.me) if re.search(rf"\b{re.escape(a)}\b", says)] if m.me else []
        if spells:
            bad.append(f"don't explain spells ({spells[0]}): the player knows the hero")
    if action in ("lane_kill", "start_fight", "trade"):
        gone = [h for h in m.team(False) if named(m, h, says) and (m.is_dead(h) or h in dict(s.missing))]
        if gone:
            bad.append(f"{', '.join(map(m.kb.name, gone))} is dead or not visible, so can't be attacked")
    return bad


def named(m, hero, text):
    return bool(re.search(rf"\b{re.escape(m.kb.name(hero))}\b", text))


# ---------- when to speak ----------
def news(b, s, m):
    """What changed since situation `b` that is worth a fresh call: [(kind, text)]. Otherwise we stay quiet."""
    if b is None:
        return []
    out, f = [], s.fight
    if s.phase == "start" and "start_fight" in s.actions and "start_fight" not in b.actions:
        out.append(("opening", f"{s.close[0]} of us are together before the creeps, {s.close[1]} of them in sight"))
    if f and not f.inside and not b.fight:
        out.append(("fight", f"a fight started near {f.place}, {f.ours} of ours against {f.theirs} of theirs"))
    if s.rune and s.position != 1 and (not b.rune or b.rune[0] != s.rune[0]):
        out.append(("rune", f"{s.rune[0]} in {s.rune[1]} s"))
    if len(s.missing) >= 3 > len(b.missing) and s.minute > 4:
        out.append(("missing", f"{len(s.missing)} enemies are missing from the map"))
    if (
        s.position == 3
        and s.phase == "lane"
        and "lane_kill" in s.actions
        and s.close[0] > s.close[1]
        and b.close[0] <= b.close[1]
    ):
        out.append(("kill", f"you have {s.close[0]} against {s.close[1]} in your lane"))
    if "buy" in s.actions and "buy" not in b.actions:
        out.append(("buy", "you can afford the planned item"))
    if "defend" in s.actions and "defend" not in b.actions:
        out.append(("defend", f"they are at our {m.tower_threat()}"))
    return out
