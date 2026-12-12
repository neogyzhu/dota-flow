"""The whole loop, with a fake model and fake screen."""

import time

from dotaflow.coach import Coach
from dotaflow.overlay import render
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

    def call(self, m, scene, minimap, trigger=None):
        self.n += 1
        self.triggers.append(trigger)
        return CALL | {"call": f"Call number {self.n} " + "xyz"[self.n % 3] * 20}

    def strategy(self, m, minimap, trigger=None):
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
        assert "Match review" in render(coach.view(), False, 10)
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
        assert "Still need your hero" in render(coach.view(), False, 10)
        coach.next_hero()
        assert wait(lambda: coach.view()["live"] and coach.view()["call"])
        assert coach.view()["you"] == "Axe"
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
        assert "react: TimeoutError" in render(coach.view(), False, 10)
    finally:
        coach.stop.set()


def test_history_shows_the_newest_first_and_can_be_off():
    text = render(BASE, False, 10, 2)
    assert text.index("Smoke with Tidehunter") < text.index("Heal at the base") and "12:58" not in text
    assert "Earlier calls" not in render(BASE, False, 10, 0) and "Earlier calls" not in render(BASE, True, 10, 6)


def test_overlay_text():
    full, compact = render(BASE, False, 10), render(BASE, True, 10)
    assert CALL["call"] in full and CALL["call"] in compact
    assert PLAN["win_condition"] in full.replace("&#x27;", "'") and "How we win" not in compact
    assert "buy now" in render(BASE | {"gold": 5000}, False, 10) and "1133 gold to go" in full
    assert CALL["call"] not in render(BASE | {"call_age": 99}, False, 10)  # old advice disappears
    evil = render(BASE | {"call": CALL | {"call": "<img src=x>"}}, False, 10)
    assert "<img" not in evil
