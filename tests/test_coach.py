"""The whole loop, with a fake model and fake screen."""

import re
import time

from dotaflow import playbook
from dotaflow.brain import Interrupted
from dotaflow.coach import Coach
from dotaflow.overlay import render, small, small_recap
from dotaflow.preview import BASE, CALL, PLAN, RECAP, REVIEW
from dotaflow.recorder import Recorder

CFG = {
    "eyes": {"fps": 50},
    "brain": {"read_every": 0.1, "call_every": 0.3, "plan_every": 60, "min_show": 0, "recap_after": 0.3},
}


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

    def call(self, m, minimap, trigger=None, early=None, stop=None, s=None):
        self.n += 1
        self.triggers.append(trigger)
        return CALL | {"call": f"Call number {self.n} " + "xyz"[self.n % 3] * 20}

    def strategy(self, m, minimap, trigger=None, stop=None, s=None):
        return PLAN

    def recap(self, m, story, s=None, stop=None):
        self.story = story
        return {k: RECAP[k] for k in ("what", "lesson", "next")}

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


def test_the_hero_is_named_once_not_after_every_reading(kb, screen, monkeypatch):
    said, source = [], Screen()
    monkeypatch.setattr("dotaflow.coach.step", lambda src, text, detail=False, **_: said.append((src, text, detail)))
    coach = Coach(CFG, kb, source, FakeBrain(), Recorder(enabled=False))
    source.frame = screen()
    coach.start()
    try:
        assert wait(lambda: sum(src == "READ" for src, *_ in said) >= 5)
        assert sum(src == "READ" and not detail for src, _, detail in said) == 1
    finally:
        coach.stop.set()


def test_advice_for_the_wrong_hero_is_dropped_after_a_correction(kb, screen):
    source, planned = Screen(), []

    class Slow(FakeBrain):
        def strategy(self, m, minimap, trigger=None, stop=None, s=None):
            me = m.me
            planned.append(me)
            if len(planned) == 1:
                coach.next_hero()
                assert stop()
            return PLAN | {"headline": f"Plan for {me}"}  # finished just before it could be stopped

    coach = Coach(CFG, kb, source, Slow(), Recorder(enabled=False))
    source.frame = screen()
    coach.start()
    try:
        assert wait(lambda: coach.match.plan)
        assert len(planned) == 2 and planned[0] != planned[1] == coach.match.me
        assert coach.match.plan["headline"] == f"Plan for {planned[1]}" and coach.view()["new_hero"]
    finally:
        coach.stop.set()


def test_a_plan_for_the_wrong_lane_disappears(kb):
    coach = Coach(CFG, kb, Screen(), FakeBrain(), Recorder(enabled=False))
    m = coach.match
    s = playbook.Situation(position=2, lane="mid", minute=1.0)
    coach.follow_role(m, s, 0.0)
    m.plan = PLAN
    s.position, s.lane = 1, "top"
    coach.follow_role(m, s, 1.0)
    assert m.plan and coach.role[1] == "mid"  # one odd look changes nothing
    coach.follow_role(m, s, 4.5)
    assert m.plan is None and coach.role[:2] == (1, "top") and coach.plan_now.is_set()


def test_an_event_interrupts_a_routine_call_and_the_order_shows_early(kb, screen):
    source, asked = Screen(), []

    class Slow(FakeBrain):
        def call(self, m, minimap, trigger=None, early=None, stop=None, s=None):
            asked.append(trigger)
            if not trigger:
                assert wait(lambda: stop() or coach.stop.is_set())  # a routine call that would take forever
                raise Interrupted
            assert not stop()
            early({"action": "play_safe", "danger": "high", "call": "Back off now", "why": ""})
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
        def call(self, m, minimap, trigger=None, early=None, stop=None, s=None):
            log.append("event" if trigger else "call")
            time.sleep(0.2)
            return super().call(m, minimap, trigger)

        def strategy(self, m, minimap, trigger=None, stop=None, s=None):
            log.append("plan")
            if log.count("plan") == 1:
                assert wait(lambda: stop() or coach.stop.is_set())
                raise Interrupted
            coach.calling = True  # another event: this time the plan is finished first
            assert not stop()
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


