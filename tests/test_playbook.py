"""The rules around the model: positions, what is allowed when, and what may not be said."""

import json
import time
from collections import Counter

import pytest
from conftest import DIRE, RADIANT

from dotaflow import evaluate, learn, playbook, recap
from dotaflow.config import DATA
from dotaflow.eyes import PLACES, TOWERS
from dotaflow.state import Match

# Who plays what in this made-up world: axe 3, luna 1, lich 5, zuus 2, tiny 4. Counts as in benchmarks.json.
TABLE = {"axe": 2, "luna": 0, "lich": 4, "zuus": 1, "tiny": 3, "sven": 0, "lion": 4, "viper": 2, "puck": 1, "bane": 3}


@pytest.fixture
def m(kb, monkeypatch):
    usual = {str(kb.heroes[h]["id"]): [50 if i == p else 2 for i in range(5)] for h, p in TABLE.items()}
    monkeypatch.setitem(playbook.NUMBERS, "hero_positions", usual)
    m = Match(kb)
    m.heroes, m.me_override, m.icons_work = RADIANT + DIRE, "luna", True
    m.towers_known = True
    return m


def at(m, minute, now=None, **places):
    now = time.monotonic() if now is None else now
    m._clock = (minute * 60, now)
    for h, place in places.items():
        place, ago = place if isinstance(place, tuple) and isinstance(place[0], str) else (place, 0)
        m.seen[h] = (*(PLACES[place] if isinstance(place, str) else place), now - ago)
    return playbook.assess(m, now)


LANING = {"luna": "Radiant bot T1", "lich": "Radiant bot T1", "zuus": "Radiant mid T1", "axe": "Dire top T1",
          "tiny": "Dire top T1", "sven": "Dire top T1", "lion": "Dire top T1", "puck": "Dire mid T1",
          "viper": "bottom lane", "bane": "bottom lane"}  # fmt: skip


def test_positions_come_from_the_heroes(m):
    s = at(m, 2)
    assert {h: p for h, (p, _) in s.team.items()} == {"luna": 1, "zuus": 2, "axe": 3, "tiny": 4, "lich": 5}
    assert s.lane == "bot" and s.enemies["sven"][0] == 1


def test_lanes_correct_an_unusual_pick(m):
    # Luna goes mid and Zeus to the safe lane.
    m.lane_seen = {"luna": Counter(mid=60), "zuus": Counter(bot=60), "lich": Counter(bot=60)}
    s = at(m, 5)
    assert s.position == 2 and s.team["zuus"][0] == 1


def test_last_hits_tell_core_from_support_when_starting_late(m, monkeypatch):
    unclear = {str(h["id"]): [20] * 5 for h in m.kb.heroes.values()}
    monkeypatch.setitem(playbook.NUMBERS, "hero_positions", unclear)
    m.read["last_hits"] = 50
    assert at(m, 9).position <= 3
    m.read["last_hits"] = 6
    assert at(m, 9).position >= 4


def test_lanes_are_counted_while_watching(m):
    m._clock = (100, 1000.0)
    for i in range(6):
        m.set_positions({"luna": (215, 239), "zuus": (137, 141)}, 1000.0 + i)
    assert m.lane_seen["luna"] == {"bot": 6} and m.lane_seen["zuus"] == {"mid": 6}


GROUPED = dict.fromkeys(("luna", "lich", "zuus", "axe", "sven", "lion"), "mid river")


def test_before_the_creeps_a_group_in_mid_is_a_fight_not_a_lane(m):
    """The owner's match: a carry grouped in mid at level 1 was told to farm mid until level 6."""
    s = at(m, -0.2, **GROUPED)
    assert s.phase == "start" and s.lane is None
    assert "start_fight" in s.actions and "farm_lane" not in s.actions
    assert not playbook.check(m, s, "Fight mid with Zeus and Axe, hit Sven together", "start_fight")
    for bad in ("Farm mid until level 6", "Take last hits in mid", "Take mid tower", "Return to mid lane"):
        assert playbook.check(m, s, bad, plan=True), bad
    assert "never top, mid or bottom" in playbook.card(s) and "not known yet" in m.facts(s)
    assert not any("farm" in f or "mid" in f for f in playbook.focus(s))
    alone = at(m, -0.2, luna="Radiant bot T2", lich=("mid river", 20), zuus=("mid river", 20), axe=("mid river", 20))
    assert "go_lane" in alone.actions and "start_fight" not in alone.actions


