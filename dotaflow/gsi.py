"""Dota's own data feed, Game State Integration (GSI). Dota sends it to us; we never reach into Dota.

Exact for the player's own hero. `Match.set_feed` merges it with what the screen shows.
"""

import hmac
import json
import threading
import time
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .eyes import TOWERS
from .trace import error, step

HOST = "127.0.0.1"  # this PC only
BLOCKS = ("provider", "map", "player", "hero", "abilities", "items", "buildings", "minimap")
SILENT = 12.0  # seconds without data before the screen takes over; Dota sends at least every 5
MAX_BODY = 2_000_000
HERO = "npc_dota_hero_"
TEAMS = {2: "Radiant", 3: "Dire"}
HERO_ICONS = ("minimap_herocircle", "minimap_herocircle_self", "minimap_heroinvis", "minimap_enemyicon")

CONFIG = """"Dota Flow"
{{
    "uri"        "http://{host}:{port}/"
    "timeout"    "5.0"
    "buffer"     "0.1"
    "throttle"   "0.2"
    "heartbeat"  "5.0"
    "data"
    {{
{blocks}
    }}
    "auth"
    {{
        "token"  "{token}"
    }}
}}
"""


def config_text(port, token):
    blocks = "\n".join(f'        "{b}"  "1"' for b in BLOCKS)
    return CONFIG.format(host=HOST, port=port, token=token, blocks=blocks)


def to_map(x, y):
    """Dota's world position -> our minimap picture. Fitted on all 18 towers, within 1.3 pixels."""
    return 138.99 + x * 0.015642, 138.37 - y * 0.01564


@dataclass
class Player:
    hero: str
    side: str
    selected: bool = False
    alive: bool = True
    respawn: int = 0
    numbers: dict = field(default_factory=dict)  # the same keys the model reads from the screen
    items: list = field(default_factory=list)  # (item, cooldown), main slots and neutral item
    stored: list = field(default_factory=list)  # backpack and stash
    spells: list = field(default_factory=list)  # (ability, level, cooldown, castable, passive)
    tp_cooldown: int = 0
    buyback: tuple | None = None  # (cost, cooldown)
    place: tuple | None = None


@dataclass
class Snapshot:
    at: float
    match: str = ""
    state: str = "none"  # none | live | over
    paused: bool = False
    clock: int | None = None
    score: dict = field(default_factory=dict)
    spectating: bool = False
    players: dict = field(default_factory=dict)  # only ourselves in a match, all ten when spectating
    roster: dict = field(default_factory=lambda: {"Radiant": [], "Dire": []})
    places: dict = field(default_factory=dict)  # hero -> every icon with that name on the minimap
    has_map: bool = False
    towers: dict = field(default_factory=dict)  # side -> towers standing, for the sides Dota tells us about
    raw: dict = field(default_factory=dict)


def _int(d, key):
    v = d.get(key)
    return int(v) if isinstance(v, (int, float)) and not isinstance(v, bool) else None


def _hero(name):
    return name[len(HERO) :] if isinstance(name, str) and name.startswith(HERO) and len(name) > len(HERO) else None


def _player(side, info, hero, items, abilities):
    name = _hero(hero.get("name"))
    if not name:
        return None  # not picked yet
    p = Player(name, side, bool(hero.get("selected_unit")), hero.get("alive") is not False)
    p.respawn = _int(hero, "respawn_seconds") or 0
    for k in ("gold", "kills", "deaths", "assists", "last_hits", "denies"):
        p.numbers[k] = _int(info, k)
    for k, theirs in (("level", "level"), ("hp", "health"), ("hp_max", "max_health")):
        p.numbers[k] = _int(hero, theirs)
    p.numbers |= {"mana": _int(hero, "mana"), "mana_max": _int(hero, "max_mana")}
    if items:
        tp = items.get("teleport0") or {}
        p.numbers["tp"] = (_int(tp, "charges") or 1) if tp.get("name") == "item_tpscroll" else 0
        p.tp_cooldown = _int(tp, "cooldown") or 0
    for slot, item in items.items():
        key = item.get("name", "") if isinstance(item, dict) else ""
        if not key.startswith("item_") or slot.startswith(("teleport", "preserved")):
            continue
        main = slot in ("slot0", "slot1", "slot2", "slot3", "slot4", "slot5") or slot.startswith("neutral")
        (p.items if main else p.stored).append((key[5:], _int(item, "cooldown") or 0))
    for a in abilities.values():
        if isinstance(a, dict) and a.get("name"):
            cooldown = _int(a, "cooldown") or 0
            p.spells.append(
                (a["name"], _int(a, "level") or 0, cooldown, bool(a.get("can_cast")), bool(a.get("passive")))
            )
    if _int(hero, "buyback_cost") is not None:
        p.buyback = (_int(hero, "buyback_cost"), _int(hero, "buyback_cooldown") or 0)
    x, y = _int(hero, "xpos"), _int(hero, "ypos")
    if x is not None and y is not None and (x or y):
        p.place = to_map(x, y)
    return p


