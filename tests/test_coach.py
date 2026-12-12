"""The whole loop, with a fake model and fake screen."""

import re
import time

from dotaflow.brain import Interrupted
from dotaflow.coach import Coach
from dotaflow.overlay import render, small
from dotaflow.preview import BASE, CALL, PLAN, REVIEW
from dotaflow.recorder import Recorder

CFG = {"eyes": {"fps": 50}, "brain": {"read_every": 0.1, "call_every": 0.3, "plan_every": 60}}


class FakeBrain:
    ms = {}

    def __init__(self):
        self.triggers, self.n = [], 0

    hero = "axe"

    def read(self, sheet, heroes):
        keys = "score_radiant score_dire kills deaths assists last_hits denies gold level hp hp_max mana mana_max tp"
        return dict.fromkeys(keys.split(), 5) | {
            "clock": "12:00",
            "hero": self.hero,
            "name_read": self.hero,
            "hp": 1000,
            "hp_max": 1000,
        }

    def call(self, m, minimap, trigger=None, early=None, stop=None):
        self.n += 1
        self.triggers.append(trigger)
        return CALL | {"call": f"Call number {self.n} " + "xyz"[self.n % 3] * 20}

    def strategy(self, m, minimap, trigger=None, stop=None):
        return PLAN

    def review(self, m):
        return REVIEW

    repeats = staticmethod(lambda new, recent: False)


class Screen:
    live, rect, done, frame, why = True, None, False, None, "test"

    def grab(self):
        return self.frame


def wait(cond, seconds=15):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_match_from_start_to_review(kb, screen):
    source, brain = Screen(), FakeBrain()
    coach = Coach(CFG, kb, source, brain, Recorder(enabled=False))
    coach.start()
    try:
        assert wait(lambda: "Waiting for Dota" in coach.status)
        source.frame = screen()
        assert wait(lambda: coach.view()["live"] and coach.view()["call"] and coach.view()["plan"])
        source.frame = screen(dead=[6])
        assert wait(lambda: any(t and "Enemy Lion died" in t for t in brain.triggers))
        assert coach.view()["numbers"] == "5 v 4 alive"
        source.done, source.frame = True, None
        assert wait(lambda: coach.review)
        assert "Match review" in render(coach.view(), 10)
        assert coach.status == "Recording finished"
    finally:
        coach.stop.set()


def test_stuck_coach_explains_itself_and_can_be_unstuck(kb, screen):
    source, brain = Screen(), FakeBrain()
    brain.hero = None
    coach = Coach(CFG, kb, source, brain, Recorder(enabled=False))
    source.frame = screen()
    coach.start()
    try:
        assert wait(lambda: "Still need your hero" in coach.status)
        assert "Still need your hero" in render(coach.view(), 10)
        coach.next_hero()
        assert wait(lambda: coach.view()["live"] and coach.view()["call"])
        assert coach.view()["you"] == "Axe"
    finally:
        coach.stop.set()


def test_an_event_interrupts_a_routine_call_and_the_order_shows_early(kb, screen):
    source, asked = Screen(), []

    class Slow(FakeBrain):
        def call(self, m, minimap, trigger=None, early=None, stop=None):
            asked.append(trigger)
            if not trigger:
                assert wait(lambda: stop() or coach.stop.is_set())  # a routine call that would take forever
                raise Interrupted
            assert not stop()
            early({"danger": "high", "call": "Back off now", "why": "", "team": ""})
            assert wait(lambda: coach.view()["call"]["call"] == "Back off now")  # visible while still writing
            return CALL | {"danger": "high", "call": "Back off now"}

    coach = Coach(CFG, kb, source, Slow(), Recorder(enabled=False))
    source.frame = screen()
    coach.start()
    try:
        assert wait(lambda: asked and all(coach.match.heroes))
        source.frame = screen(dead=[6])
        assert wait(lambda: any(t and "Enemy Lion died" in t for t in asked))
        assert wait(lambda: coach.view()["call"] and coach.view()["call"]["why"])  # completed, not doubled
        assert [c["call"] for c in coach.match.calls].count("Back off now") == 1
    finally:
        coach.stop.set()


def test_a_plan_makes_way_for_an_event_once(kb, screen):
    source, log = Screen(), []

    class Busy(FakeBrain):
        def call(self, m, minimap, trigger=None, early=None, stop=None):
            log.append("event" if trigger else "call")
            time.sleep(0.2)
            return super().call(m, minimap, trigger)

        def strategy(self, m, minimap, trigger=None, stop=None):
            log.append("plan")
            if stop and any(m.heroes):
                assert wait(lambda: stop() or coach.stop.is_set())
                raise Interrupted
            return PLAN

    coach = Coach(CFG, kb, source, Busy(), Recorder(enabled=False))
    source.frame = screen()
    coach.start()
    try:
        assert wait(lambda: "plan" in log) and log[0] == "call"  # the first call goes first
        assert coach.match.plan is None
        source.frame = screen(dead=[6])
        assert wait(lambda: coach.match.plan)  # the second try is not interrupted
        assert log.count("plan") == 2
    finally:
        coach.stop.set()


def test_model_errors_are_shown_not_swallowed(kb, screen):
    source, brain = Screen(), FakeBrain()

    def broken(*_):
        raise TimeoutError

    brain.read, source.frame = broken, screen()
    coach = Coach(CFG, kb, source, brain, Recorder(enabled=False))
    coach.start()
    try:
        assert wait(lambda: coach.problem)
        assert "react: TimeoutError" in render(coach.view(), 10)
    finally:
        coach.stop.set()


def test_small_panel_keeps_two_lines_and_scrolls_the_rest():
    plan, now, danger, stale, rows = small(BASE)
    assert (plan, now, danger, stale) == (PLAN["headline"], CALL["call"], "low", False)
    assert rows.index("Why") < rows.index("Team") < rows.index("Your job") < rows.index("Earlier 13:49")
    assert rows.index("13:49") < rows.index("13:20") and "11:02" not in rows  # newest first, only the last few
    assert "Earlier" not in small(BASE, 0)[4]
    assert "Wrong hero" not in rows and "Wrong hero" in small(BASE | {"exact": False})[4]
    assert small(BASE | {"call_age": 30})[3] and small(BASE | {"call_age": 99})[1] == "Reading the game"
    assert small(BASE | {"plan": None, "call": None})[0] == "Working out how this line-up wins"


def test_full_panel_text():
    full = re.sub("<[^>]+>", "", render(BASE, 10))
    assert CALL["call"] in full and PLAN["win_condition"] in full.replace("&#x27;", "'")
    assert "buy now" in render(BASE | {"gold": 5000}, 10) and "1133 gold to go" in full
    assert CALL["call"] not in render(BASE | {"call_age": 99}, 10)  # old advice disappears
    evil = BASE | {"call": CALL | {"call": "<img src=x>", "why": "<img src=x>"}}
    assert "<img" not in render(evil, 10) and "<img" not in small(evil)[4]
