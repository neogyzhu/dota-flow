"""Dota's data feed and the screen, working together and covering for each other."""

import copy
import json
import time

import httpx
import pytest
from conftest import DIRE, RADIANT
from test_coach import CFG, FakeBrain, Screen, wait

from dotaflow import gsi, install
from dotaflow.coach import Coach
from dotaflow.eyes import TOWERS
from dotaflow.recorder import Recorder
from dotaflow.state import Match


def world(x, y):
    return round((x - 138.99) / 0.015642), round((138.37 - y) / 0.01564)


def icon(hero, team, spot, image="minimap_herocircle"):
    x, y = world(*spot)
    return {"unitname": f"npc_dota_hero_{hero}", "team": team, "image": image, "xpos": x, "ypos": y}


def payload(hero="axe", **hero_changes):
    """What Dota sends a Radiant player. Same shape as a real capture; values are made up."""
    x, y = world(40, 110)
    buildings = {f"dota_goodguys_tower{t[-1]}_{t[:3]}": {"health": 1800, "max_health": 1800} for t in TOWERS["Radiant"]}
    return {
        "provider": {"name": "Dota 2"},
        "auth": {"token": "secret"},
        "map": {
            "matchid": "1",
            "game_state": "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS",
            "clock_time": 1000,
            "paused": False,
            "radiant_score": 5,
            "dire_score": 4,
        },
        "player": {
            "name": "somebody",
            "accountid": "42",
            "activity": "playing",
            "team_name": "radiant",
            "gold": 850,
            "kills": 2,
            "deaths": 1,
            "assists": 3,
            "last_hits": 32,
            "denies": 4,
        },
        "hero": {
            "name": f"npc_dota_hero_{hero}",
            "xpos": x,
            "ypos": y,
            "level": 9,
            "alive": True,
            "respawn_seconds": 0,
            "buyback_cost": 437,
            "buyback_cooldown": 0,
            "health": 900,
            "max_health": 1000,
            "mana": 200,
            "max_mana": 400,
        }
        | hero_changes,
        "items": {
            "slot0": {"name": "item_blink", "cooldown": 12},
            "slot1": {"name": "empty"},
            "slot6": {"name": "item_phase_boots", "cooldown": 0},
            "teleport0": {"name": "item_tpscroll", "charges": 2, "cooldown": 30},
        },
        "abilities": {
            "ability0": {"name": "axe_call", "level": 2, "can_cast": True, "cooldown": 0},
            "ability1": {"name": "axe_blade", "level": 1, "can_cast": False, "cooldown": 45},
            "ability2": {"name": "plus_high_five", "level": 1, "can_cast": True, "cooldown": 0},
        },
        "buildings": {"radiant": buildings | {"dota_goodguys_fort": {"health": 4500}}},
        "minimap": {
            "o1": icon("axe", 2, (40, 110), "minimap_herocircle_self"),
            "o2": icon("luna", 2, (120, 157)),
            "o3": icon("sven", 3, (152, 124), "minimap_enemyicon"),
            "o4": {"unitname": "npc_dota_hero_pudge", "team": 2, "image": "minimap_plaincircle", "xpos": 0, "ypos": 0},
            "o5": {"unitname": "npc_dota_creep_lane", "team": 3, "image": "minimap_creep", "xpos": 0, "ypos": 0},
        },
    }


def fed(kb, d=None, heroes=True):
    m = Match(kb)
    if heroes:
        m.add_portraits(RADIANT + DIRE)
    m.set_feed(gsi.parse(d or payload()))
    return m


def spectated(selected="luna"):
    """What Dota sends a spectator: everybody, in teams."""
    d, one = payload(), payload()
    d["hero"], d["player"], d["items"], d["abilities"] = {}, {}, {}, {}
    for team, names, first in (("team2", RADIANT, 0), ("team3", DIRE, 5)):
        for block in ("hero", "player", "items", "abilities"):
            d[block][team] = {f"player{first + i}": copy.deepcopy(one[block]) for i in range(5)}
        for i, n in enumerate(names):
            d["hero"][team][f"player{first + i}"] |= {"name": f"npc_dota_hero_{n}", "selected_unit": n == selected}
    return d