def parse(d, at=None):
    """Dota's JSON -> a Snapshot. Anything missing stays empty, so the screen fills it in."""
    s = Snapshot(time.monotonic() if at is None else at, raw=d)
    game = d.get("map") or {}
    state = str(game.get("game_state", ""))
    s.match = str(game.get("matchid") or "")
    if state.endswith("POST_GAME"):
        s.state = "over"
    elif state.endswith(("GAME_IN_PROGRESS", "PRE_GAME")):
        s.state = "live"
    if s.state == "none":
        return s  # menus, and the draft: its minimap lists heroes nobody picked
    s.paused, s.clock = bool(game.get("paused")), _int(game, "clock_time")
    s.score = {"score_radiant": _int(game, "radiant_score"), "score_dire": _int(game, "dire_score")}

    info, hero, items, abilities = (d.get(k) or {} for k in ("player", "hero", "items", "abilities"))
    # In a match Dota describes us directly; when spectating it sends {"team2": {"player0": ...}, "team3": ...}.
    s.spectating = any(t in block for t in ("team2", "team3") for block in (info, hero))
    if s.spectating:
        for number, side in TEAMS.items():
            team = f"team{number}"
            for who, h in (hero.get(team) or {}).items():
                blocks = [(b.get(team) or {}).get(who) or {} for b in (info, items, abilities)]
                if p := _player(side, blocks[0], h or {}, *blocks[1:]):
                    s.players[p.hero] = p
                    s.roster[side].append(p.hero)
    else:
        side = str(info.get("team_name", "")).title()
        if side in s.roster and (p := _player(side, info, hero, items, abilities)):
            s.players[p.hero] = p
            s.roster[side].append(p.hero)

    for e in (d.get("minimap") or {}).values():
        name, side = _hero(e.get("unitname")), TEAMS.get(e.get("team"))
        if name and side and e.get("image") in HERO_ICONS and "xpos" in e and "ypos" in e:
            s.has_map = True
            if name not in s.roster["Radiant"] + s.roster["Dire"]:
                s.roster[side].append(name)
            s.places.setdefault(name, []).append(to_map(e["xpos"], e["ypos"]))
    for p in s.players.values():
        if p.place and p.alive:
            s.places[p.hero] = [p.place]  # exact, where the minimap may also show our illusions

    for side, word in (("Radiant", "good"), ("Dire", "bad")):
        b = (d.get("buildings") or {}).get(side.lower()) or {}
        if f"dota_{word}guys_fort" in b:  # the whole list arrived
            s.towers[side] = {
                t
                for t in TOWERS[side]
                if (_int(b.get(f"dota_{word}guys_tower{t[-1]}_{t[:3]}") or {}, "health") or 0) > 0
            }
    return s


def redacted(raw):
    """The payload without anything that identifies a person, for the debug folder."""
    personal = ("name", "id", "kill_list")

    def clean(player):
        return {k: v for k, v in player.items() if not any(p in k for p in personal) or k == "team_name"}

    out = {k: raw[k] for k in ("map", "hero", "abilities", "items", "buildings", "minimap") if k in raw}
    out["map"] = {k: v for k, v in (out.get("map") or {}).items() if k != "matchid"}
    info = raw.get("player") or {}
    teams = {t: {who: clean(p) for who, p in info[t].items()} for t in ("team2", "team3") if t in info}
    return out | {"player": teams or clean(info)}


class Feed:
    """Listens for Dota on this PC and keeps the newest snapshot."""

    def __init__(self, port, token):
        self.port, self.token = port, token
        self.newest, self.count, self.size, self.server = None, 0, 0, None

    def latest(self):
        s = self.newest
        return s if s and time.monotonic() - s.at < SILENT else None

    def receive(self, body):
        d = json.loads(body)
        sent = (d.get("auth") or {}).get("token", "") if isinstance(d, dict) else ""
        if not hmac.compare_digest(str(sent).encode(), self.token.encode()):
            return False  # not from our own settings file
        self.newest = parse(d)
        self.count, self.size = self.count + 1, len(body)
        return True

    def start(self):
        feed = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"  # Dota keeps one connection open
            timeout = 60

            def do_POST(self):
                code = 400
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    if 0 < length <= MAX_BODY:
                        code = 200 if feed.receive(self.rfile.read(length)) else 403
                    else:
                        self.close_connection = True
                except OSError:  # Dota closed the connection
                    self.close_connection = True
                    return
                except ValueError:
                    self.close_connection = True
                except Exception:  # a format we don't know: the screen still works
                    error("could not read Dota's data; using the screen", every=60)
                self.send_response(code)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def log_message(self, *_):
                pass

        try:
            self.server = ThreadingHTTPServer((HOST, self.port), Handler)
        except OSError as e:
            step("GSI", f"can't listen on port {self.port} ({e}). Using the screen only")
            return False
        self.server.daemon_threads = True
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True, name="gsi").start()
        return True

    def close(self):
        if self.server:
            self.server.shutdown()
            self.server.server_close()
