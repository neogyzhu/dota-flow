"""Prompts, answer formats and model calls. Every piece of coaching the player sees starts here."""

import base64
import difflib
import json
import re
import time

import cv2
import httpx

from .trace import step

SLOW = {"read": 8, "call": 12, "plan": 40, "review": 60}  # seconds after which something is probably wrong

RULES = """You coach one Dota 2 player live, in the middle of a match on patch {patch}. You think like a top-ranked \
captain: you read the map, count who is alive, and turn every advantage into an objective.

You get FACTS measured from the game, and pictures. The FACTS are correct: never contradict them. If something is \
unknown, do not guess it.

How good players decide:
- More of us alive than them: take something now. Nearest enemy tower, Roshan, or their jungle. A kill with no objective is wasted.
- Fewer of us alive, or several enemies MISSING: give ground, clear waves near our towers, do not walk past the river.
- Fight when our key heroes have levels, items and big spells, near our towers or an objective, never for nothing.
- Push out the side lanes before a fight or Roshan, so the enemy has to choose.
- Strong early line-ups must take towers and the map before they fall off. Line-ups that scale trade, defend and farm safely.
- A core farms the safest open part of the map and joins fights he wins. A support gives vision, saves and starts kills.
- A spell or item that FACTS list as not ready cannot be used now. Never build a call on it.
- Low health or mana, or no escape: heal or leave first. Never tell a player under attack to stand still.
- Around Roshan and high ground: vision first, then bait, then commit. Never go up high ground without an advantage.

Current patch facts:
{patch_facts}

Rules for your answers:
- Only name heroes in this match, and only spells those heroes have. "We" and "our" mean the player's team.
- THEIR heroes never help us. Before writing a name, check which list it is in.
- Be specific to these heroes and this minute. Advice that fits any match is useless.
- Short plain words. Start with a verb. No hype. Never say "consider" or "try to"."""

CALL = """FACTS
{facts}

Our game plan: {plan}
Your last calls (do not repeat them; say what matters most NOW): {recent}
{trigger}
Picture 1 is the screen now. Picture 2 is the minimap: green is us, red is them.
Give the single most important call for the next 15 seconds. Answer in JSON with these fields:
- read: the situation in one sentence: who is alive, what is open, what is dangerous (max 18 words)
- action: the kind of move
- call: the order to the player, starting with a verb, naming the place or hero (max 12 words)
- why: the reason, from the FACTS (max 14 words)
- team: one thing a named teammate should do to make it work (max 14 words)
- danger: how likely the player is to die in the next 15 seconds

Example from a DIFFERENT match, for style only:
{{"read": "Two enemies are dead for a while and our wave is at their mid tower.", "action": "push", "call": "Hit mid tower now with the wave", "why": "It is 5 v 3 and nobody can defend for 20 seconds", "team": "Jakiro burns the tower, Axe stands in front to block", "danger": "low"}}"""

PLAN = """FACTS
{facts}

Items people build on {hero} at this stage, and what they do:
{items}
{trigger}
The picture is the minimap: green is us, red is them.
Make the strategy for the next few minutes: how OUR line-up beats THEIRS from this exact position. Answer in JSON. Every field \
is a full sentence that names heroes, spells or places from THIS match:
- matchup: whose line-up is stronger right now and whose is stronger later, and why (max 28 words)
- win_condition: the way we win this game: which heroes, which fight or objective, by what time (max 24 words)
- enemy_wants: how they win if we do nothing (max 20 words)
- route: three steps in order, each a concrete objective, from now until their base falls (max 14 words each)
- headline: win_condition in one line: our key hero or combo, the enemy or weakness it uses, and what we take (max 10 words)
- objective: the next thing to take, and when (max 14 words)
- team_tactic: how the five of us move and what each group does (max 24 words)
- fight: who starts, with which spell, who follows, what we save (max 24 words)
- kill_first: the enemy to kill first in a fight
- respect: the enemy who can win the fight alone
- respect_why: which spell or item of his to wait for or dodge (max 14 words)
- my_job: what {hero} does in the next three minutes (max 20 words)
- map_move: which lane to push or which area to hold or ward (max 20 words)
- next_item: the best next item from the list against THESE enemies
- item_why: what it solves against a named enemy (max 14 words)
- avoid: the mistake that would lose this game (max 16 words)

Example from a DIFFERENT match, for style only:
{{"matchup": "We are stronger until about 25 minutes with Axe and Jakiro; their Medusa takes over later.", "win_condition": "Axe catches Medusa before her third item, then Jakiro takes two towers per won fight.", "enemy_wants": "Stall behind Keeper of the Light's wave clear until Medusa is too big to kill.", "route": ["Kill mid tower with the next siege wave", "Smoke into their jungle and catch Medusa", "Roshan, then high ground with Aegis"], "headline": "Axe catches Medusa before 25 minutes, Jakiro takes towers"}}"""

