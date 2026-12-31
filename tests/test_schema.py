# tests/test_schema.py
import copy
import json
import pathlib

from daily import schema
from tests.test_config import GOOD

ISSUE = json.loads((pathlib.Path(__file__).parent / "fixtures" / "issue.json").read_text())
CFG = copy.deepcopy(GOOD)
CFG["sections"].update({"try": {"max": 3}})
CFG["topics"].update({"ai_agents": {"label": "AI", "feeds": ["x"]}, "engineering": {"label": "Eng", "feeds": ["x"]}})


def errs(mutate):
    d = copy.deepcopy(ISSUE)
    mutate(d)
    return schema.validate_issue(d, CFG)


def test_fixture_is_valid():
    assert schema.validate_issue(copy.deepcopy(ISSUE), CFG) == []


def test_section_switched_off():
    assert any("reads" in e for e in errs(lambda d: d["sections"].update(reads=d["sections"]["try"])))


def test_over_max():
    assert any("at most 1" in e for e in errs(lambda d: d["sections"]["idea"].append(d["sections"]["idea"][0])))


def test_missing_field():
    assert any("'why'" in e for e in errs(lambda d: d["sections"]["must_know"][0].pop("why")))


def test_unknown_topic():
    assert any("topic" in e for e in errs(lambda d: d["sections"]["must_know"][0].update(topic="cats")))


def test_fixture_needs_when():
    assert any("when" in e for e in errs(lambda d: d["sections"]["sports"][0].pop("when")))


def test_idea_evidence_is_optional_but_checked():
    assert not errs(lambda d: d["sections"]["idea"][0].update(evidence=[]))
    assert any("evidence" in e for e in errs(lambda d: d["sections"]["idea"][0].update(evidence=[{"url": "https://x.test/"}])))


def test_max_per_source_by_host():
    def three_from_one_site(d):
        it = d["sections"]["must_know"][0]
        d["sections"]["must_know"] = [dict(it, url=f"https://simonwillison.net/{n}") for n in range(3)]
    assert any("simonwillison.net" in e for e in errs(three_from_one_site))


def test_structural_mode_ignores_config_rules():
    d = copy.deepcopy(ISSUE)
    d["sections"]["reads"] = d["sections"]["try"]          # switched off in CFG
    d["sections"]["must_know"][0]["topic"] = "retired"      # topic since removed
    assert schema.validate_issue(d, CFG, strict=False) == []


def test_only_sports_and_idea_may_claim_search():
    d = copy.deepcopy(ISSUE)
    d["sections"]["must_know"][0]["found_by"] = "search"
    assert ("must_know", d["sections"]["must_know"][0]["url"], "candidates") in schema.urls(d)


def test_urls_lists_every_link_with_how_it_was_found():
    got = schema.urls(ISSUE)
    assert ("idea", "https://www.reddit.com/r/india/comments/abc/", "search") in got
    assert ("must_know", "https://simonwillison.net/2026/Dec/20/x/", "candidates") in got


def card(d):
    return d["sections"]["sports"][-1]["card"]


def test_scorecard_needs_two_named_teams():
    assert any("two teams" in e for e in errs(lambda d: card(d)["teams"].pop()))
    assert any("two teams" in e for e in errs(lambda d: card(d)["teams"][0].update(name="")))


def test_result_scorecard_needs_status_and_a_real_winner():
    assert any("status" in e for e in errs(lambda d: card(d).pop("status")))
    assert any("winner" in e for e in errs(lambda d: card(d).update(winner=2)))


def test_scorecard_is_optional():
    assert errs(lambda d: [it.pop("card") for it in d["sections"]["sports"]]) == []


def test_local_topics_are_bangalore_or_india():
    def add(d, topic):
        it = dict(d["sections"]["must_know"][0], topic=topic)
        d["sections"]["local"] = [it]
    cfg = copy.deepcopy(CFG)
    cfg["sections"]["local"] = {"max": 5}
    cfg["topics"].update({"bangalore": {"label": "Bangalore", "feeds": ["x"]}, "india": {"label": "India", "feeds": ["x"]}})
    for topic, ok in (("bangalore", True), ("india", True), ("adtech", False)):
        d = copy.deepcopy(ISSUE)
        add(d, topic)
        assert (schema.validate_issue(d, cfg) == []) is ok, topic