def test_the_lane_is_where_the_player_goes(m):
    start = time.monotonic()
    m._clock = (30, start)
    mid = {h: (137, 141) for h in ("luna", "lich", "axe", "sven")}
    for i in range(20):  # still brawling in mid when the creeps meet
        m.set_positions(mid, start + i)
    assert "luna" not in m.lane_seen and playbook.assess(m, start + 20).lane is None
    for i in range(20, 27):
        m.set_positions({"luna": TOWERS["Dire"]["top T1"], "lich": (40, 60)}, start + i)
    s = playbook.assess(m, start + 27)
    assert s.lane == "top"  # people usually play her bottom; she is here now


def test_nobody_is_sent_away_from_their_own_lane(m):
    s = at(m, 3, **LANING)
    for bad in ("Don't go bottom", "Avoid the bottom lane", "Go back to base", "Do not fight in bottom lane"):
        assert playbook.check(m, s, bad, plan=True), bad
    for good in (
        "Don't leave bottom for mid",
        "Never walk past bottom river alone",
        "Avoid bottom river while Bane is missing",
    ):
        assert not playbook.check(m, s, good, plan=True), good
    m.health = 0.2
    assert not playbook.check(m, at(m, 3, **LANING), "Go back to base and heal", "heal")


def test_the_player_can_set_the_position(m):
    m.position_override = 4
    s = at(m, 1)
    assert s.position == 4 and s.team["tiny"][0] == 1  # swapped, nobody shares a position


def test_a_laning_carry_gets_farm_not_fights(m):
    """The owner's review: no ganks, towers, Roshan or other lanes for a carry in the first minutes."""
    s = at(m, 6.5, **LANING)
    assert s.phase == "lane"
    assert "farm_lane" in s.actions
    assert not {"roshan", "take_tower", "start_fight", "smoke", "rotate", "high_ground", "join_fight"} & set(s.actions)
    for bad in (
        "Jump on mid tower with Zeus and Axe",
        "Push bottom tower with Axe",
        "Kill Puck with Zeus in mid",
        "Take Roshan now",
        "Stay under your tower",
        "Stay near the T1 tower",
        "Help top with Tiny",
        "Smoke with Lich into their jungle",
    ):
        assert playbook.check(m, s, bad, "farm_lane"), bad
    for good in (
        "Keep the wave near our side and take last hits",
        "Don't follow the fight in mid, farm bottom",
        "Trade hits when Viper steps up",
        "Clear the camp, then the next wave",
        "Bottom lane near our T1",
        "Last hit creeps near Radiant bot T1",
        "Kill the creeps before they reach the tower",
    ):
        assert not playbook.check(m, s, good, "farm_lane"), good


def test_spells_are_only_explained_in_fights(m, monkeypatch):
    monkeypatch.setattr(m.kb, "ability_names", lambda h: ["Lucent Beam"])
    s = at(m, 13, **LANING)
    assert playbook.check(m, s, "Hit Viper with Lucent Beam", "farm_lane")
    assert not any("spell" in x for x in playbook.check(m, s, "Open with Lucent Beam on Viper", "join_fight"))


def test_stay_under_tower_needs_a_reason(m):
    s = at(m, 6, **LANING)
    assert playbook.check(m, s, "Stay under your tower", "farm_lane")
    m.health = 0.2
    s = at(m, 6, **LANING)
    assert not playbook.check(m, s, "Stay near your tower", "play_safe")


def test_missing_enemies_never_make_a_place_free(m):
    s = at(m, 16)
    assert playbook.check(m, s, "Four enemies missing means top is free")
    assert playbook.check(m, s, "Top side is safe, they are missing")
    assert not playbook.check(m, s, "Top is not safe while Sven is missing")
    assert not playbook.check(m, s, "Play safe, three are missing")


def test_low_health_with_enemies_missing_leaves_only_safety(m):
    m.health = 0.3
    s = at(m, 16, luna="Dire bot T1", sven=("mid river", 20), lion=("mid river", 20))
    assert {"heal", "play_safe"} <= set(s.actions) and not {"keep", "farm_lane", "farm_jungle"} & set(s.actions)


