import cv2
import numpy as np
import pytest
from conftest import DIRE, RADIANT

from dotaflow.eyes import Eyes, HealthMeter, to1080


@pytest.fixture
def eyes(kb):
    return Eyes(kb)


@pytest.mark.parametrize("width", [1728, 1920, 2580])  # 16:10, 16:9 and ultrawide, at 1080 high
def test_reads_the_draft_on_any_screen_shape(eyes, screen, width):
    assert eyes.heroes(screen(width=width)) == RADIANT + DIRE


def test_higher_resolutions_are_scaled_first(eyes, screen):
    big = cv2.resize(screen(dead=[2]), (2560, 1440), interpolation=cv2.INTER_CUBIC)
    f = to1080(big)
    assert eyes.heroes(f)[:2] == RADIANT[:2]
    assert eyes.dead(f) == [i == 2 for i in range(10)]


def test_dead_heroes_are_seen_and_still_recognised(eyes, screen):
    f = screen(dead=[1, 7])
    assert [i for i, d in enumerate(eyes.dead(f)) if d] == [1, 7]
    assert eyes.heroes(f) == RADIANT + DIRE


def test_says_nothing_when_there_is_no_match(eyes):
    noise = np.random.default_rng(1).integers(0, 255, (1080, 1920, 3), np.uint8)
    for f in (np.zeros((1080, 1920, 3), np.uint8), noise):
        assert eyes.heroes(f) == [None] * 10
        assert eyes.inventory(f) == []
        assert eyes.towers(f) is None


def test_inventory(eyes, screen):
    assert eyes.inventory(screen()) == ["blink", "black_king_bar"]


@pytest.mark.parametrize("scale", [1.0, 1.2])
def test_towers_side_and_minimap_size(eyes, screen, scale):
    r = eyes.towers(screen(we_are="Dire", fallen={("Dire", "mid T1")}, map_scale=scale))
    assert r["side"] == "Dire"
    assert "mid T1" not in r["standing"]["Dire"] and len(r["standing"]["Dire"]) == 8
    assert len(r["standing"]["Radiant"]) == 9


def test_heroes_on_the_minimap(eyes, screen):
    found = eyes.map_heroes(screen(on_map={"sven": (120, 60)}), ["sven", "lion"])
    assert list(found) == ["sven"]
    assert np.allclose(found["sven"], (120, 60), atol=2)


def test_health_is_calibrated_by_an_exact_reading(eyes, screen):
    meter = HealthMeter()
    assert meter.update(eyes.hp_width(screen(hp=0.5)), 1.0) == (None, 0.0)  # unknown until calibrated
    meter.calibrate(eyes.hp_width(screen(hp=0.5)), 500, 1000)
    assert meter.update(eyes.hp_width(screen(hp=1.0)), 2.0)[0] == pytest.approx(1.0, abs=0.02)
    pct, drop = meter.update(eyes.hp_width(screen(hp=0.4)), 2.5)
    assert pct == pytest.approx(0.4, abs=0.02) and drop == pytest.approx(0.6, abs=0.03)
