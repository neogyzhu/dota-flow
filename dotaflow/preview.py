"""Overlay states rendered to one picture, so design changes can be looked at without a match."""

from types import SimpleNamespace

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QImage, QPainter
from PySide6.QtWidgets import QApplication

from .overlay import Overlay

PLAN = {
    "win_condition": "Faceless Void catches Sven in Chronosphere after 25 minutes, so we need his items before the big fights.",
    "focus": "farm the safe side",
    "headline": "Farm the bottom side until Black King Bar",
    "my_job": "Push the bottom wave, then take the camps next to it",
    "where": "Bottom lane and our jungle: their heroes show top",
    "avoid": "The top side while Lion and Dragon Knight are missing",
    "fight_when": "Only near our towers with Tidehunter next to you. Leave fights on the top side.",
    "respect": "Sven",
    "respect_why": "He kills you in one stun if you show first",
    "next_item": "Black King Bar",
    "item_cost": 4050,
    "item_why": "Lion and Dragon Knight both stop your damage",
}
CALL = {
    "action": "skip_fight",
    "call": "Leave the top fight, push the bottom wave",
    "why": "Four of them are there and you arrive in 25 seconds",
    "danger": "low",
}
RECAP = {
    "facts": "We lost 3, they lost 1. 2 of us against 4 they showed. Not used: Chronosphere, Black King Bar",
    "what": "You were two against four, with Chronosphere unused",
    "lesson": "Wait for Tidehunter before you walk past the river",
    "next": "Farm the camps near our base, they push top",
    "dead": True,
}
BASE = {
    "status": "Live", "live": True, "clock": "14:16", "numbers": "5 v 3 alive", "call": CALL, "call_age": 3, "plan": PLAN,
    "gold": 2917, "soon": [("siege creep wave", 44), ("Tormentor spawns", 44), ("power rune", 104)], "review": None, "ms": {}, "look_ms": 0,
    "you": "Faceless Void", "known": 10, "problem": None, "exact": True, "new_hero": False, "dead": False, "back_in": None, "recap": None, "position": "carry", "sure": True,
    "words": (("Faceless Void", "Viper", "Necrophos", "Tidehunter", "Witch Doctor"), ("Sven", "Lion", "Dragon Knight"), ("Black King Bar",)),
    "history": [("11:02", "Back off: Sven and Lion are missing"), ("11:40", "Farm the triangle until the siege wave"),
                ("12:15", "Ward the top Roshan entrance with Witch Doctor"), ("12:58", "Push top so they have to answer it"),
                ("13:20", "Heal at the base before the next wave"), ("13:49", "Smoke with Tidehunter and catch Lion mid")],
}  # fmt: skip
REVIEW = {
    "summary": "You farmed well but died three times alone between 18 and 27 minutes, which gave them Roshan.",
    "mistakes": [
        {"when": "18:20", "what": "Died pushing top with four enemies missing.", "instead": "Stop at the river when three are missing."},
        {"when": "23:05", "what": "Held 3,800 gold for four minutes.", "instead": "Buy Black King Bar before the Roshan fight."},
        {"when": "27:40", "what": "Won a fight and went back to the jungle.", "instead": "Take the open tower first."},
    ],
    "goal": "No deaths on the enemy side of the river while three or more enemies are missing.",
}  # fmt: skip


def render_shot(cfg, background=None):
    app = QApplication.instance() or QApplication([])
    coach = SimpleNamespace(source=SimpleNamespace(rect=None), mask=None)
    scrolled = BASE | {"call": CALL | {"danger": "medium"}}
    states = [
        (BASE, True),
        (scrolled, True),
        (BASE | {"exact": False, "new_hero": True}, True),
        (BASE | {"call": None, "call_age": 999}, True),
        (BASE | {"call": None, "dead": True, "back_in": 38, "recap": RECAP}, True),
        (
            BASE | {"call": CALL | {"danger": "high", "call": "Back off: three missing, no buyback"}, "call_age": 30},
            True,
        ),
        (
            BASE
            | {
                "live": False,
                "problem": "read: ReadTimeout",
                "status": "Still need your hero (no hero name read yet). Click your hero, or press Ctrl+Alt+N",
            },
            False,
        ),
        (BASE | {"review": REVIEW}, False),
    ]
    canvas = QImage(1920, 1080, QImage.Format.Format_RGB32)
    canvas.fill(QColor("#e8edf2"))
    p = QPainter(canvas)
    if background:
        p.drawImage(canvas.rect(), QImage(background))
    x = 1920 - cfg["overlay"]["width"] - cfg["overlay"]["margin_right"]
    y = cfg["overlay"]["margin_top"]
    for view, small in states:
        o = Overlay(coach, cfg, preview=True)
        o.small = small
        o.setAttribute(Qt.WidgetAttribute.WA_DontShowOnScreen)
        o.show_view(view)
        if view is scrolled:
            o.ticker.jump(4)
        o.show()
        app.processEvents()
        if y + o.height() > 780:  # next column
            x, y = x - cfg["overlay"]["width"] - 20, cfg["overlay"]["margin_top"]
        p.drawPixmap(x, y, o.grab())
        y += o.height() + 16
    p.end()
    canvas.save("overlay.png")
    print("wrote overlay.png")
