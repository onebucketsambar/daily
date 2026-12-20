# tests/test_gather.py
import datetime as dt
import json
import pathlib

from daily import gather

FEED = (pathlib.Path(__file__).parent / "fixtures" / "feed.xml").read_bytes()
NOW = dt.datetime(2026, 12, 21, 1, 30, tzinfo=dt.timezone.utc)
CFG = {"topics": {"news": {"label": "News", "feeds": ["https://ok.test/feed", "https://dead.test/feed"]}},
       "sections": {"sports": {"max": 3, "feeds": ["https://ok.test/sport"]}}}


def fake_fetch(url, timeout=20):
    if "dead" in url:
        raise OSError("connection refused")
    return FEED


def test_gather_keeps_fresh_unused_items(tmp_path):
    data = tmp_path / "data"
    data.mkdir()
    (data / "2026-12-20.json").write_text(json.dumps({"sections": {"x": [{"url": "https://example.test/used/"}]}}))
    cands, errors = gather.gather(CFG, "2026-12-21", NOW, fetch=fake_fetch, data_dir=data)
    urls = {(c["bucket"], c["url"]) for c in cands}
    assert urls == {("news", "https://example.test/fresh"), ("sports", "https://example.test/fresh")}
    assert cands[0]["source"] == "Example News"
    assert len(errors) == 1 and "dead.test" in errors[0]


def test_recent_urls_reads_last_three_issues_before_D(tmp_path):
    for day, url in [("2026-12-16", "a"), ("2026-12-17", "b"), ("2026-12-18", "c"),
                     ("2026-12-19", "d"), ("2026-12-21", "e")]:
        (tmp_path / f"{day}.json").write_text(json.dumps({"sections": [{"groups": [{"items": [{"url": f"https://x.test/{url}"}]}]}]}))
    assert gather.recent_urls(tmp_path, "2026-12-20") == {"https://x.test/b", "https://x.test/c", "https://x.test/d"}


def test_norm_drops_fragment_and_trailing_slash():
    assert gather.norm("https://X.test/a/#top") == "https://x.test/a"


def test_one_feed_cannot_flood_the_pool(tmp_path, monkeypatch):
    monkeypatch.setattr(gather, "PER_FEED", 1)
    cfg = {"topics": {"news": {"label": "N", "feeds": ["https://ok.test/feed"]}}, "sections": {}}
    cands, _ = gather.gather(cfg, "2026-12-21", NOW, fetch=fake_fetch, data_dir=tmp_path)
    assert [c["url"] for c in cands] == ["https://example.test/used"]  # the newest of the two fresh items
