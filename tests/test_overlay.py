"""The small panel as a real window, drawn without a screen."""

import os
import time
from types import SimpleNamespace

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from PySide6.QtWidgets import QApplication  # noqa: E402

from dotaflow.overlay import GOLD, OURS, PLACE, THEIRS, Overlay, paint  # noqa: E402
from dotaflow.preview import BASE, CALL, PLAN  # noqa: E402

CFG = {
    "overlay": {
        "width": 540,
        "opacity": 0.8,
        "margin_top": 70,
        "margin_right": 12,
        "font_size": 10,
        "lines": 2,
        "scroll_seconds": 1,
    }
}


@pytest.fixture
def panel():
    app = QApplication.instance() or QApplication([])
    o = Overlay(SimpleNamespace(source=SimpleNamespace(rect=None), mask=None), CFG, preview=True)
    o.show_view(BASE)
    o.show()
    app.processEvents()
    yield o
    o.close()


def test_lines_scroll_round_while_plan_and_call_stay(panel):
    t = panel.ticker
    fixed = panel.plan_line.text(), panel.now_line.text(), panel.plan_line.pos(), panel.now_line.pos()
    assert t.moves() and t.offset == 0 and panel.height() < 110
    t.tick()
    assert t.offset == 0  # holds still first
    t.moved_at = time.monotonic() - 1.2
    t.tick()
    assert 0 < t.offset < t.tops[1]  # gliding
    for _ in range(len(t.tops)):
        t.moved_at -= 9
        t.tick()
    assert t.line == 0  # went all the way round
    assert fixed == (panel.plan_line.text(), panel.now_line.text(), panel.plan_line.pos(), panel.now_line.pos())


def test_a_new_call_starts_from_the_top_but_a_ticking_timer_does_not(panel):
    panel.ticker.jump(3)
    panel.show_view(BASE | {"soon": [("power rune", 12)]})
    assert panel.ticker.line == 3
    panel.show_view(BASE | {"call": CALL | {"call": "Back off to the river"}})
    assert panel.ticker.line == 0


def test_long_lines_stay_on_one_line_and_are_shown_in_full_below(panel):
    height, long = (
        panel.height(),
        "Fight around Chronosphere with Faceless Void and Tidehunter before their carry is ready",
    )
    panel.show_view(BASE | {"plan": PLAN | {"headline": long}})
    assert "…" in panel.plan_line.text() and long in panel.ticker.doc.toPlainText() and panel.height() == height


def test_drawing_is_fast_enough_for_the_qt_thread(panel):
    start = time.perf_counter()
    for i in range(50):
        panel.show_view(BASE | {"soon": [("power rune", i)]})
    assert (time.perf_counter() - start) / 50 < 0.005


def test_full_panel_can_be_switched_on(panel):
    panel.on_hotkey("compact")
    panel.show_view(BASE)
    assert panel.label.isVisible() and not panel.ticker.isVisible() and panel.height() > 250


def test_colours_mark_teams_items_and_objectives():
    text = paint("Viper hits mid tower at 15:00, Sven has Black King Bar and 3,800 gold <b>", BASE)
    for word, color in (
        ("Viper", OURS),
        ("Sven", THEIRS),
        ("Black King Bar", GOLD),
        ("3,800 gold", GOLD),
        ("mid tower", PLACE),
        ("15:00", PLACE),
    ):
        assert f'color:{color}">{word}</span>' in text, word
    assert "<b>" not in text  # the model can't write markup
    assert paint("Roshan now", {"words": ((), (), ())}).count("span") == 2
