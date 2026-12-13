"""Runs the coach: one thread watches, one reacts, one plans. The overlay only reads `view()`."""

import json
import threading
import time

import cv2

from . import learn, playbook, recap
from .brain import Interrupted
from .config import DEBUG
from .eyes import Eyes, HealthMeter, to1080
from .gsi import redacted
from .state import Match, mmss
from .trace import error, step


class Coach:
    def __init__(self, cfg, kb, source, brain, recorder, hero=None, feed=None):
        self.cfg, self.kb, self.source, self.brain, self.rec = cfg, kb, source, brain, recorder
        self.feed, self.fed = feed, None  # Dota's data feed, and its newest snapshot while it is sending
        self.feed_seen, self.waited_for_feed = (0, 0.0), None
        self.match_id, self.over = None, None  # Dota's ids: the current match, and the one that ended
        self.eyes = Eyes(kb)
        self.match = Match(kb)
        self.item_names = tuple(i["dname"] for i in kb.items.values())
        self.hero = self.match.me_override = hero  # chosen by the player with --hero
        self.problem = None
        self.meter = HealthMeter()
        self.frame = None  # newest 1080p frame with our own window masked out
        self.mask = None  # overlay rectangle in 1080p coordinates, set by the overlay
        self.status = "Starting"
        self.review = None
        self.in_match = False
        self.stop = threading.Event()
        self.wake, self.plan_now = threading.Event(), threading.Event()
        self.plan_reason = None
        self.calls_at = 0.0
        self.calling = False  # answering an event: a new plan waits so the graphics card is free
        self.look_ms = 0
        self.now, self.noted_at, self.last_news = None, 0.0, {}  # the playbook's view of this moment
        self.position = None  # chosen by the player, 1-5
        self.role, self.role_new = None, None  # what the plan was made for, and a change that has to last first
        self.hero_told, self.hero_at = None, 0.0  # the hero we named last, and since when
        self.hero_logged = None
        self.quiet = False  # the model said nothing new is worth saying
        self.recap, self.recap_until = None, 0.0  # the last fight explained; while dead it stays until we are back
        self.recapped = 0.0  # death time of the last fight we explained
        self.grades = learn.Grades(recorder)

    def start(self):
        for fn in (self.watch, self.react, self.think):
            threading.Thread(target=self._guard, args=(fn,), daemon=True, name=fn.__name__).start()

    def _guard(self, fn):
        while not self.stop.is_set():
            try:
                return fn()
            except Exception as e:  # one bad frame or a model hiccup must not end the session
                if self.stop.is_set():
                    return  # closing down: the model server going away is expected
                self.problem = f"{fn.__name__}: {type(e).__name__}"
                error(f"the '{fn.__name__}' loop failed and restarts in 2 seconds")
                self.stop.wait(2)

    def wait_for(self, text):
        """What we are waiting for, on the overlay and in the terminal."""
        self.status = text
        step("WAIT", text, every=10)

    # ---------- Dota's own data ----------
    def take_feed(self):
        """Merge Dota's newest data into the match. Runs on the watch thread, next to what the screen shows."""
        if not self.feed:
            return
        s, before = self.feed.latest(), self.fed
        if s is before:
            return
        self.fed = s
        if s is None:
            step("GSI", "Dota went silent. Reading numbers from the screen until it is back")
            self.match.lose_feed()
            return
        if before is None:
            step("GSI", "Dota is sending data: your hero, numbers, items and cooldowns are exact now")
        if s.state == "over" and self.over != s.match:
            step("GSI", "Dota says the match is over")
            self.over = s.match
            self.finish()
        elif s.state == "live":
            if self.match_id and s.match and s.match != self.match_id:
                step("GSI", "a different match started")
                self.finish()
            self.match_id = s.match or self.match_id
            m = self.match
            m.set_feed(s)
            if m.own and m.own.alive and m.read.get("hp") is not None and m.read.get("hp_max"):
                self.health(m, *self.meter.track(m.read["hp"] / m.read["hp_max"], s.at))
            if m.triggers:
                self.wake.set()
        elif before and before.state == "live":
            step("GSI", "you left the match")
            self.match.lose_feed()

    @property
    def feed_live(self):
        return bool(self.fed and self.fed.state == "live")

    def log_feed(self):
        """One summary every 10 seconds, and a hint when Dota sends nothing during a match."""
        now, (count, at) = time.monotonic(), self.feed_seen
        if not self.feed or now - at < 10:
            return
        self.feed_seen = (self.feed.count, now)
        if self.fed:
            s, m = self.fed, self.match
            what = {"none": "no match running", "over": "match over"}.get(s.state)
            if not what:
                who = self.kb.name(m.own.hero) if m.own else "nobody selected"
                mode = "spectating" if s.spectating else "playing"
                what = f"{mode} as {who}, {sum(map(len, m.roster.values()))}/10 heroes named"
                what += f", {len(s.places)} on the minimap" if s.has_map else ", no minimap data (using the screen)"
            step("GSI", f"{self.feed.count - count} updates in 10 s, {self.feed.size // 1024} KB each | {what}")
            if self.cfg.get("debug", {}).get("pictures"):
                DEBUG.mkdir(exist_ok=True)
                text = json.dumps(redacted(s.raw), indent=1)
                (DEBUG / "4-dota-data.json").write_text(text, encoding="utf-8")
        elif self.in_match and not self.feed.count:
            step(
                "GSI",
                "nothing from Dota yet, so numbers are read from the screen. To fix it: in Steam, right-click Dota 2, "
                "Properties, Launch Options, add  -gamestateintegration  and restart Dota",
                every=120,
                key="no feed",
            )

    # ---------- thread 1: eyes ----------
    def watch(self):
        cv2.setNumThreads(2)  # leave the processor to the game
        period = 1 / max(1, self.cfg["eyes"]["fps"])
        tick, lost, candidate = 0, None, None
        self.looks, size = [], None
        while not self.stop.wait(0.001):
            t = time.monotonic()
            raw = self.source.grab()
            self.take_feed()
            self.log_feed()
            if raw is None:
                if getattr(self.source, "done", False):
                    self.finish()
                    self.status = "Recording finished"
                    return
                self.wait_for("Waiting for Dota: " + self.source.why)
                self.stop.wait(0.5)
                continue
            if raw.shape != size:
                size = raw.shape
                step("EYES", f"first picture: {size[1]}x{size[0]}, window at {self.source.rect or 'demo'}")
            f = to1080(raw).copy()
            if self.mask:
                x, y, w, h = self.mask
                f[max(0, y) : y + h, max(0, x) : x + w] = 40
            width = self.eyes.hp_width(f)
            m = self.match

            if tick % 10 == 0 and not all(m.heroes):
                names = self.eyes.heroes(f) if width or self.feed_live else [None] * 10
                # The same answer twice in a row before we believe a portrait.
                if candidate:
                    sure = [a if a == b else None for a, b in zip(names, candidate)]
                    if sum(map(bool, sure)) >= 2 and m.add_portraits(sure):
                        self.log_draft(m)
                candidate = names

            ended = self.fed and self.fed.state == "over"
            if self.feed_live or (not ended and any(m.heroes) and (width or any(self.eyes.dead(f)))):
                if not self.in_match:
                    step("EYES", "match found")
                self.in_match, lost = True, None
                self.frame = f
                self.look(m, f, width, tick)
            elif self.in_match:
                lost = lost or t
                step("EYES", "the match screen is gone (menu, scoreboard or the match ended)", every=30, key="gone")
                if t - lost > 25:  # the HUD is gone while Dota is in front: the match ended
                    step("EYES", "gone for 25 seconds: treating the match as over")
                    self.finish()
                    candidate = None
            else:
                bar = "found" if width else "NOT found"
                found = sum(map(bool, candidate or []))
                self.wait_for(f"Waiting for a match: health bar {bar}, {found} of 10 heroes recognised (needs 2)")
            tick += 1
            self.look_ms = round((time.monotonic() - t) * 1000)
            self.log_looks(m, width)
            # Never use more than about half of one core, even on a slow machine.
            self.stop.wait(max(period - (time.monotonic() - t), (time.monotonic() - t) * 0.9))

    def log_draft(self, m):
        for side, first in (("Radiant", 0), ("Dire", 5)):
            parts = []
            for i in range(first, first + 5):
                if m.heroes[i]:
                    parts.append(self.kb.name(m.heroes[i]))
                else:
                    guess, score, lead = self.eyes.guesses[i]
                    why = f"best guess {guess}, score {score:.2f} (needs 0.74), lead {lead:.2f} (needs 0.10)"
                    parts.append(f"slot {i + 1} UNKNOWN [{why}]")
            step("EYES", f"{side}: " + ", ".join(parts))

    def log_looks(self, m, width):
        """One summary every 10 seconds instead of ten lines a second."""
        now = time.monotonic()
        self.looks.append((now, self.look_ms))
        if now - self.looks[0][0] < 10:
            return
        ms = sum(x for _, x in self.looks) / len(self.looks)
        text = f"{len(self.looks)} screenshots in 10 s, {ms:.0f} ms each"
        if self.in_match:
            on_map = [self.kb.name(h) for h, (*_, t) in m.seen.items() if now - t < 10]
            health = f"{m.health:.0%}" if m.health is not None else "not calibrated yet"
            text += f" | {sum(map(bool, m.heroes))}/10 heroes known, {m.numbers()}, health {health} (bar {width} px)"
            text += f" | minimap: {', '.join(on_map) or 'no hero icons found'}"
            text += f" | towers: {'tracked' if m.towers_known else 'not read yet'}, side {m.side or 'unknown'}"
        step("EYES", text)
        self.looks = []

    def look(self, m, f, width, tick):
        m.set_dead(self.eyes.dead(f))
        if not m.own:  # the bar on screen is of whatever unit is selected, so Dota's own number is better
            self.health(m, *self.meter.update(width))
        if tick % 5 == 0:
            m.set_towers(self.eyes.towers(f))
            if not (self.feed_live and self.fed.has_map):
                m.set_positions(self.eyes.map_heroes(f, [h for h in m.heroes if h and not m.is_dead(h)]))
        if tick % 60 == 0 and width and not m.own:
            items = self.eyes.inventory(f)
            if items and items != m.items:
                step("EYES", "items: " + ", ".join(map(self.kb.item_name, items)))
            m.items = items or m.items
        if m.ready():
            self.note(m, time.monotonic())
        if m.triggers:
            self.wake.set()

    def health(self, m, pct, drop):
        m.health = pct
        if drop > 0.3 and m.health_drop <= 0.3:
            m.event(f"You lost {drop:.0%} health in two seconds and have {pct:.0%} left")
        m.health_drop = drop

    def finish(self):
        m, self.in_match, self.frame = self.match, False, None
        self.match, self.meter = Match(self.kb), HealthMeter()
        self.match.me_override, self.match.position_override = self.hero, self.position
        self.now, self.recap, self.quiet, self.recapped = None, None, False, 0.0
        self.hero_told = self.hero_logged = self.role = self.role_new = None
        self.grades.finish(m, self.fed)
        self.eyes.map_scale = None
        if m.me and (m.clock() or 0) > 300:
            self.status = "Writing your match review"
            try:
                moments = m.moments()
                step("REVIEW", f"{len(moments)} recorded moments: " + ("; ".join(moments) or "none"))
                self.review = self.brain.review(m)
                self.rec.save("review", {"facts": m.facts(), "answer": self.review})
            except Exception:
                error("the match review failed")
            if self.review is None:
                self.status = "Match over. Not enough was recorded for an honest review"
        self.rec.new_match()

    # ---------- thread 2: numbers and live calls ----------
    def react(self):
        b = self.cfg["brain"]
        read_at = call_at = 0.0
        while not self.stop.is_set():
            m, f = self.match, self.frame
            if f is None or not self.in_match:
                self.stop.wait(0.3)
                continue
            self.review = None
            now = time.monotonic()
            urgent = bool(m.triggers) and m.ready()
            if m.own:
                self.problem = None
            elif not urgent and now - read_at >= b["read_every"]:
                read_at = now
                self.read(m, f, now)
            if not m.ready():
                self.wait_for("Still need " + "; ".join(m.missing()))
                self.stop.wait(0.2)
                continue
            if self.status != "Live":
                self.calling = True  # the first call goes before the first plan
                step("STATE", f"ready: you are {self.kb.name(m.me)} on {m.side}. Coaching starts")
            self.status = "Live"
            now = time.monotonic()
            if m.is_dead(m.me):
                with m.lock:
                    m.triggers = []  # nothing to decide until we are back; the recap covers it
            elif (urgent and self.may_speak(m, now)) or (
                now - call_at >= b["call_every"] and not (m.paused and m.calls) and self.may_speak(m, now)
            ):
                call_at = now
                self.make_call(m, f)
                if m.triggers:
                    continue  # something just happened: answer it at once
            self.wake.wait(0.25)
            self.wake.clear()

    def note(self, m, now):
        """Once a second: update the playbook's view of the match and notice what is worth talking about."""
        if now - self.noted_at < 1:
            return
        self.noted_at = now
        if m.me != self.hero_told:
            self.hero_told, self.hero_at = m.me, now
        with m.lock:
            before, s = self.now, playbook.assess(m, now)
            mana, top = m.read.get("mana"), m.read.get("mana_max")
            m.trail.append(
                {
                    "at": now,
                    "health": m.health_now(),
                    "mana": mana / top if mana is not None and top else None,
                    "close": s.close,
                    "missing": [h for h, _ in s.missing],
                }
            )
            for kind, text in playbook.news(before, s, m):
                if now - self.last_news.get(kind, -99) > 30:  # the same kind of news flickers when icons overlap
                    self.last_news[kind] = now
                    m.event(text)
            self.now = s
        if before is None or (before.position, before.phase, before.state) != (s.position, s.phase, s.state):
            job = playbook.NAMES.get(s.position, "unknown")
            lane = f", {s.lane} lane" if s.laning and s.lane else ", lane not known yet" if s.laning else ""
            step("RULES", f"position {s.position} ({job}{lane}, {s.sure:.0%} sure), stage {s.phase}, we are {s.state}")
            if before is not None and (before.phase, before.state) != (s.phase, s.state) and before.phase != "start":
                self.ask_plan(f"stage {s.phase}, we are {s.state}")
        self.follow_role(m, s, now)
        self.grades.check(m, s, now)
        if m.is_dead(m.me):
            self.calls_at = 0.0  # what we said before dying is over
        if m.is_dead(m.me) or recap.finished_fight(m, now):
            self.after_fight(m, now)
        elif self.recap and now >= self.recap_until:
            self.recap = None

    def follow_role(self, m, s, now):
        """A plan is made for one position and lane. When the player turns out to play another, it is wrong, so it goes
        at once: no plan for a few seconds is better than arguing with the player."""
        role = (s.position, s.lane, s.phase == "start")
        if role == self.role or (self.role and s.phase == "lane" and not s.lane and s.minute < 1):
            self.role_new = None  # the same, or on the way to a lane we will know in a moment
        elif self.role is None:
            self.role = role
        elif not self.role_new or self.role_new[0] != role:
            self.role_new = (role, now)
        elif now - self.role_new[1] >= 3:
            self.role, self.role_new, m.plan, self.calls_at = role, None, None, 0.0
            job, lane = playbook.NAMES.get(s.position, "unknown"), playbook.LANE_WORD.get(s.lane, "unknown")
            step("RULES", f"you are playing {job}, lane {lane}: making a new plan for that")
            self.ask_plan(None)

    def may_speak(self, m, now):
        """Leave the last call on screen long enough to read it, unless the player is in danger."""
        if any("health" in t or "respawned" in t for t in m.triggers):
            return True
        return not m.calls or now - self.calls_at >= self.cfg["brain"].get("min_show", 8)

    def after_fight(self, m, now):
        """Record a finished fight once and hand it to the planning thread. After our death the fight may go on, so the
        record follows it for a few seconds before the model explains it."""
        dead, r = m.is_dead(m.me), self.recap
        last = next((t for t, h, _ in reversed(m.fallen) if h == m.me), 0.0) if dead else recap.finished_fight(m, now)
        if not last:
            return
        if last > self.recapped:
            self.recapped = last
            r = {
                "what": "",
                "lesson": "",
                "next": "",
                "dead": dead,
                "match": m,
                "left": recap.unused(m) if dead else [],
            }
            r["ask_at"] = now + self.cfg["brain"].get("recap_after", 4) if dead else now
            self.recap_until = 0.0 if dead else now + 25
        elif not r or not dead or r["what"] or now - last > 8:
            return
        with m.lock:
            r["story"] = recap.story(m, now, r["left"])
        if r is not self.recap:
            step("RECAP", "; ".join(r["story"]))
        # The record is on screen at once. The model's explanation follows a few seconds later.
        r["facts"], self.recap = recap.short(r["story"]), r

    def read(self, m, f, now):
        width, sheet = self.eyes.hp_width(f), self.eyes.number_sheet(f)
        self.picture("1-numbers-and-hero-name.png", sheet)
        r = self.brain.read(sheet, m.heroes)
        self.problem = None  # the model answers again
        m.set_read(r, now)
        with m.lock:
            m.place_me()
        self.meter.calibrate(width, r["hp"], r["hp_max"])
        name = r.get("name_read")
        if not name:
            who = "no hero name"
        elif not r["hero"]:
            who = f'name "{name}" (not a hero I know)'
        elif r["hero"] not in m.heroes and None not in m.heroes:
            who = f'name "{name}" (ignored: not in this match)'
        else:
            who = f'name "{name}" -> {self.kb.name(r["hero"])}'
        keys = ("clock", "level", "gold", "last_hits", "hp", "hp_max", "mana", "mana_max", "tp")
        numbers = ", ".join(f"{k} {r.get(k)}" for k in keys)
        chosen = self.kb.name(m.me) if m.me else "undecided"
        # This runs every few seconds. The terminal only hears about a different hero; dotaflow.log keeps every line.
        line = f"{who}; you are: {chosen} | {numbers} ({self.brain.ms.get('read', 0) / 1000:.1f} s)"
        step("READ", line, detail=chosen == self.hero_logged)
        self.hero_logged = chosen
        self.rec.save("read", {"answer": r})

    def make_call(self, m, f):
        with m.lock:
            reasons, m.triggers = m.triggers[-3:], []
        f = self.frame if self.frame is not None else f
        s, me = playbook.assess(m, time.monotonic()), m.me
        facts, minimap = m.facts(s), self.eyes.minimap(f)
        self.picture("2-minimap.png", minimap)
        why = "; ".join(reasons) or f"{self.cfg['brain']['call_every']} s passed"
        step("CALL", f"asking for a call because: {why}")
        asked, recent, shown = time.monotonic(), [c["call"] for c in list(m.calls)[-2:]], []

        def early(first):
            """The order is written: show it now, the reason follows."""
            if m.me == me and not self.brain.repeats(first["call"], recent):
                shown.append(time.monotonic() - asked)
                m.calls.append(first | {"at": m.clock()})
                self.calls_at, self.quiet = time.monotonic(), False

        def drop():
            """A routine call gives way to anything that happens. An answer to an event is always finished."""
            return m.me != me or m.is_dead(me) or (not reasons and bool(m.triggers))

        self.calling = bool(reasons) or not m.calls
        try:
            out = self.brain.call(m, minimap, "; ".join(reasons), early, drop, s)
            if m.me != me:
                raise Interrupted
        except Interrupted:
            step("CALL", "dropped, something more important happened")
            return
        finally:
            self.calling = False
            if any("tower fell" in r for r in reasons):
                self.ask_plan("; ".join(reasons))  # after the call, so they don't slow each other down
        took = f"({self.brain.ms.get('call', 0) / 1000:.1f} s)"
        if shown:
            took = f"(shown after {shown[0]:.1f} s, complete after {self.brain.ms.get('call', 0) / 1000:.1f} s)"
        if out and out["action"] == "keep":
            self.quiet = True
            step("CALL", f"nothing new to say, the plan stays on screen {took}")
            self.rec.save("call", {"facts": facts, "trigger": reasons, "answer": out, "shown": False})
            return
        fresh = out and not self.brain.repeats(out["call"], recent)
        if shown and (fresh or not out):
            m.calls.pop()  # replaced by the complete answer, or taken back because it broke a rule
        if fresh:
            m.calls.append(out | {"at": m.clock()})
            self.calls_at, self.quiet = time.monotonic(), False
            self.grades.add(m, s, out, time.monotonic())
            step("CALL", f"[{out['action']}] {out['danger'].upper()}: {out['call']} | why: {out['why']} {took}")
        else:
            step("CALL", (f"not shown, same as before: {out['call']}" if out else "no usable answer") + f" {took}")
        self.rec.save("call", {"facts": facts, "trigger": reasons, "answer": out, "shown": bool(fresh)}, f)

    def picture(self, name, img):
        """Keep the newest pictures the model was given, so a person can see what it saw."""
        if self.cfg.get("debug", {}).get("pictures"):
            DEBUG.mkdir(exist_ok=True)
            cv2.imwrite(str(DEBUG / name), img)

    # ---------- thread 3: strategy ----------
    def ask_plan(self, reason=None):
        self.plan_reason = reason
        self.plan_now.set()

    def think(self):
        planned_at, owner, dropped = -1e9, None, False
        while not self.stop.is_set():
            m, f = self.match, self.frame
            if f is None or not self.in_match or not m.ready() or self.calling or self.status != "Live":
                self.stop.wait(0.1)
                continue
            if (r := self.recap) and not r["what"] and r["match"] is m:
                if time.monotonic() < r["ask_at"]:
                    self.stop.wait(0.1)
                else:
                    self.explain(m, r)  # before any plan: the player is dead and has time to read now
                continue
            age, who = time.monotonic() - planned_at, (m, m.me, self.role)
            if not self.role:
                self.stop.wait(0.1)
                continue
            due = (
                owner != who  # a new match, or another hero, position or lane than we thought
                or (age >= self.cfg["brain"]["plan_every"] and not m.paused)
                or (self.plan_now.is_set() and age > 20)
            )
            if due:
                reason, self.plan_reason = self.plan_reason, None
                self.plan_now.clear()
                s = playbook.assess(m, time.monotonic())
                facts = m.facts(s)
                why = reason or ("first plan" if owner != who else "it is time")
                step("PLAN", f"asking for a strategy because: {why}")

                # They share the graphics card, so a plan makes way for an event. Only once in a row: a long fight
                # must not leave the player without a plan.
                def give_way(once=not dropped, who=who, m=m):
                    return who != (m, m.me, self.role) or (
                        once and (self.calling or bool(self.recap and not self.recap["what"]))
                    )

                try:
                    out, dropped = self.brain.strategy(m, self.eyes.minimap(f), reason, give_way, s), False
                    if who != (m, m.me, self.role):
                        raise Interrupted
                except Interrupted:
                    changed = who != (m, m.me, self.role)
                    step(
                        "PLAN",
                        "dropped: it was for another hero or lane"
                        if changed
                        else "paused: answering what just happened first",
                    )
                    dropped, self.plan_reason = True, self.plan_reason or reason
                    continue
                planned_at, owner = time.monotonic(), who
                took = f"({self.brain.ms.get('plan', 0) / 1000:.1f} s)"
                if out:
                    m.plan = out
                    step("PLAN", f"{out['headline']} | job: {out['my_job']} | to win: {out['win_condition']} {took}")
                else:
                    step("PLAN", f"no usable answer {took}")
                self.rec.save("plan", {"facts": facts, "trigger": reason, "answer": out}, f)
            self.stop.wait(0.3)

    def explain(self, m, r):
        """Ask the model what the fight shows. Dropped as soon as the player is back, or a newer fight replaced it."""
        was_dead = r["dead"]

        def stale():
            return self.recap is not r or (was_dead and not m.is_dead(m.me))

        try:
            out = self.brain.recap(m, r["story"], None, stale)
        except Interrupted:
            step("RECAP", "dropped: you are back")
            return
        took = f"({self.brain.ms.get('recap', 0) / 1000:.1f} s)"
        step(
            "RECAP",
            f"{out['what']} | next time: {out['lesson']} | now: {out['next']} {took}"
            if out
            else f"no usable answer {took}",
        )
        self.rec.save("recap", {"story": r["story"], "answer": out})
        r |= out or {"what": r["facts"]}

    # ---------- for the overlay ----------
    def set_position(self, p):
        """Ctrl+Alt+1 to 5: the player says which position they play."""
        self.position = self.match.position_override = p
        self.role = self.role_new = self.match.plan = None  # the old plan was for another position
        step("STATE", f"you said you play position {p}, {playbook.NAMES[p]}")
        self.ask_plan("the player corrected their position")

    def soon(self, m, c):
        if c is None:
            return []
        s = self.now
        return [(n, t) for n, t in m.kb.upcoming(c, 100) if not s or playbook.relevant(n, s)][:3]

    def next_hero(self):
        """Ctrl+Alt+N: the player says we picked the wrong hero."""
        before = self.match.me
        hero = self.match.next_hero()
        if not hero:
            step("STATE", "no heroes recognised yet to choose from")
            return
        if hero == before:
            step("STATE", f"still {self.kb.name(hero)}: Dota itself says so, or no other hero is recognised yet")
            return
        step("STATE", f"you said you are {self.kb.name(hero)}")
        self.hero_told = self.hero_logged = hero
        self.role = self.role_new = None
        self.hero_at, self.recap, self.calls_at = time.monotonic(), None, 0.0
        self.ask_plan("the player corrected their hero")

    def names(self, heroes):
        return tuple(self.kb.name(h) for h in heroes)

    def rate(self, good):
        calls = self.match.calls
        if calls:
            self.rec.save("rating", {"good": good, "call": calls[-1]["call"]})

    def view(self):
        m, s = self.match, self.now
        c = m.clock()
        dead = m.is_dead(m.me)
        age = time.monotonic() - self.calls_at if self.calls_at else 999
        r = self.recap
        if r and r["dead"] and not dead:
            r = None  # back alive: gone at once, even before the other thread notices
        # After "nothing new" the last call stays only until it has been read, then the job from the plan takes over.
        old = dead or not self.calls_at or (self.quiet and age > self.cfg["brain"].get("min_show", 8))
        return {
            "status": self.status,
            "live": self.in_match and m.ready(),
            "clock": mmss(c) if c is not None else "",
            "numbers": m.numbers() if m.ready() else "",
            "call": m.calls[-1] if m.calls and not old else None,
            "call_age": age,
            "dead": dead,
            "back_in": m.own.respawn if dead and m.own else None,
            "recap": {k: r[k] for k in ("facts", "what", "lesson", "next", "dead")} if r else None,
            "position": playbook.NAMES.get(s.position, "") if s else "",
            "sure": not s or s.sure > 0.6,
            "plan": m.plan,
            "gold": m.read.get("gold"),
            "soon": self.soon(m, c),
            "review": self.review,
            "history": [
                (mmss(x["at"]) if x["at"] is not None else "", x["call"])
                for x in (list(m.calls) if old else list(m.calls)[:-1])
            ],
            "you": self.kb.name(m.me) if m.me else "",
            "known": sum(map(bool, m.heroes)),
            "problem": self.problem,
            "exact": m.own is not None and not m.everyone,  # in a replay, whom to coach is still a guess
            "new_hero": time.monotonic() - self.hero_at < 45,
            "words": (self.names(m.team()), self.names(m.team(False)), self.item_names),  # to colour them
            "ms": dict(self.brain.ms),
            "look_ms": self.look_ms,
        }
