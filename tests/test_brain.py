import json
import time

import httpx
import pytest
from conftest import DIRE, RADIANT

from dotaflow import playbook
from dotaflow.brain import Brain, Interrupted, call_schema, plan_schema, recap_schema, review_schema
from dotaflow.state import Match

GOOD = {
    "read": "Two enemies are dead.",
    "action": "farm_lane",
    "danger": "low",
    "call": "Push the top wave, then come back",
    "why": "They are two down",
}


@pytest.fixture
def match(kb):
    m = Match(kb)
    m.heroes, m.me_override = RADIANT + DIRE, "axe"
    m.position_override = 3
    m._clock = (780, time.monotonic())  # 13:00, after laning
    return m


def fake(kb, answers, seen):
    def handler(request):
        seen.append(json.loads(request.content))
        text = json.dumps(answers.pop(0))
        pieces = [{"choices": [{"delta": {"content": text[i : i + 7]}}]} for i in range(0, len(text), 7)]
        lines = [": keep-alive", *(f"data: {json.dumps(p)}" for p in pieces), 'data: {"choices": []}', "data: [DONE]"]
        return httpx.Response(200, text="\n\n".join(lines))

    b = Brain(kb, "http://127.0.0.1:1/v1")
    b.http = httpx.Client(transport=httpx.MockTransport(handler))
    return b


def blank():
    import numpy as np

    return np.zeros((20, 20, 3), np.uint8)


def test_every_answer_field_is_explained_to_the_model():
    # The model never sees the schema, only the prompt. Unexplained fields come back as nonsense.
    from dotaflow import brain

    for prompt, schema in (
        (brain.CALL_RULES, call_schema(["keep"])),
        (brain.PLAN_RULES, plan_schema(["Lion"], ["Blink"], ["farm"])),
        (brain.RECAP_RULES, recap_schema()),
    ):
        for field in schema["properties"]:
            assert f"- {field}:" in prompt, field


def test_call_naming_a_stranger_is_retried_then_dropped(kb, match):
    seen = []
    bad = GOOD | {"call": "Kill Medusa first"}
    b = fake(kb, [bad, GOOD], seen)
    assert b.call(match, blank())["call"] == GOOD["call"]
    assert "Medusa" in seen[1]["messages"][-1]["content"][-1]["text"]
    assert fake(kb, [bad, bad], []).call(match, blank()) is None


def test_model_gets_facts_and_both_line_ups(kb, match):
    seen = []
    fake(kb, [GOOD], seen).call(match, blank(), "Enemy Lion died")
    system, user = (m["content"] for m in seen[0]["messages"])
    assert "Axe (YOU, the player)" in system and "Sven" in system
    assert "ALIVE we have 5" in user[-1]["text"] and "Enemy Lion died" in user[-1]["text"]


def test_the_order_is_shown_before_the_rest_is_written(kb, match):
    answer = {
        "read": "5 v 5 and even",
        "action": "farm_lane",
        "danger": "high",
        "call": 'Push the "top" wave',
        "why": "x",
    }
    early, progress = [], []
    b = fake(kb, [answer], [])
    b.call(match, blank(), None, lambda first: early.append((first, len(progress))), lambda: progress.append(1))
    assert len(early) == 1 and early[0][0] == {
        "action": "farm_lane",
        "danger": "high",
        "call": 'Push the "top" wave',
        "why": "",
    }
    assert early[0][1] < len(progress)  # the model was still writing


def test_a_stranger_is_never_shown_early(kb, match):
    early = []
    fake(kb, [GOOD | {"danger": "low", "call": "Kill Medusa at the river"}, GOOD], []).call(
        match, blank(), None, early.append
    )
    assert not any("Medusa" in e["call"] for e in early)


def test_a_stranger_in_the_reason_only_costs_the_reason(kb, match):
    seen = []
    out = fake(kb, [GOOD | {"why": "Medusa is dead for a minute"}], seen).call(match, blank())
    assert out["call"] == GOOD["call"] and out["why"] == "" and len(seen) == 1


def test_a_call_outside_the_rules_is_sent_back_with_the_reason(kb, match):
    seen, early = [], []
    bad = GOOD | {"call": "Take Roshan with Luna now"}
    out = fake(kb, [bad, GOOD], seen).call(match, blank(), None, early.append)
    assert out["call"] == GOOD["call"] and [e["call"] for e in early] == [GOOD["call"]]  # never shown, not even early
    assert "18 minutes" in seen[1]["messages"][-1]["content"][-1]["text"]
    assert fake(kb, [bad, bad], []).call(match, blank()) is None  # silence beats a bad call


