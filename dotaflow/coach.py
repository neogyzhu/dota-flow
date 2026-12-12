"""Runs the coach: one thread watches, one reacts, one plans. The overlay only reads `view()`."""

import logging
import threading
import time

import cv2

from .eyes import Eyes, HealthMeter, to1080
from .state import Match, mmss

log = logging.getLogger("dotaflow")


class Coach:
    def __init__(self, cfg, kb, source, brain, recorder):
        self.cfg, self.kb, self.source, self.brain, self.rec = cfg, kb, source, brain, recorder
        self.eyes = Eyes(kb)
        self.match = Match(kb)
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
        self.look_ms = 0

    def start(self):
        for fn in (self.watch, self.react, self.think):
            threading.Thread(target=self._guard, args=(fn,), daemon=True, name=fn.__name__).start()

    def _guard(self, fn):
        while not self.stop.is_set():
            try:
                return fn()
            except Exception:  # one bad frame or a model hiccup must not end the session
                log.exception("%s failed, restarting it", fn.__name__)
                self.stop.wait(2)

    # ---------- thread 1: eyes ----------
    def watch(self):
        cv2.setNumThreads(2)  # leave the processor to the game
        period = 1 / max(1, self.cfg["eyes"]["fps"])
        tick, lost, candidate = 0, None, None
        while not self.stop.wait(0.001):
            t = time.monotonic()
            raw = self.source.grab()
            if raw is None:
                if getattr(self.source, "done", False):
                    self.finish()
                    self.status = "Recording finished"
                    return
                self.status = "Waiting for Dota to be the active window"
                self.stop.wait(0.5)
                continue
            f = to1080(raw).copy()
            if self.mask:
                x, y, w, h = self.mask
                f[max(0, y) : y + h, max(0, x) : x + w] = 40
            width = self.eyes.hp_width(f)
            m = self.match

            if tick % 10 == 0 and not all(m.heroes):
                names = self.eyes.heroes(f) if width else [None] * 10
                # The same answer twice in a row before we believe a portrait.
                if candidate:
                    sure = [a if a == b else None for a, b in zip(names, candidate)]
                    if sum(map(bool, sure)) >= 2:
                        with m.lock:
                            m.heroes = [old or new for old, new in zip(m.heroes, sure)]
                candidate = names

            if any(m.heroes) and (width or any(self.eyes.dead(f))):
                self.in_match, lost = True, None
                self.frame = f
                self.look(m, f, width, tick)
            elif self.in_match:
                lost = lost or t
                if t - lost > 25:  # the HUD is gone while Dota is in front: the match ended
                    self.finish()
                    candidate = None
            else:
                self.status = "Waiting for a match"
            tick += 1
            self.look_ms = round((time.monotonic() - t) * 1000)
            # Never use more than about half of one core, even on a slow machine.
            self.stop.wait(max(period - (time.monotonic() - t), (time.monotonic() - t) * 0.9))

    def look(self, m, f, width, tick):
        m.set_dead(self.eyes.dead(f))
        m.health, drop = self.meter.update(width)
        if drop > 0.3 and m.health_drop <= 0.3:
            m.event(f"You lost {drop:.0%} health in two seconds")
        m.health_drop = drop
        if tick % 5 == 0:
            m.set_towers(self.eyes.towers(f))
            m.set_positions(self.eyes.map_heroes(f, [h for h in m.heroes if h and not m.is_dead(h)]))
        if tick % 60 == 0 and width:
            m.items = self.eyes.inventory(f) or m.items
        if m.triggers:
            self.wake.set()

    def finish(self):
        m, self.in_match, self.frame = self.match, False, None
        self.match, self.meter = Match(self.kb), HealthMeter()
        self.eyes.map_scale = None
        if m.me and (m.clock() or 0) > 300:
            self.status = "Writing your match review"
            try:
                self.review = self.brain.review(m)
                self.rec.save("review", {"facts": m.facts(), "answer": self.review})
            except Exception:
                log.exception("review failed")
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
            if not urgent and now - read_at >= b["read_every"]:
                read_at = now
                width = self.eyes.hp_width(f)
                r = self.brain.read(self.eyes.number_sheet(f), m.heroes)
                m.set_read(r, now)
                self.meter.calibrate(width, r["hp"], r["hp_max"])
                self.rec.save("read", {"answer": r})
            if not m.ready():
                self.status = "Finding out which hero you play" if m.heroes.count(None) < 10 else "Reading the draft"
                self.stop.wait(0.2)
                continue
            self.status = "Live"
            now = time.monotonic()
            if urgent or now - call_at >= b["call_every"]:
                call_at = now
                with m.lock:
                    reasons, m.triggers = m.triggers[-3:], []
                if any("tower" in r or "died" in r for r in reasons):
                    self.ask_plan("; ".join(reasons))
                f = self.frame if self.frame is not None else f
                facts = m.facts()
                out = self.brain.call(m, self.eyes.scene(f), self.eyes.minimap(f), "; ".join(reasons))
                fresh = out and not self.brain.repeats(out["call"], [c["call"] for c in list(m.calls)[-2:]])
                if fresh:
                    m.calls.append(out | {"at": m.clock(), "id": time.monotonic()})
                if out:
                    self.calls_at = time.monotonic()
                self.rec.save("call", {"facts": facts, "trigger": reasons, "answer": out, "shown": bool(fresh)}, f)
            self.wake.wait(0.25)
            self.wake.clear()

    # ---------- thread 3: strategy ----------
    def ask_plan(self, reason=None):
        self.plan_reason = reason
        self.plan_now.set()

    def think(self):
        planned_at, owner = 0.0, None
        while not self.stop.is_set():
            m, f = self.match, self.frame
            if f is None or not self.in_match or not m.ready():
                self.stop.wait(0.3)
                continue
            age = time.monotonic() - planned_at
            due = owner is not m or age >= self.cfg["brain"]["plan_every"] or (self.plan_now.is_set() and age > 20)
            if due:
                reason, self.plan_reason = self.plan_reason, None
                self.plan_now.clear()
                facts = m.facts()
                out = self.brain.strategy(m, self.eyes.minimap(f), reason)
                planned_at, owner = time.monotonic(), m
                if out:
                    m.plan = out
                self.rec.save("plan", {"facts": facts, "trigger": reason, "answer": out}, f)
            self.stop.wait(0.3)

    # ---------- for the overlay ----------
    def rate(self, good):
        calls = self.match.calls
        if calls:
            self.rec.save("rating", {"good": good, "call": calls[-1]["call"]})

    def view(self):
        m = self.match
        c = m.clock()
        return {
            "status": self.status,
            "live": self.in_match and m.ready(),
            "clock": mmss(c) if c is not None else "",
            "numbers": m.numbers() if m.ready() else "",
            "call": m.calls[-1] if m.calls else None,
            "call_age": time.monotonic() - self.calls_at if self.calls_at else 0,
            "plan": m.plan,
            "gold": m.read.get("gold"),
            "soon": m.kb.upcoming(c, 100)[:3] if c is not None else [],
            "review": self.review,
            "ms": dict(self.brain.ms),
            "look_ms": self.look_ms,
        }
