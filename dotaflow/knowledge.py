"""Dota knowledge: heroes, items, strategy notes and timers. Reads files only, never the network."""

import json
import re
from functools import cached_property

from .config import ASSETS, DATA

TAGS = {
    "init": "initiation",
    "stun": "reliable disables",
    "save": "saves",
    "push": "tower damage",
    "tf": "big teamfight ults",
    "pick": "pickoffs",
    "split": "split push",
    "late": "late-game scaling",
    "early": "early-game strength",
    "rosh": "fast Roshan",
    "heal": "healing",
    "illu": "illusions",
    "global": "global reach",
    "burst": "burst damage",
    "tank": "durable frontline",
    "wave": "wave clear",
    "inv": "invisibility",
}


def _json(name):
    path = ASSETS / f"{name}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


class Knowledge:
    def __init__(self):
        self.heroes = {h["name"][14:]: h for h in _json("heroes").values()}
        self.items = {
            k: i
            for k, i in _json("items").items()
            if i.get("dname") and (i.get("cost") or i.get("tier")) and not re.search("recipe|roshan|enhancement", k)
        }
        self.notes = {}
        for line in (DATA / "heroes.txt").read_text(encoding="utf-8").splitlines():
            if line and line[0] != "#":
                hero, phase, tags, wins, beat = line.split("|")
                self.notes[hero] = {"phase": phase, "tags": tags.split(), "wins": wins, "beat": beat}
        self.timers = json.loads((DATA / "timers.json").read_text(encoding="utf-8"))

    def name(self, hero):
        return self.heroes[hero]["localized_name"] if hero in self.heroes else hero.replace("_", " ").title()

    def item_name(self, item):
        return self.items[item]["dname"] if item in self.items else item.replace("_", " ").title()

    @cached_property
    def hero_by_name(self):
        return {self.name(h): h for h in self.heroes}

    def foreign_heroes(self, text, present):
        """Heroes mentioned in `text` that are not in this match: a sure sign of a made-up claim."""
        allowed = {self.name(h) for h in present if h}
        joined = " ".join(allowed)
        # "Doom" is also a spell and "Io", "Bex" are short; whole words and exact case keep this reliable.
        return [n for n in self.hero_by_name if n not in allowed and n not in joined and re.search(rf"\b{n}\b", text)]

    # ---------- text for prompts ----------
    def abilities(self, hero, limit=110):
        data, owned = _ABILITIES.get("a"), _ABILITIES.get("h")
        if data is None:
            data, owned = (
                _ABILITIES.setdefault("a", _json("abilities")),
                _ABILITIES.setdefault("h", _json("hero_abilities")),
            )
        out = []
        for key in owned.get(f"npc_dota_hero_{hero}", {}).get("abilities", []):
            a = data.get(key, {})
            if a.get("dname") and a.get("desc"):
                desc = re.sub(r"<[^>]+>|\s+", " ", a["desc"]).strip()
                out.append(f"{a['dname']}: {desc[:limit]}")
        return out

    def spell_name(self, key, hero):
        """The printed name of one of this hero's abilities, or None for event toys and hidden slots."""
        self.abilities(hero)  # loads the files once
        a = _ABILITIES["a"].get(key, {})
        return a.get("dname") if key in _ABILITIES["h"].get(f"npc_dota_hero_{hero}", {}).get("abilities", []) else None

    def ability_names(self, hero):
        return [a.split(":")[0] for a in self.abilities(hero)][:6]

    def profile(self, team):
        """What a line-up is good at: {'tower damage': ['Luna', ...]}"""
        out = {}
        for h in team:
            for t in self.notes.get(h, {}).get("tags", []):
                out.setdefault(TAGS[t], []).append(self.name(h))
        return dict(sorted(out.items(), key=lambda kv: -len(kv[1])))

    def draft_card(self, allies, enemies, me):
        lines = []
        for title, team, key in (("OUR TEAM", allies, "wins"), ("ENEMY TEAM", enemies, "beat")):
            lines.append(title)
            for h in team:
                n = self.notes.get(h)
                if n:
                    you = " (YOU, the player)" if h == me else ""
                    label = "wins by" if key == "wins" else "beat it by"
                    lines.append(f"- {self.name(h)}{you}: peaks {n['phase']}; {label}: {n[key]}")
                    if key == "beat":
                        lines.append(f"  its plan: {n['wins']}")
            strengths = [f"{k} ({', '.join(v)})" for k, v in self.profile(team).items() if len(v) >= 2]
            lines.append(f"  Team strengths: {'; '.join(strengths) or 'mixed'}")
            weak = [k for k in ("reliable disables", "initiation", "tower damage", "wave clear", "saves")]
            weak = [k for k in weak if k not in self.profile(team)]
            if weak and len(team) == 5:
                lines.append(f"  Missing: {', '.join(weak)}")
        if me:
            lines.append(f"YOUR ABILITIES ({self.name(me)})")
            lines += [f"- {a}" for a in self.abilities(me)]
        return "\n".join(lines)

    # ---------- items ----------
    def next_items(self, hero, owned, clock):
        """Items people actually build on this hero now, as [(key, name, cost)], most popular first."""
        path = ASSETS / "popularity" / f"{hero}.json"
        if not path.exists():
            return []
        pop = json.loads(path.read_text(encoding="utf-8"))
        stages = ("early_game_items", "mid_game_items") if (clock or 0) < 900 else ("mid_game_items", "late_game_items")
        count = {}
        for s in stages:
            for item_id, n in pop.get(s, {}).items():
                count[int(item_id)] = count.get(int(item_id), 0) + n
        by_id = {i["id"]: k for k, i in self.items.items()}
        used = set(owned)
        for o in owned:  # a finished item also covers its parts
            used |= set(self.items.get(o, {}).get("components") or [])
        boots = {
            "boots",
            "power_treads",
            "phase_boots",
            "arcane_boots",
            "tranquil_boots",
            "travel_boots",
            "guardian_greaves",
        }
        parts = {p for i in self.items.values() for p in i.get("components") or []}
        out = []
        for item_id, _ in sorted(count.items(), key=lambda kv: -kv[1]):
            k = by_id.get(item_id)
            # Finished items only: nobody needs to be told to buy a Broadsword.
            if not k or k in used or self.items[k]["cost"] < 900 or not self.items[k].get("components"):
                continue
            if k in parts and self.items[k]["cost"] < 1700:
                continue
            if k in boots and boots & used:
                continue
            out.append((k, self.item_name(k), self.items[k]["cost"]))
        return out[:7]

    def item_effect(self, item, limit=120):
        """What the item really does this patch, so the model doesn't have to remember (or invent) it."""
        i = self.items[item]
        parts = [f"{a['title']}: {a['description']}" for a in i.get("abilities") or [] if a.get("description")]
        text = re.sub(r"<[^>]+>|\s+", " ", " ".join(parts)).strip()
        return text[:limit] or ", ".join(
            a["display"].replace("{value}", str(a["value"])) for a in i["attrib"][:3] if a.get("display")
        )

    # ---------- clock ----------
    def upcoming(self, clock, horizon=130):
        """[(name, seconds until it happens)], soonest first."""
        out = []
        for t in self.timers["repeating"]:
            if clock <= t["first"]:
                at = t["first"]
            else:
                at = t["first"] + -(-(clock - t["first"]) // t["every"]) * t["every"]
            if at <= t.get("last", 1e9) and at - clock <= horizon:
                out.append((t["name"], round(at - clock)))
        for t in self.timers["once"]:
            if 0 <= t["at"] - clock <= horizon:
                out.append((t["name"], round(t["at"] - clock)))
        length = self.timers["day_night_length"]
        left = length - clock % length
        if clock >= 0 and left <= 60:
            out.append(("night falls" if (clock // length) % 2 == 0 else "day breaks", round(left)))
        return sorted(out, key=lambda x: x[1])


_ABILITIES = {}
