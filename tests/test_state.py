import pytest
from conftest import DIRE, RADIANT

from dotaflow.eyes import TOWERS
from dotaflow.state import Match, parse_clock


@pytest.fixture
def m(kb):
    m = Match(kb)
    m.heroes, m.me_override = RADIANT + DIRE, "axe"
    return m


def flags(*dead):
    return [i in dead for i in range(10)]


def test_clock_parsing():
    assert [parse_clock(x) for x in ("11:15", "-0:45", "0:05", "9:99", None, "abc")] == [675, -45, 5, None, None, None]


def test_one_misread_digit_does_not_move_the_clock(m):
    m.set_read({"clock": "11:15"}, 100.0)
    m.set_read({"clock": "41:15"}, 104.0)
    assert m.clock(104.0) == 679
    m.set_read({"clock": "41:19"}, 108.0)  # seen again: it was real (reconnect, or a new match)
    assert m.clock(108.0) == 2479


def test_a_death_needs_several_looks_and_triggers_a_call(m):
    m.set_dead(flags(6))
    assert not m.triggers
    for _ in range(2):
        m.set_dead(flags(6))
    assert m.numbers() == "5 v 4 alive"
    assert "Enemy Lion died" in m.triggers[0] and "UP 1" in m.triggers[0]


def test_unrecognised_heroes_still_count_as_alive(m):
    m.heroes[7] = None
    assert m.numbers() == "5 v 5 alive"
    assert "1 hero not recognised" in m.facts()


def test_numbers_are_from_our_side(m):
    m.me_override = "sven"
    m.dead = flags(0, 1)
    assert m.side == "Dire"
    assert m.numbers_in_words() == "we have 5 heroes alive, they have 3: we are UP 2"


def test_tower_falls_only_after_staying_gone(m):
    up = {s: set(t) for s, t in TOWERS.items()}
    down = {"Radiant": up["Radiant"], "Dire": up["Dire"] - {"mid T1"}}
    for t, standing in ((0, up), (9, up), (10, down), (12, up), (13, down), (17, down)):
        m.set_towers({"side": "Radiant", "standing": standing}, t)
    assert "mid T1" in m.standing["Dire"]  # a hero standing on the icon is not a destroyed tower
    m.set_towers({"side": "Radiant", "standing": down}, 22)
    assert m.next_towers("Dire") == ["top T1", "mid T2", "bot T1"]
    assert "Enemy mid T1 tower fell" in m.triggers


def test_towers_lost_before_we_started_are_not_news(m):
    up = {s: set(t) for s, t in TOWERS.items()}
    down = {"Radiant": up["Radiant"], "Dire": up["Dire"] - {"mid T1"}}
    for t in (0, 5, 9, 14):
        m.set_towers({"side": "Radiant", "standing": down}, t)
    assert m.next_towers("Dire")[1] == "mid T2" and not m.triggers


def test_missing_enemies(m):
    m.set_positions({"sven": (40, 110)}, 100.0)
    assert m.where("sven", 101.0) == "near Radiant top T1"
    assert m.where("sven", 130.0).startswith("MISSING 30s, last seen near Radiant top T1")
    assert m.where("lion", 130.0) == "not seen yet"


def test_bad_readings_are_dropped(m):
    m.set_read({"clock": "5:00", "gold": 800, "level": 8}, 1.0)
    m.set_read({"clock": "5:04", "gold": -5, "level": 80}, 5.0)
    assert m.read["gold"] == 800 and m.read["level"] == 8


def test_most_read_name_is_our_hero(kb):
    m = Match(kb)
    m.heroes = RADIANT + DIRE
    m.set_read({"hero": "lion"}, 1.0)  # the player had clicked on an enemy
    assert m.me == "lion"  # start coaching at once...
    for t in (2.0, 3.0):
        m.set_read({"hero": "axe"}, t)
    assert m.me == "axe" and m.side == "Radiant"  # ...and correct it when their own hero is seen more


def test_own_hero_with_an_unrecognised_portrait(kb):
    # An arcana portrait isn't recognised in the top bar, but the name under it is still printed.
    m = Match(kb)
    m.heroes = [None, *RADIANT[1:], *DIRE]
    m.set_read({"hero": "axe", "name_read": "AXE"}, 1.0)
    assert m.me == "axe" and "your side" in m.missing()[0]
    m.map_side = "Radiant"
    m.place_me()
    assert m.heroes[0] == "axe" and m.ready()


def test_says_what_it_is_waiting_for(kb):
    m = Match(kb)
    m.heroes = RADIANT + DIRE
    m.set_read({"hero": None, "name_read": "ROSHAN"}, 1.0)
    assert 'last name read: "ROSHAN"' in m.missing()[0] and "Ctrl+Alt+N" in m.missing()[0]


def test_the_clock_counts_down_before_the_creeps(m):
    m.set_read({"clock": "0:44"}, 100.0)
    m.set_read({"clock": "0:39"}, 105.0)
    assert m.clock(105.0) == -39
    m.set_read({"clock": "0:34"}, 110.0)
    assert m.clock(120.0) == -24
    m.set_read({"clock": "0:02"}, 146.0)  # the creeps are out: it counts up now
    assert m.clock(146.0) == 2
    m.set_read({"clock": "0:07"}, 151.0)
    assert m.clock(151.0) == 7


def test_player_can_step_to_the_right_hero(m):
    m.me_override = None
    assert [m.next_hero() for _ in range(3)] == RADIANT[:3]
    m.set_read({"hero": "sven"}, 1.0)
    assert m.me == RADIANT[2]  # the player's choice beats what we read


def test_click_the_right_hero_then_correct_us_once(m):
    m.me_override = None
    m.set_read({"hero": "lion"}, 1.0)
    assert m.me == "lion"
    m.set_read({"hero": "sven"}, 2.0)  # clicked the right hero; the first name still has as many votes
    m.me_votes["lion"] += 5
    assert m.me == "lion" and m.next_hero() == "sven"
    assert m.next_hero() != "sven"  # pressed again without clicking anything else: that one was wrong too


def test_a_hero_without_a_portrait_can_still_be_chosen(m):
    m.me_override, m.heroes = None, [None, *m.heroes[1:]]
    m.set_read({"hero": "troll_warlord"}, 1.0)
    m.me_override = RADIANT[1]
    assert m.next_hero() == "troll_warlord"


def test_teleport_cooldown_is_not_a_count(m):
    m.set_read({"tp": 40}, 1.0)
    assert "tp" not in m.read


def test_review_moments_are_recorded_facts(m):
    assert m.moments() == {}
    m.samples = [{"clock": 60 * i, "gold": g} for i, g in enumerate((500, 2600, 3100, 200), 10)]
    m.towers_known = True
    m.events.extend([(900, "Enemy Lion died (we have 5 heroes alive, they have 3: we are UP 2)")])
    m.events.extend([(1500, "Enemy Lion died (we have 5 heroes alive, they have 3: we are UP 2)")])
    m.events.extend([(1560, "Enemy mid T1 tower fell")])
    found = m.moments()
    assert found["11:00"] == "You held 2600 gold or more until 12:00"
    assert "no enemy tower fell" in found["15:00"] and "25:00" not in found


def test_own_death_is_recorded_with_context(m):
    m.set_read({"clock": "18:20", "gold": 2100}, None)
    for _ in range(3):
        m.set_dead(flags(0))
    ((_, text),) = m.deaths
    assert "DOWN 1" in text and "2100 gold unspent" in text