# ---------- reading the feed ----------
def test_parse_a_match():
    s = gsi.parse(payload())
    p = s.players["axe"]
    assert s.state == "live" and not s.spectating and s.clock == 1000 and p.side == "Radiant"
    assert p.numbers | {"tp": 2, "gold": 850, "hp": 900, "hp_max": 1000, "level": 9} == p.numbers
    assert p.items == [("blink", 12)] and p.stored == [("phase_boots", 0)] and p.tp_cooldown == 30
    assert s.roster == {"Radiant": ["axe", "luna"], "Dire": ["sven"]}  # no draft-screen dolls, no creeps
    assert s.places["sven"][0] == pytest.approx((152, 124), abs=0.1)
    assert s.towers == {"Radiant": set(TOWERS["Radiant"])}


@pytest.mark.parametrize("state", ["HERO_SELECTION", "STRATEGY_TIME", ""])
def test_draft_and_menus_give_no_heroes(state):
    d = payload()
    d["map"]["game_state"] = f"DOTA_GAMERULES_STATE_{state}"
    s = gsi.parse(d)
    assert s.state == "none" and not s.players and not s.places


def test_parse_survives_empty_and_partial_data():
    assert gsi.parse({}).state == "none"
    d = {"map": {"game_state": "DOTA_GAMERULES_STATE_GAME_IN_PROGRESS"}, "player": None, "hero": {}, "minimap": {}}
    s = gsi.parse(d)
    assert s.state == "live" and not s.players and not s.has_map and not s.towers


def test_debug_copy_has_no_names_or_ids():
    for d in (payload(), spectated()):
        text = json.dumps(gsi.redacted(d))
        assert "somebody" not in text and '"42"' not in text and "matchid" not in text and "secret" not in text
        assert '"gold": 850' in text


# ---------- merging with the screen ----------
def test_exact_numbers_need_no_screen_reading(kb):
    m = fed(kb)
    assert m.me == "axe" and m.side == "Radiant" and m.ready()
    facts = m.facts()
    for part in (
        "CLOCK 16:40",
        "KILLS us 5 - 4 them",
        "mana 50%",
        "gold 850",
        "KDA 2/1/3",
        "teleport on cooldown for 30 s",
        "buyback ready (437 gold)",
        "YOUR ITEMS Blink (cooldown 12 s)",
        "not usable now: Phase Boots",
        "Luna near Radiant mid T1",
        "Sven near Dire mid T1",
    ):
        assert part in facts, part


def test_spells_show_what_is_ready(kb, monkeypatch):
    names = {"axe_call": "Berserker's Call", "axe_blade": "Culling Blade"}
    monkeypatch.setattr(kb, "spell_name", lambda key, hero: names.get(key))
    assert "YOUR SPELLS ready: Berserker's Call; not ready: Culling Blade (45 s)" in fed(kb).facts()


def test_dota_beats_a_wrong_reading_and_a_wrong_choice(kb):
    m = Match(kb)
    m.heroes, m.me_override = RADIANT + DIRE, "lion"
    m.plan = {"made for": "lion"}
    m.set_feed(gsi.parse(payload()))
    assert m.me == "axe" and m.plan is None
    assert m.next_hero() == "axe"  # nothing to correct in a match


def test_names_from_dota_repair_the_top_bar(kb):
    m = Match(kb)
    # Slot 1 is our own hero with a special portrait, slot 6 was mistaken for a hero on our team.
    m.heroes = [None, *RADIANT[1:], "luna", *DIRE[1:]]
    d = payload()
    d["minimap"] |= {f"a{i}": icon(h, 2, (50, 200)) for i, h in enumerate(RADIANT)}
    m.set_feed(gsi.parse(d))
    assert m.heroes == RADIANT + DIRE
    m.heroes[0] = None
    m.add_portraits(["viper"] + [None] * 9)  # the same misreading again is not accepted
    assert m.heroes[0] == "axe"