REVIEW = """The match is over. Coach the player on their game as {hero}.

RECORDED MOMENTS (everything we know; nothing else may be mentioned)
{moments}

PROGRESS (level, last hits, deaths, gold)
{samples}

Pick the {n} recorded moments that cost the most. You did not see the fights, so never invent who killed the player, which spells \
were used, or who won. Answer in JSON with these fields:
- summary: the pattern in these moments (max 20 words)
- mistakes: for each, `when` is the recorded time; `what` restates that moment (max 18 words); `instead` is what to do next \
time in the same situation with {hero} (max 20 words)
- goal: one habit for the next match that can be measured (max 18 words)"""

READ = """Crops of a Dota 2 screen. Top row, left to right: Radiant kills, game clock, Dire kills; then the player's K/D/A and \
LH/DN lines; then gold. Below: hero panel. The hero's name is above the portrait, the level is in the circle at its \
lower left, the green bar is health / maximum, the blue bar is mana / maximum. At the far right of the panel, the round \
slot with a scroll is the teleport scroll: the small number at its lower right is how many are left (a number in its middle is a cooldown). Write the hero's name as printed.
Read exactly what is written. Use null for anything you cannot see."""


def text(limit):
    """A real sentence: long enough to say something, short enough to read in a fight."""
    return {"type": "string", "minLength": 12, "maxLength": limit}


def obj(**props):
    return {"type": "object", "properties": props, "required": list(props), "additionalProperties": False}


def choice(options, fallback="none"):
    return {"type": "string", "enum": [*dict.fromkeys(options), fallback]}


def read_schema():
    num = {"type": ["integer", "null"]}
    keys = "score_radiant score_dire kills deaths assists last_hits denies gold level hp hp_max mana mana_max tp"
    return obj(
        clock={"type": ["string", "null"], "maxLength": 7},
        hero={"type": ["string", "null"], "maxLength": 24},
        **{k: num for k in keys.split()},
    )


def call_schema():
    # `read` comes first so the model sums up the situation before it decides.
    return obj(
        read=text(170),
        action=choice("fight retreat farm push defend gank ward roshan heal buy rotate regroup".split(), "wait"),
        call=text(100),
        why=text(110),
        team=text(110),
        danger={"type": "string", "enum": ["low", "medium", "high"]},
    )


def plan_schema(enemies, items):
    return obj(
        matchup=text(220),
        win_condition=text(190),
        enemy_wants=text(170),
        route={"type": "array", "items": text(120), "minItems": 3, "maxItems": 3},
        headline=text(70),
        objective=text(120),
        team_tactic=text(190),
        fight=text(190),
        kill_first=choice(enemies, "whoever is out of position"),
        respect=choice(enemies),
        respect_why=text(120),
        my_job=text(170),
        map_move=text(160),
        next_item=choice(items, "unknown"),
        item_why=text(120),
        avoid=text(140),
    )


def review_schema(times, n):
    mistake = obj(when={"type": "string", "enum": times}, what=text(180), instead=text(190))
    return obj(
        summary=text(200),
        mistakes={"type": "array", "items": mistake, "minItems": n, "maxItems": n},
        goal=text(180),
    )


def encode(img, quality=88):
    return (
        "data:image/jpeg;base64,"
        + base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1]).decode()
    )