def test_dying_shows_a_recap_until_we_are_back(kb, screen):
    source, brain = Screen(), FakeBrain()
    coach = Coach(CFG, kb, source, brain, Recorder(enabled=False))
    source.frame = screen()
    coach.start()
    try:
        assert wait(lambda: coach.view()["call"] and all(coach.match.heroes))
        source.frame = screen(dead=[0, 1])
        assert wait(lambda: (coach.view()["recap"] or {}).get("lesson") == RECAP["lesson"])
        v = coach.view()
        assert v["dead"] and v["call"] is None and "RESULT we lost 2, they lost 0" in brain.story
        assert small_recap(v)[0] == ("Fight", RECAP["what"])
        asked = brain.n
        time.sleep(0.6)
        assert brain.n == asked  # no orders to a dead player
        source.frame = screen(dead=[1])
        assert wait(lambda: not coach.view()["dead"])
        v = coach.view()
        assert v["recap"] is None and (v["call"] is None or v["call_age"] < 2)  # nothing old comes back
        assert wait(lambda: brain.n > asked)  # and coaching goes on
    finally:
        coach.stop.set()


def test_nothing_new_brings_back_the_job_from_the_plan(kb):
    coach = Coach(CFG, kb, Screen(), FakeBrain(), Recorder(enabled=False))
    coach.match.calls.append(CALL | {"at": 800})
    coach.calls_at, coach.quiet = time.monotonic() - 1, True
    coach.in_match, coach.match.plan = True, PLAN
    v = coach.view()
    assert v["call"] is None and v["history"][-1][1] == CALL["call"]
    assert small(BASE | {"call": None})[1] == ("Now", PLAN["my_job"])


def test_a_call_stays_long_enough_to_read_unless_there_is_danger(kb):
    coach = Coach(CFG | {"brain": CFG["brain"] | {"min_show": 8}}, kb, Screen(), FakeBrain(), Recorder(enabled=False))
    m, now = coach.match, time.monotonic()
    m.calls.append(CALL)
    coach.calls_at = now - 3
    assert not coach.may_speak(m, now) and coach.may_speak(m, now + 6)
    m.triggers = ["You lost 40% health in two seconds and have 30% left"]
    assert coach.may_speak(m, now)


def test_small_panel_keeps_two_lines_and_scrolls_the_rest():
    plan, now, danger, stale, rows = small(BASE)
    assert (plan, now, danger, stale) == (("Plan", PLAN["headline"]), ("Now", CALL["call"]), "low", False)
    assert rows.index("Why") < rows.index("Your job") < rows.index("Avoid") < rows.index("Earlier 13:49")
    assert rows.index("13:49") < rows.index("13:20") and "11:02" not in rows  # newest first, only the last few
    assert "Earlier" not in small(BASE, 0)[4]
    asks = "Click your hero"
    assert asks in small(BASE | {"exact": False, "new_hero": True})[4]
    assert asks not in small(BASE | {"exact": False})[4] and asks not in small(BASE | {"new_hero": True})[4]
    assert (
        small(BASE | {"call_age": 30})[3] and small(BASE | {"call_age": 99, "plan": None})[1][1] == "Reading the game"
    )
    assert small(BASE | {"plan": None, "call": None})[0][1] == "Working out the plan"


def test_full_panel_text():
    full = re.sub("<[^>]+>", "", render(BASE, 10))
    assert CALL["call"] in full and PLAN["win_condition"] in full.replace("&#x27;", "'")
    assert "buy now" in render(BASE | {"gold": 5000}, 10) and "1133 gold to go" in full
    assert CALL["call"] not in render(BASE | {"call_age": 99}, 10)  # old advice disappears
    evil = BASE | {"call": CALL | {"call": "<img src=x>", "why": "<img src=x>"}}
    assert "<img" not in render(evil, 10) and "<img" not in small(evil)[4]
