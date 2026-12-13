"""Prompts, answer formats and model calls. Every piece of coaching the player sees starts here."""

import base64
import difflib
import json
import re
import time
from collections import deque

import cv2
import httpx

from . import playbook
from .trace import step

SLOW = {"read": 8, "call": 12, "recap": 15, "plan": 40, "review": 60}  # seconds after which something is probably wrong

RULES = """You coach one Dota 2 player live, in the middle of a match on patch {patch}. You are a calm, top-ranked coach. \
You know that each position has a different job at each stage, and that most of the time the best advice is to do that job well.

You get FACTS measured from the game, and pictures. The FACTS are correct: never contradict them. If something is \
unknown, do not guess it.

How good coaches talk:
- Say where to be and what to aim for. The player knows how to play the hero: no spell combos, no instructions for every wave.
- The goal changes with the game: farm, hold the lane, take runes, move to another lane, avoid a fight, avoid an area, smoke, \
place vision, defend, or take something. Pick what fits this position and this minute, not what sounds exciting.
- Fights need numbers, health, big spells and a reason. If those are missing, the right call is to do something else.
- The player is somewhere for a reason. Help with what they and the teammates around them are doing now. Send them away only \
when FACTS show a danger there.
- Use the map: enemies seen far away make this side safe, enemies missing make it dangerous.
- A spell or item that FACTS list as not ready cannot be used now.

Current patch facts:
{patch_facts}

Rules for your answers:
- Only name heroes in this match. "We" and "our" mean the player's team. THEIR heroes never help us.
- Be specific to this position, this minute and this map. Advice that fits any match is useless.
- Short plain words. Start with a verb. No hype. Never say "consider" or "try to"."""

# Instructions that stay the same go into the system prompt: the model server remembers them between questions.
CALL_RULES = """

YOUR TASK: LIVE CALL
You get the FACTS, the list of moves that make sense now, and a picture of the minimap: green is us, red is them.
Decide if the player needs to hear something new for the next 20 seconds. Answer in JSON with these fields:
- read: what matters on the map for THIS player (max 9 words)
- action: one move from the list. Choose keep if the player should simply go on with the current job
- danger: how likely the player is to die in the next 15 seconds
- call: the advice, starting with a verb, saying where or what for (max 11 words). It must match the action
- why: the reason, from the FACTS (max 10 words)

Examples from DIFFERENT matches, for style only:
{"read": "Their mid and both supports are missing", "action": "play_safe", "danger": "medium", "call": "Farm closer to our side until they show", "why": "Three enemies not seen for 20 seconds"}
{"read": "Fight bottom, far away and even", "action": "skip_fight", "danger": "low", "call": "Leave that fight, push top and take the jungle", "why": "You arrive in 25 seconds, too late"}
{"read": "Lane is calm, wave in the middle", "action": "keep", "danger": "low", "call": "Keep farming the lane", "why": "Nothing changed"}"""

CALL = """FACTS
{facts}

POSSIBLE MOVES now (nothing else makes sense at this moment)
{moves}

Our plan: {plan}
Your last calls (do not repeat them): {recent}
{trigger}"""

PLAN_RULES = """

YOUR TASK: PLAN FOR THE NEXT MINUTES
You get the FACTS, a list of items and a picture of the minimap: green is us, red is them.
Decide what this player should aim for in the next three minutes, given the position, the stage, whether we are ahead or behind, \
and the two line-ups. Answer in JSON with these fields:
- win_condition: how our line-up beats theirs in this match: which heroes, when they are strong, what kind of fight (max 24 words)
- focus: the one thing to aim for now, from the list
- headline: that focus for this match in one line the player can remember (max 9 words)
- my_job: what the player does until something changes (max 12 words)
- where: where to farm or stand now, and why it is good (max 14 words)
- avoid: the place, enemy or habit that is dangerous for this player now (max 14 words)
- fight_when: when the player should join a fight, and when not (max 18 words)
- respect: the enemy who is most dangerous to this player
- respect_why: what to watch for from that enemy (max 12 words)
- next_item: the best next item from the list against THESE enemies
- item_why: what it solves against a named enemy (max 12 words)

Form of the answer. Replace everything in <> with what is true in THIS match, and never write <>:
{"win_condition": "<heroes> beat them <when or in what kind of fight>, so <what that means for the next minutes>.", "focus": "...", \
"headline": "<verb> <where or with whom> until <next milestone of this player>", "my_job": "<first thing to do>, then <second thing>", \
"where": "<place>: <where their heroes were just seen>", "avoid": "<place or habit> while <enemy> <reason from FACTS>", "fight_when": \
"<condition about numbers, place or a named ally>. Not <when>."}"""

