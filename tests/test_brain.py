import json

import httpx
import pytest
from conftest import DIRE, RADIANT

from dotaflow.brain import Brain, call_schema, plan_schema, review_schema
from dotaflow.state import Match

GOOD = {
    "read": "Two enemies are dead.",
    "action": "push",
    "call": "Hit mid tower now",
    "why": "They are two down",
    "team": "Lich shields Axe",
    "danger": "low",
}


@pytest.fixture
def match(kb):
    m = Match(kb)
    m.heroes, m.me_override = RADIANT + DIRE, "axe"
    return m


def fake(kb, answers, seen):
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(answers.pop(0))}}]})

    b = Brain(kb, "http://127.0.0.1:1/v1")
    b.http = httpx.Client(transport=httpx.MockTransport(handler))
    return b


def blank():
    import numpy as np

    return np.zeros((20, 20, 3), np.uint8)


def test_every_answer_field_is_explained_to_the_model():
    # The model never sees the schema, only the prompt. Unexplained fields come back as nonsense.
    from dotaflow import brain

    for prompt, schema in ((brain.CALL, call_schema()), (brain.PLAN, plan_schema(["Lion"], ["Blink"]))):
        for field in schema["properties"]:
            assert f"- {field}:" in prompt, field


def test_call_naming_a_stranger_is_retried_then_dropped(kb, match):
    seen = []
    bad = GOOD | {"call": "Kill Medusa first"}
    b = fake(kb, [bad, GOOD], seen)
    assert b.call(match, blank(), blank())["call"] == GOOD["call"]
    assert "Medusa" in seen[1]["messages"][-1]["content"][-1]["text"]
    assert fake(kb, [bad, bad], []).call(match, blank(), blank()) is None


def test_model_gets_facts_and_both_line_ups(kb, match):
    seen = []
    fake(kb, [GOOD], seen).call(match, blank(), blank(), "Enemy Lion died")
    system, user = (m["content"] for m in seen[0]["messages"])
    assert "Axe (YOU, the player)" in system and "Sven" in system
    assert "ALIVE we have 5" in user[-1]["text"] and "Enemy Lion died" in user[-1]["text"]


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
        fake(kb, [{"call": "Go"}], []).call(match, blank(), blank())


def test_repeats():
    assert Brain.repeats("Push mid tower now with the wave", ["Push mid tower now with your wave"])
    assert not Brain.repeats("Back off, three are missing", ["Push mid tower now with your wave"])


def test_review_never_invents_moments(kb, match):
    assert fake(kb, [], []).review(match) is None  # nothing recorded: the model isn't even asked
    match.deaths = [(1100, "we have 4 heroes alive, they have 5: we are DOWN 1")]
    schema = review_schema(list(match.moments()), 1)
    when = schema["properties"]["mistakes"]["items"]["properties"]["when"]
    assert when["enum"] == ["18:20"] and schema["properties"]["mistakes"]["maxItems"] == 1