class Brain:
    def __init__(self, kb, url):
        self.kb, self.url = kb, url.rstrip("/")
        self.http = httpx.Client(timeout=90)
        self.ms = {}  # kind -> last response time

    def healthy(self):
        """Answering and finished loading. llama.cpp lists its model before it is ready, so check /health first."""
        try:
            health = self.http.get(self.url.removesuffix("/v1") + "/health", timeout=3).status_code
            return health != 503 and self.http.get(self.url + "/models", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def ask(self, kind, schema, user, images=(), system=None, max_tokens=500, temperature=0.3):
        content = [{"type": "image_url", "image_url": {"url": encode(i)}} for i in images]
        content.append({"type": "text", "text": user})
        messages = [{"role": "system", "content": system}] if system else []
        t = time.monotonic()
        r = self.http.post(
            self.url + "/chat/completions",
            json={
                "model": "local",
                "messages": [*messages, {"role": "user", "content": content}],
                "temperature": temperature,
                "max_tokens": max_tokens,
                "chat_template_kwargs": {"enable_thinking": False},
                "response_format": {"type": "json_schema", "json_schema": {"name": kind, "schema": schema}},
            },
        )
        r.raise_for_status()
        self.ms[kind] = round((time.monotonic() - t) * 1000)
        raw = r.json()["choices"][0]["message"]["content"]
        step(kind.upper(), f"question:\n{user}\nanswer:\n{raw}", detail=True)
        if self.ms[kind] > SLOW[kind] * 1000:
            hint = 'The graphics card may be out of memory: close other programs or use model = "4b" in config.toml'
            step(kind.upper(), f"took {self.ms[kind] / 1000:.0f} s, which is slow. {hint}", every=60, key="slow")
        out = json.loads(raw)
        missing = [k for k in schema["required"] if k not in out]
        if missing:
            raise ValueError(f"{kind} answer is missing {missing}")
        return out

    # ---------- the four jobs ----------
    def system(self, m):
        rules = RULES.format(
            patch=self.kb.timers["patch"], patch_facts="\n".join("- " + f for f in self.kb.timers["patch_facts"])
        )
        return rules + "\n\nTHIS MATCH\n" + self.kb.draft_card(m.team(), m.team(False), m.me)

    def read(self, sheet, heroes):
        """Numbers and the hero's name. Free text, because a forced list makes it pick a wrong near match."""
        out = self.ask("read", read_schema(), READ, [sheet], max_tokens=260, temperature=0)
        out["name_read"] = out["hero"]
        out["hero"] = self.match_name(out["hero"], heroes)
        return out

    def match_name(self, text, heroes):
        """Turn printed text into a hero. Forgives small misreadings, but only towards heroes in this match."""
        text = re.sub(r"[^a-z]+", " ", (text or "").lower()).strip()
        if not text:
            return None
        exact = {re.sub(r"[^a-z]+", " ", n.lower()).strip(): h for n, h in self.kb.hero_by_name.items()}
        if text in exact:
            return exact[text]
        here = {n: h for n, h in exact.items() if h in heroes}
        close = difflib.get_close_matches(text, here, 1, 0.8)
        return here[close[0]] if close else None

    def call(self, m, scene, minimap, trigger=None):
        plan = m.plan["win_condition"] + " Next objective: " + m.plan["objective"] if m.plan else "not set yet"
        user = CALL.format(
            facts=m.facts(),
            plan=plan,
            recent="; ".join(c["call"] for c in list(m.calls)[-3:]) or "none",
            trigger=f"THIS JUST CHANGED: {trigger}. React to it." if trigger else "",
        )
        return self.checked(m, "call", call_schema(), user, [scene, minimap], self.system(m), 320)

    def strategy(self, m, minimap, trigger=None):
        enemies = [self.kb.name(h) for h in m.team(False)]
        gold = m.read.get("gold")
        items = self.kb.next_items(m.me, m.items, m.clock())
        listed = [
            f"- {n}, {c} gold{' (can buy now)' if gold is not None and gold >= c else ''}. {self.kb.item_effect(k)}"
            for k, n, c in items
        ]
        user = PLAN.format(
            facts=m.facts(),
            hero=self.kb.name(m.me),
            items="\n".join(listed) or "- no data",
            trigger=f"THIS JUST CHANGED: {trigger}." if trigger else "",
        )
        schema = plan_schema(enemies, [n for _, n, _ in items])
        out = self.checked(m, "plan", schema, user, [minimap], self.system(m), 1000)
        if out:
            out["item_cost"] = next((c for _, n, c in items if n == out["next_item"]), None)
        return out

    def review(self, m):
        """Only explains what was recorded. With nothing recorded there is no review."""
        from .state import mmss

        moments = m.moments()
        if not moments:
            return None
        n = min(3, len(moments))
        samples = "\n".join(
            f"{mmss(s['clock'])}: level {s['level']}, last hits {s['last_hits']}, deaths {s['deaths']}, gold {s['gold']}"
            for s in m.samples[::3]
        )
        user = REVIEW.format(
            hero=self.kb.name(m.me),
            moments="\n".join(f"- {t}: {text}" for t, text in moments.items()),
            samples=samples or "none",
            n=n,
        )
        out = self.checked(m, "review", review_schema(list(moments), n), user, (), self.system(m), 800)
        if out:
            out["mistakes"] = list({x["when"]: x for x in out["mistakes"]}.values())
        return out

    # ---------- guards ----------
    def checked(self, m, kind, schema, user, *args):
        """Ask, and ask once more if the answer names heroes who are not in this match."""
        for _ in range(2):
            out = self.ask(kind, schema, user, *args)
            strangers = self.kb.foreign_heroes(
                " ".join(str(v) for v in out.values()), [*m.heroes, *m.team(), *m.team(False), m.me]
            )
            if not strangers:
                return out
            step(kind.upper(), f"answer rejected: it names {', '.join(strangers)}, who is not in this match")
            user += f"\n\nYour last answer named {', '.join(strangers)}, who is NOT in this match. Use only heroes from this match."
        return None

    @staticmethod
    def repeats(new, recent):
        def norm(s):
            return re.sub(r"\W+", " ", s.lower()).strip()

        return any(difflib.SequenceMatcher(None, norm(new), norm(r)).ratio() > 0.78 for r in recent)