def test_allies_count_before_their_portraits_are_known(kb):
    m = fed(kb, heroes=False)
    assert m.team() == ["axe", "luna"] and m.team(False) == ["sven"] and m.ready()
    assert "3 hero not recognised" in m.facts()


def test_an_enemy_illusion_of_our_ally_does_not_change_the_teams(kb):
    m = fed(kb)
    d = payload()
    d["minimap"]["fake"] = icon("luna", 3, (200, 200), "minimap_enemyicon")
    m.set_feed(gsi.parse(d))
    assert "luna" not in m.roster["Dire"]
    assert m.where("luna") == "near Radiant mid T1"  # still the one next to where she was


def test_own_death_comes_from_dota_and_others_from_the_screen(kb):
    m = fed(kb)
    for _ in range(4):
        m.set_dead([True] + [False] * 5 + [True] + [False] * 3)  # the screen wrongly says we died, and Lion did
    assert not m.is_dead("axe") and m.is_dead("lion") and m.numbers() == "5 v 4 alive"
    m.set_feed(gsi.parse(payload(alive=False, health=0, respawn_seconds=23)))
    assert m.numbers() == "4 v 4 alive" and len(m.deaths) == 1
    assert "DEAD right now, back in 23 s" in m.facts()
    assert sum("You died" in t for t in m.triggers) == 1


def test_our_towers_from_dota_and_theirs_from_the_screen(kb):
    m = fed(kb)
    seen = {"side": "Radiant", "standing": {"Radiant": set(), "Dire": set(TOWERS["Dire"])}}
    m.set_towers(seen, now=1)
    m.set_towers(seen, now=99)
    assert m.towers_known and len(m.standing["Radiant"]) == 9  # the screen missing our towers changes nothing
    d = payload()
    del d["buildings"]["radiant"]["dota_goodguys_tower1_bot"]
    m.set_feed(gsi.parse(d))
    assert "Our bot T1 tower fell" in m.triggers
    seen["standing"]["Dire"].discard("mid T1")
    m.set_towers(seen, now=100)
    m.set_towers(seen, now=110)
    assert "Enemy mid T1 tower fell" in m.triggers


def test_pause_stops_the_clock(kb):
    d = payload()
    d["map"]["paused"] = True
    m = Match(kb)
    m.set_feed(gsi.parse(d, at=time.monotonic() - 9))
    assert m.clock() == 1000


def test_screen_takes_over_when_dota_goes_silent(kb):
    m = fed(kb)
    m.lose_feed()
    assert m.me == "axe" and m.side == "Radiant" and "cooldown" not in m.facts()
    m.set_read({"gold": 999}, time.monotonic())
    facts = m.facts()
    assert "gold 999" in facts and "Luna position unknown" in facts and "Sven MISSING" not in facts.split("THEIR")[0]
    assert "near Dire mid T1" in facts  # where the enemy was last seen is still true


def test_spectating_follows_one_player(kb):
    m, first = Match(kb), spectated("luna")
    first["hero"]["team3"]["player7"]["alive"] = False
    m.set_feed(gsi.parse(first))
    assert m.is_dead("viper") and not m.triggers  # already dead when we joined: not news
    assert m.me == "luna" and m.heroes == RADIANT + DIRE and m.ready()
    m.set_feed(gsi.parse(spectated("sven")))
    assert m.me == "luna"  # clicking around doesn't change who is coached
    assert m.next_hero() == "sven"  # the hero selected in the replay is the one the player means
    m.set_feed(gsi.parse(spectated("luna")))
    assert m.me == "sven"
    d = spectated()
    d["hero"]["team3"]["player6"]["alive"] = False
    m.set_feed(gsi.parse(d))
    assert m.is_dead("lion") and "4 v 5" in m.numbers()  # Sven and Lion are on the same team


# ---------- the listener ----------
@pytest.fixture
def feed():
    f = gsi.Feed(0, "secret")
    assert f.start()
    yield f
    f.close()