PLAN = """FACTS
{facts}

Items people build on {hero} at this stage, and what they do:
{items}
{trigger}"""

RECAP_RULES = """

YOUR TASK: FIGHT RECAP
A fight just ended. You get what was RECORDED about it and the FACTS now. Explain it to the player in three short lines, calmly and \
without blame. You did not see the fight: never say who killed the player or which spells were used. Build only on the record: numbers, \
who was not visible, the order of deaths, health, what was left unused. Answer in JSON with these fields:
- what: what decided the fight, from the record (max 12 words)
- lesson: what to do differently in the same situation, as an order (max 11 words)
- next: what to do first {when} (max 11 words)

Example from a DIFFERENT match, for style only:
{{"what": "You were alone against three, two of them not visible before", "lesson": "Leave the far lane when two or more are missing", "next": "Farm the camps near our base, their team is on top"}}"""

RECAP = """RECORDED ABOUT THE FIGHT
{story}

FACTS NOW
{facts}"""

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


def call_schema(actions):
    # `read` comes first so the model sums up the situation before it decides. `action` can only be a move that the
    # playbook allows now. Then the order, so it can be shown while the reason is still being written.
    return obj(
        read=text(90),
        action={"type": "string", "enum": list(actions)},
        danger={"type": "string", "enum": ["low", "medium", "high"]},
        call=text(90),
        why=text(90),
    )


def plan_schema(enemies, items, focus):
    # The long view first: it makes the model think about the line-ups before it picks what to do now.
    return obj(
        win_condition=text(190),
        focus={"type": "string", "enum": list(focus)},
        headline=text(64),
        my_job=text(90),
        where=text(110),
        avoid=text(110),
        fight_when=text(140),
        respect=choice(enemies),
        respect_why=text(100),
        next_item=choice(items, "unknown"),
        item_why=text(110),
    )


def recap_schema():
    return obj(what=text(100), lesson=text(90), next=text(90))


def review_schema(times, n):
    mistake = obj(when={"type": "string", "enum": times}, what=text(180), instead=text(190))
    return obj(
        summary=text(200),
        mistakes={"type": "array", "items": mistake, "minItems": n, "maxItems": n},
        goal=text(180),
    )


# The answer so far, once the order is complete: action, danger, and the order as a JSON string.
CALL_DONE = re.compile(r'"action":\s*"(\w+)",\s*"danger":\s*"(\w+)",\s*"call":\s*("(?:[^"\\]|\\.)*")')
KEEP = re.compile(r'"action":\s*"keep"')


def encode(img, quality=88):
    return (
        "data:image/jpeg;base64,"
        + base64.b64encode(cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])[1]).decode()
    )


class Nothing(Exception):
    """The model decided that nothing new needs to be said."""


class Interrupted(Exception):
    """Something more important happened while the model was answering."""


# The server has two slots. Keeping each job on its own means its instructions stay in memory.
SLOT = {"call": 0, "read": 0, "plan": 1, "recap": 1, "review": 1}


