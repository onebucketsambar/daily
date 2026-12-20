# tests/test_check.py
import json

from daily import check
from tests.test_schema import CFG, ISSUE


def setup(tmp_path, candidates, older=None):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(ISSUE))
    if older:
        (tmp_path / "data" / "2026-12-20.json").write_text(json.dumps(older))
    w = tmp_path / "work" / "2026-12-21"
    w.mkdir(parents=True)
    (w / "candidates.json").write_text(json.dumps([{"url": u} for u in candidates]))


ALL = ["https://simonwillison.net/2026/Dec/20/x", "https://blog.cloudflare.com/y",
       "https://www.espncricinfo.com/series/x"]


def test_clean_issue_passes(tmp_path):
    setup(tmp_path, ALL)
    assert check.check("2026-12-21", CFG, tmp_path) == []


def test_url_not_in_candidates(tmp_path):
    setup(tmp_path, ALL[1:])
    assert any("simonwillison" in e and "candidates" in e for e in check.check("2026-12-21", CFG, tmp_path))


def test_search_found_idea_evidence_needs_no_candidate(tmp_path):
    setup(tmp_path, ALL)  # the reddit evidence url is not a candidate, and is allowed
    assert check.check("2026-12-21", CFG, tmp_path) == []


def test_repeat_from_recent_issue(tmp_path):
    setup(tmp_path, ALL, older={"sections": {"try": [{"url": "https://blog.cloudflare.com/y/"}]}})
    assert any("recent issue" in e for e in check.check("2026-12-21", CFG, tmp_path))
