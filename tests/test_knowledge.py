import json

from dotaflow.config import ASSETS, DATA
from dotaflow.knowledge import TAGS


def lines():
    text = (DATA / "heroes.txt").read_text(encoding="utf-8")
    return [x.split("|") for x in text.splitlines() if x and x[0] != "#"]


def test_hero_notes_are_complete():
    for row in lines():
        assert len(row) == 5 and all(row), row
        assert set(row[2].split()) <= set(TAGS), row
        assert row[1] in ("early", "mid", "late", "any"), row
    assert len({r[0] for r in lines()}) == len(lines())


def test_every_hero_in_the_game_has_notes():
    path = ASSETS / "heroes.json"
    if path.exists():  # after setup; catches new heroes when a patch arrives
        game = {h["name"][14:] for h in json.loads(path.read_text(encoding="utf-8")).values()}
        assert game == {r[0] for r in lines()}


def test_timers(kb):
    soon = dict(kb.upcoming(14 * 60))
    assert soon["Tormentor spawns"] == 60 and soon["power rune"] == 0
    assert "water runes" not in dict(kb.upcoming(350))
    assert dict(kb.upcoming(290))["night falls"] == 10


def test_heroes_from_other_matches_are_caught(kb):
    present = ["axe", "lion", None]
    assert kb.foreign_heroes("Axe kills Lion", present) == []
    assert kb.foreign_heroes("Axe kills Medusa", present) == ["Medusa"]