def test_a_reason_is_not_judged_as_an_order(kb, match):
    seen = []
    out = fake(kb, [GOOD | {"why": "They can gank top and take the tower"}], seen).call(match, blank())
    assert out["why"] and len(seen) == 1
    assert fake(kb, [GOOD | {"why": "Three missing, so top is free"}], []).call(match, blank())["why"] == ""


def test_only_sensible_moves_can_be_chosen(kb, match):
    seen = []
    fake(kb, [GOOD], seen).call(match, blank())
    allowed = seen[0]["response_format"]["json_schema"]["schema"]["properties"]["action"]["enum"]
    assert "keep" in allowed and "roshan" not in allowed and "high_ground" not in allowed
    assert "POSITION 3, THE OFFLANER" in seen[0]["messages"][0]["content"]


def test_nothing_new_stops_early(kb, match):
    assert fake(kb, [GOOD | {"action": "keep"}], []).call(match, blank()) == {"action": "keep"}


def test_a_plan_line_that_breaks_a_rule_is_dropped_not_shown(kb, match):
    focus = playbook.focus(playbook.assess(match, time.monotonic()))
    plan = {
        "win_condition": "Axe and Luna win fights after 25 minutes with items",
        "focus": focus[0],
        "headline": "Roshan right now with everyone",
        "my_job": "Push top, then take the camps",
        "where": "Top lane, their heroes show bottom",
        "avoid": "Their jungle while Lion is missing",
        "fight_when": "Only with Lich next to you",
        "respect": "Sven",
        "respect_why": "He kills you in one stun",
        "next_item": "unknown",
        "item_why": "Stops their damage",
    }
    out = fake(kb, [plan, plan], []).strategy(match, blank())
    assert out["headline"].lower() == focus[0] and out["my_job"] == plan["my_job"]


def test_a_recap_gets_the_record_and_is_checked(kb, match):
    seen = []
    good = {"what": "You were one against three", "lesson": "Wait for Luna first", "next": "Farm close to our base"}
    bad = good | {"what": "Medusa killed you"}
    out = fake(kb, [bad, good], seen).recap(match, ["RESULT we lost 2, they lost 0"])
    beside = good | {"what": "You died alone near the river"}
    fixed = good | {"what": "You were two against three"}
    assert fake(kb, [beside, fixed], []).recap(match, ["HEROES NEAR YOU at the worst moment: 2 of us"]) == fixed
    assert out == good and "we lost 2" in seen[0]["messages"][-1]["content"][-1]["text"]


def test_a_call_can_be_dropped_half_way(kb, match):
    with pytest.raises(Interrupted):
        fake(kb, [GOOD], []).call(match, blank(), None, None, lambda: True)


def test_fixed_instructions_come_first_so_the_server_can_reuse_them(kb, match):
    seen = []
    b = fake(kb, [GOOD, GOOD], seen)
    b.call(match, blank())
    match.event("Enemy Lion died")
    b.call(match, blank(), "Enemy Lion died")
    assert seen[0]["messages"][0] == seen[1]["messages"][0] and seen[0]["id_slot"] == seen[1]["id_slot"]


def test_items_come_from_real_builds(kb, match):
    match.items = ["phase_boots"]
    match._clock = None
    names = [n for _, n, _ in kb.next_items("axe", match.items, 1200)]
    assert names == ["Blink", "Black King Bar"]


def test_hero_names_are_matched_carefully(kb):
    b, here = fake(kb, [], []), RADIANT + DIRE
    assert [b.match_name(x, here) for x in ("ZEUS", " axe ", "VIPFR", "ROSHAN", "", None)] == [
        "zuus",
        "axe",
        "viper",
        None,
        None,
        None,
    ]
    assert b.match_name("Pudge", here) == "pudge"  # a real hero; the match decides whether it can be ours
    assert b.match_name("Pudgc", here) is None  # but never guess towards a hero who isn't here


def test_incomplete_answers_are_errors(kb, match):
    with pytest.raises(ValueError):
        fake(kb, [{"call": "Go"}], []).call(match, blank())


def test_repeats():
    assert Brain.repeats("Push mid tower now with the wave", ["Push mid tower now with your wave"])
    assert not Brain.repeats("Back off, three are missing", ["Push mid tower now with your wave"])


def test_review_never_invents_moments(kb, match):
    assert fake(kb, [], []).review(match) is None  # nothing recorded: the model isn't even asked
    match.deaths = [(1100, "we have 4 heroes alive, they have 5: we are DOWN 1")]
    schema = review_schema(list(match.moments()), 1)
    when = schema["properties"]["mistakes"]["items"]["properties"]["when"]
    assert when["enum"] == ["18:20"] and schema["properties"]["mistakes"]["maxItems"] == 1