class Brain:
    def __init__(self, kb, url):
        self.kb, self.url = kb, url.rstrip("/")
        self.http = httpx.Client(timeout=90)
        self.ms = {}  # kind -> last response time
        self.tried = {k: deque(maxlen=200) for k in SLOT}  # was each answer allowed? For the log and the evaluation
        self.lessons = {}  # what earlier matches of this player showed, from learn.py

    def healthy(self):
        """Answering and finished loading. llama.cpp lists its model before it is ready, so check /health first."""
        try:
            health = self.http.get(self.url.removesuffix("/v1") + "/health", timeout=3).status_code
            return health != 503 and self.http.get(self.url + "/models", timeout=3).status_code == 200
        except httpx.HTTPError:
            return False

    def ask(self, kind, schema, user, images=(), system=None, max_tokens=500, temperature=0.3, watch=None):
        """One question, one JSON answer. `watch(text so far)` runs while it is being written and may raise Interrupted."""
        content = [{"type": "image_url", "image_url": {"url": encode(i)}} for i in images]
        content.append({"type": "text", "text": user})
        messages = [{"role": "system", "content": system}] if system else []
        t = time.monotonic()
        body = {
            "model": "local",
            "messages": [*messages, {"role": "user", "content": content}],
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": True,
            "id_slot": SLOT[kind],
            "chat_template_kwargs": {"enable_thinking": False},
            "response_format": {"type": "json_schema", "json_schema": {"name": kind, "schema": schema}},
        }
        raw = ""
        # Leaving the block early closes the connection, and the server stops working on the answer.
        with self.http.stream("POST", self.url + "/chat/completions", json=body) as r:
            r.raise_for_status()
            for line in r.iter_lines():
                if not line.startswith("data: {"):
                    continue
                choices = json.loads(line[6:]).get("choices")
                raw += (choices[0]["delta"].get("content") or "") if choices else ""
                if watch:
                    watch(raw)
        self.ms[kind] = round((time.monotonic() - t) * 1000)
        step(kind.upper(), f"question:\n{user}\nanswer:\n{raw}", detail=True)
        if self.ms[kind] > SLOW[kind] * 1000:
            hint = 'The graphics card may be out of memory: close other programs or use model = "4b" in config.toml'
            step(kind.upper(), f"took {self.ms[kind] / 1000:.0f} s, which is slow. {hint}", every=60, key="slow")
        out = json.loads(raw)
        missing = [k for k in schema["required"] if k not in out]
        if missing:
            raise ValueError(f"{kind} answer is missing {missing}")
        return out

    # ---------- the jobs ----------
    def system(self, m, s=None):
        """The rules, this match, and what this position should do at this stage."""
        rules = RULES.format(
            patch=self.kb.timers["patch"], patch_facts="\n".join("- " + f for f in self.kb.timers["patch_facts"])
        )
        out = rules + "\n\nTHIS MATCH\n" + self.kb.draft_card(m.team(), m.team(False), m.me)
        if s:
            out += "\n\n" + playbook.card(s)
            learned = self.lessons.get(f"{s.position}/{s.phase}")
            out += "\nFROM THIS PLAYER'S OWN MATCHES\n- " + "\n- ".join(learned) if learned else ""
        return out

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

    def call(self, m, minimap, trigger=None, early=None, stop=None, s=None):
        """A live call, {"action": "keep"} if nothing new is worth saying, or None if no acceptable answer came back.
        `early(answer)` gets the order as soon as it is written. `stop()` says if it should be dropped."""
        s = s or playbook.assess(m, time.monotonic())
        sent = []

        def watch(raw):
            if stop and stop():
                raise Interrupted
            if KEEP.search(raw):
                raise Nothing  # the rest of the answer would be thrown away
            if early and not sent and (found := CALL_DONE.search(raw)):
                first = {"action": found[1], "danger": found[2], "call": json.loads(found[3]), "why": ""}
                if not self.faults(m, s, first["call"], first["action"]):
                    sent.append(True)
                    early(first)

        user = CALL.format(
            facts=m.facts(s),
            moves="\n".join(f"- {k}: {v}" for k, v in s.actions.items()),
            plan=f"{m.plan['headline']}. {m.plan['my_job']}" if m.plan else "not set yet",
            recent="; ".join(c["call"] for c in list(m.calls)[-3:]) or "none",
            trigger=f"THIS JUST CHANGED: {trigger}. Say what it means for this player, or choose keep."
            if trigger
            else "",
        )
        system = self.system(m, s) + CALL_RULES
        try:
            out, bad = self.checked(
                "call",
                call_schema(s.actions),
                user,
                lambda o: self.call_faults(m, s, o),
                [minimap],
                system,
                220,
                watch=watch,
            )
        except Nothing:
            return {"action": "keep"}
        if bad.get("call"):
            return None  # silence is better than a call the playbook rules out
        if out["action"] == "keep":
            return {"action": "keep"}
        return out | dict.fromkeys(bad, "")  # a bad reason only costs the reason

    def call_faults(self, m, s, o):
        why = self.strangers_fault(m, o["why"]) + playbook.backwards(o["why"])  # a reason is not an order
        return {"call": self.faults(m, s, o["call"], o["action"]) if o["action"] != "keep" else [], "why": why}

    def strategy(self, m, minimap, trigger=None, stop=None, s=None):
        s = s or playbook.assess(m, time.monotonic())

        def watch(_):
            if stop and stop():
                raise Interrupted

        enemies = [self.kb.name(h) for h in m.team(False)]
        gold = m.read.get("gold")
        items = self.kb.next_items(m.me, m.items, m.clock())
        listed = [
            f"- {n}, {c} gold{' (can buy now)' if gold is not None and gold >= c else ''}. {self.kb.item_effect(k)}"
            for k, n, c in items
        ]
        user = PLAN.format(
            facts=m.facts(s),
            hero=self.kb.name(m.me),
            items="\n".join(listed) or "- no data",
            trigger=f"THIS JUST CHANGED: {trigger}." if trigger else "",
        )
        focus = playbook.focus(s)

        def faults(o):
            out = {k: playbook.check(m, s, o[k], plan=True) for k in ("headline", "my_job", "fight_when")}
            # After the colon comes what the enemies are doing, which may be in any lane.
            out["where"] = playbook.check(m, s, re.split(r":|\bbecause\b", o["where"])[0], plan=True)
            if re.search(r"\b(?:if|when)\b.*\bmissing\b", playbook.orders(o["fight_when"]), re.I):
                out["fight_when"].append("enemies who are missing are a reason not to fight")
            for k in ("win_condition", "avoid", "respect_why", "item_why"):
                out[k] = ["write real names and reasons instead of <>"] if "<" in o[k] else []
            out["avoid"] += playbook.chased_away(s, "avoid " + o["avoid"])
            if re.search(r"\bmissing\b", o["where"]):
                out["where"].append(
                    "for `where`, say where enemies were seen. Missing enemies are no reason to go somewhere"
                )
            return {k: out.get(k, []) + self.strangers_fault(m, str(v)) for k, v in o.items()}

        schema = plan_schema(enemies, [n for _, n, _ in items], focus)
        out, bad = self.checked(
            "plan", schema, user, faults, [minimap], self.system(m, s) + PLAN_RULES, 700, watch=watch
        )
        out |= dict.fromkeys(bad, "")
        # The focus is the model's own choice from what is possible, so it can stand in for a line that broke a rule.
        out["headline"] = out["headline"] or out["focus"][0].upper() + out["focus"][1:]
        out["my_job"] = out["my_job"] or out["headline"]
        for k in ("headline", "my_job", "where", "avoid", "fight_when"):
            out[k] = out[k][:1].upper() + out[k][1:]
        out["item_cost"] = next((c for _, n, c in items if n == out["next_item"]), None)
        return out

    def recap(self, m, story, s=None, stop=None):
        """Explain the fight that just ended. `story` is the record; the model adds the lesson."""
        s = s or playbook.assess(m, time.monotonic())

        def watch(_):
            if stop and stop():
                raise Interrupted

        def faults(o):
            out = {k: self.strangers_fault(m, v) for k, v in o.items()}
            out["next"] += playbook.check(m, s, o["next"], plan=True)
            for k in ("what", "lesson"):  # small models mix up who was there and who was missing
                if re.search(r"\balone\b", o[k]) and k == "what" and "worst moment: 1 of us" not in " ".join(story):
                    out[k].append("the record doesn't say the player was alone")
                if re.search(r"\b(?:ally|allies|teammates?)\b[^.,]*\b(?:missing|not visible)", o[k], re.I):
                    out[k].append("the ones not visible were enemies, not allies")
            return out

        when = "after respawning" if m.is_dead(m.me) else "now"
        out, bad = self.checked(
            "recap",
            recap_schema(),
            RECAP.format(story="\n".join(story), facts=m.facts(s)),
            faults,
            (),
            self.system(m, s) + RECAP_RULES.format(when=when),
            200,
            watch=watch,
        )
        return None if bad.get("what") or bad.get("lesson") else out | dict.fromkeys(bad, "")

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
        faults = lambda o: {"review": self.strangers_fault(m, " ".join(map(str, o.values())))}  # noqa: E731
        out, bad = self.checked("review", review_schema(list(moments), n), user, faults, (), self.system(m), 800)
        if bad:
            return None
        out["mistakes"] = list({x["when"]: x for x in out["mistakes"]}.values())
        return out

    # ---------- guards ----------
    def strangers(self, m, words):
        return self.kb.foreign_heroes(words, [*m.heroes, *m.team(), *m.team(False), m.me])

    def strangers_fault(self, m, words):
        found = self.strangers(m, words)
        return [f"{', '.join(found)} is NOT in this match"] if found else []

    def faults(self, m, s, words, action):
        return self.strangers_fault(m, words) + playbook.check(m, s, words, action)

    def checked(self, kind, schema, user, faults, *args, **more):
        """Ask, check every field, and ask once more with the exact reasons. Returns (answer, fields still wrong)."""
        for attempt in range(2):
            out = self.ask(kind, schema, user, *args, **more)
            bad = {k: v for k, v in faults(out).items() if v}
            self.tried[kind].append(not bad)
            if not bad:
                break
            reasons = list(dict.fromkeys(r for v in bad.values() for r in v))
            said = "; ".join(f'"{out[k]}"' for k in bad if k in out)
            step(
                "RULES",
                f"{kind} {'sent back' if not attempt else 'still wrong, not shown'}: {said} because {'; '.join(reasons)}",
            )
            if set(bad) == {"why"}:
                break  # the call itself is fine: don't lose seconds on it
            user += (
                f"\n\nYour last answer said {said}. That is wrong now: {'; '.join(reasons)}. Answer again without it."
            )
        return out, bad

    @staticmethod
    def repeats(new, recent):
        def norm(s):
            return re.sub(r"\W+", " ", s.lower()).strip()

        return any(difflib.SequenceMatcher(None, norm(new), norm(r)).ratio() > 0.78 for r in recent)