def test_roshan_needs_time_and_an_advantage(m):
    assert "roshan" not in at(m, 6.5).actions
    assert "roshan" not in at(m, 22).actions  # even, nobody dead
    m.dead = [h in ("sven", "lion") for h in m.heroes]
    assert "keep" not in at(m, 22).actions  # two heroes up has to be used
    assert "roshan" in at(m, 22).actions and "roshan" not in at(m, 12).actions


def test_a_mid_hero_gets_runes_and_may_rotate(m):
    m.me_override = "zuus"
    s = at(m, 5 + 40 / 60, **LANING)
    assert s.position == 2 and s.rune[0] == "power rune" and {"rune", "rotate"} <= set(s.actions)
    assert not playbook.relevant("power rune", at(Luna(m), 5, **LANING))


def Luna(m):
    m.me_override = "luna"
    return m


def test_the_offlaner_is_told_to_use_numbers(m):
    m.me_override = "axe"
    calm = at(m, 5, **LANING)
    assert not playbook.news(calm, calm, m)
    assert "lane_kill" not in at(Luna(m), 5, **LANING).actions  # a carry needs more than even numbers
    m.me_override = "axe"
    two_on_one = LANING | {"sven": (50, 50), "lion": "mid river"}
    s = at(m, 5, **two_on_one)
    assert "lane_kill" in s.actions and ("kill", "you have 2 against 1 in your lane") in playbook.news(calm, s, m)


def fight(m, minute, me, tp):
    """Three against three at the top river."""
    for h in list(m.seen):
        del m.seen[h]
    m.read["tp"] = tp
    spots = {h: (112 + 4 * i, 88) for i, h in enumerate(("axe", "tiny", "zuus", "sven", "lion", "puck"))}
    return at(m, minute, luna=me, viper="Dire bot T1", bane="Dire bot T1", **spots)


def test_joining_a_fight_depends_on_distance_and_odds(m):
    far = fight(m, 16, "Radiant bot T1", 0)
    assert far.fight.ours == 3 and far.fight.theirs == 3 and far.fight.seconds > 16
    assert "skip_fight" in far.actions and "join_fight" not in far.actions
    near = fight(m, 16, (90, 110), 0)
    assert near.fight.seconds < 10 and "join_fight" in near.actions
    assert fight(m, 16, "Radiant bot T1", 1).fight.by_teleport


def test_nobody_is_sent_into_a_base_to_find_a_fight(m):
    m.dead = [h in ("sven", "lion") for h in m.heroes]
    home = {"viper": "Dire base", "puck": "Dire base"}
    s = at(m, 22, luna="mid river", lich="mid river", axe="mid river", **home)
    assert "start_fight" not in s.actions and playbook.check(m, s, "Push the wave, then dive the base", "take_tower")


def test_two_lanes_facing_each_other_are_not_a_fight(m):
    assert at(m, 3, **LANING).fight is None


def test_unseen_enemies_make_places_dangerous(m):
    s = at(
        m,
        16,
        sven=("Dire jungle (bottom side)", 10),
        lion="top lane",
        viper="Dire top T2",
        puck="top lane",
        bane="top lane",
    )
    assert "Sven" in s.places["Dire jungle (bottom side)"] and s.places["Radiant jungle (bottom side)"] is None
    text = "\n".join(playbook.describe(m, s))
    assert "PLACES TO AVOID" in text and "SAFE PLACES TO FARM" in text
    m.seen, m.icons_work = {}, False
    assert "SAFE PLACES" not in "\n".join(playbook.describe(m, at(m, 16)))  # unknown is not safe


def test_ahead_and_behind_come_from_kills_and_towers(m):
    m.read |= {"score_radiant": 18, "score_dire": 6}
    m.standing["Dire"] -= {"mid T1", "top T1"}
    assert at(m, 18).state == "ahead"
    m.me_override = "sven"
    assert at(m, 18).state == "behind"


def test_plans_have_different_goals(m):
    lane = playbook.focus(at(m, 4, **LANING))
    late = playbook.focus(at(m, 26))
    assert any("farm" in f for f in lane) and not any("tower" in f or "Roshan" in f for f in lane)
    assert any("Roshan" in f for f in late) and any("avoid" in f for f in late) and len(late) >= 6