def test_listener_takes_only_our_own_dota(feed):
    url = f"http://127.0.0.1:{feed.port}/"
    assert httpx.post(url, json=payload() | {"auth": {"token": "wrong"}}).status_code == 403
    assert httpx.post(url, content=b"not json").status_code == 400
    assert httpx.post(url, json=[1]).status_code == 403
    assert feed.latest() is None
    with httpx.Client() as c:  # Dota keeps its connection open
        assert [c.post(url, json=payload()).status_code for _ in range(3)] == [200] * 3
    assert feed.latest().players["axe"] and feed.count == 3
    feed.newest.at -= gsi.SILENT + 1
    assert feed.latest() is None


def test_a_taken_port_is_not_fatal(feed):
    assert not gsi.Feed(feed.port, "x").start()


# ---------- the whole coach ----------
def test_coach_uses_dota_then_falls_back_to_the_screen(kb, screen, feed, monkeypatch):
    monkeypatch.setattr(gsi, "SILENT", 1.0)
    source, brain = Screen(), FakeBrain()
    reads = []
    real = brain.read
    brain.read = lambda *a: reads.append(1) or real(*a)
    source.frame = screen()
    feed.receive(json.dumps(payload()))
    coach = Coach(CFG, kb, source, brain, Recorder(enabled=False), None, feed)
    coach.start()

    def send(**changes):
        feed.receive(json.dumps(payload(**changes)))
        return True

    try:
        assert wait(lambda: send() and coach.view()["live"] and coach.view()["call"])
        assert not reads and coach.view()["exact"] and coach.view()["gold"] == 850
        assert wait(lambda: send() and all(coach.match.heroes))  # the screen still finds the line-ups
        assert wait(lambda: send(health=300) and any(t and "You lost 60% health" in t for t in brain.triggers))
        assert wait(lambda: reads and not coach.view()["exact"])  # silence: the screen takes over
        assert coach.view()["live"] and coach.view()["you"] == "Axe"
        over = payload()
        over["map"]["game_state"] = "DOTA_GAMERULES_STATE_POST_GAME"
        assert wait(lambda: feed.receive(json.dumps(over)) and not coach.in_match)
    finally:
        coach.stop.set()


# ---------- the settings file in Dota's folder ----------
def test_settings_file_is_added_once_and_removed_cleanly(tmp_path, monkeypatch):
    steam, games = tmp_path / "Steam", tmp_path / "Games"
    cfg_dir = games / "steamapps" / "common" / "dota 2 beta" / "game" / "dota" / "cfg"
    cfg_dir.mkdir(parents=True)
    (steam / "steamapps").mkdir(parents=True)
    escaped = str(games).replace("\\", "\\\\")
    listing = f'"libraryfolders"\n{{\n "0"\n {{\n  "path"\t\t"{escaped}"\n }}\n}}'
    (steam / "steamapps" / "libraryfolders.vdf").write_text(listing)
    monkeypatch.setattr(install, "steam_folders", lambda: [steam])
    monkeypatch.setattr(install, "RUNTIME", tmp_path / "runtime")
    (cfg_dir / "gamestate_integration").mkdir()
    other = cfg_dir / "gamestate_integration" / "gamestate_integration_other.cfg"
    other.write_text("someone else's")
    cfg = {"gsi": {"port": 8092, "dota_path": ""}}
    assert install.install_feed(cfg) == "added" and install.install_feed(cfg) == "ready"
    text = (cfg_dir / install.FEED_FILE).read_text()
    assert '"uri"        "http://127.0.0.1:8092/"' in text and install.feed_token() in text
    assert text.count("{") == text.count("}") == 3 and "{{" not in text
    install.remove_feed(cfg)
    assert [p.name for p in cfg_dir.rglob("*.cfg")] == [other.name]


def test_no_dota_is_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr(install, "steam_folders", lambda: [tmp_path])
    assert install.install_feed({"gsi": {"port": 1, "dota_path": ""}}) == "not found"