def test_every_position_has_a_card_for_every_stage(m):
    for p in "12345":
        for phase in set(playbook.PLAYBOOK["phases"]) - {"start"}:  # before the creeps everyone does the same
            assert set(playbook.PLAYBOOK["positions"][p][phase]) == {"job", "good", "never"}


def test_scenarios_can_be_answered():
    """Each situation used in ./dev eval offers at least one fitting move. Needs the real hero data."""
    from dotaflow import knowledge

    kb = knowledge.Knowledge()
    if not kb.heroes:
        pytest.skip("run ./dev setup first")
    for spec in json.loads((DATA / "scenarios.json").read_text())["scenarios"]:
        m = evaluate.situation(kb, spec)
        assert set(spec["fits"]) & set(playbook.assess(m, time.monotonic()).actions), spec["name"]


# ---------- fight recap ----------
def test_the_story_is_only_what_was_recorded(m):
    now = time.monotonic()
    at(m, 20, now, luna="mid river", lich="mid river", sven="mid river", axe="top lane")
    m.trail.append({"at": now - 6, "health": 0.9, "mana": 0.5, "close": (2, 3), "missing": ["puck"]})
    m.trail.append({"at": now - 2, "health": 0.3, "mana": 0.5, "close": (1, 4), "missing": []})
    for h in ("lich", "luna"):
        m.fallen.append((now - 1, h, PLACES["mid river"]))
    m.fallen.append((now - 1, "axe", PLACES["Dire base"]))  # another place, another fight
    m.dead = [h in ("luna", "lich") for h in m.heroes]
    text = "\n".join(recap.story(m, now))
    assert "we lost 2, they lost 0" in text and "our Lich, then you" in text
    assert (
        "1 of us, you included, against 4 visible" in text
        and "Puck" in text
        and "Axe" not in text
        and "NOT USED" not in text
    )
    assert "We lost 2" in recap.short(recap.story(m, now))
    m.seen["luna"] = (*PLACES["Radiant base"], now)  # the camera or icon moved: the fight was still where we died
    assert "near mid river" in "\n".join(recap.story(m, now))


def test_a_fight_we_survived_counts_when_it_is_over(m):
    now = time.monotonic()
    at(m, 20, now, luna="mid river")
    for i, h in enumerate(("lich", "sven", "lion")):
        m.fallen.append((now - 10 + i, h, PLACES["mid river"]))
    assert recap.finished_fight(m, now) == now - 8
    assert recap.finished_fight(m, now - 6) is None  # still going on
    m.seen["luna"] = (*PLACES["bottom lane"], now)
    assert recap.finished_fight(m, now) is None  # not our fight


# ---------- learning ----------
def test_calls_are_graded_by_what_happened(m):
    class Rec:
        saved = []

        def save(self, kind, data):
            self.saved.append((kind, data))

    g, now = learn.Grades(Rec()), time.monotonic()
    s = at(m, 5, now, **LANING)
    m.read |= {"last_hits": 20, "deaths": 0}
    g.add(m, s, {"action": "farm_lane", "call": "Take the wave"}, now)
    m.read |= {"last_hits": 28, "deaths": 1}
    g.check(m, s, now + 30)
    assert not Rec.saved
    g.check(m, s, now + 61)
    ((kind, row),) = Rec.saved
    assert kind == "outcome" and row["followed"] and row["died"] and row["last_hits"] == 8 and row["position"] == 1


def test_lessons_need_enough_calls_and_a_real_difference():
    def row(action, died):
        return {"position": 2, "phase": "early", "action": action, "died": died, "followed": None}

    few = [row("rotate", True)] * 10 + [row("farm_lane", False)] * 40
    assert learn.lessons(few) == {}
    alike = [row("rotate", i % 5 == 0) for i in range(60)] + [row("farm_lane", i % 4 == 0) for i in range(60)]
    assert learn.lessons(alike) == {}
    clear = [row("rotate", i % 2 == 0) for i in range(60)] + [row("farm_lane", i % 10 == 0) for i in range(60)]
    assert "stricter" in " ".join(learn.lessons(clear)["2/early"])


def test_all_towers_lie_on_their_lane():
    for towers in TOWERS.values():
        for name, spot in towers.items():
            assert playbook.lane_at(*spot) == name[:3]
