# tests/test_config.py
import copy

import pytest

from daily import config

GOOD = {
    "site": {"title": "Daily", "base_url": "https://x.test", "timezone": "Asia/Kolkata", "keep_days": 14},
    "reader": "someone",
    "sections": {"must_know": {"max": 5}, "idea": {"max": 1},
                 "sports": {"max": 3, "focus": "cricket", "feeds": ["https://f.test/s.xml"]}},
    "max_per_source": 2,
    "topics": {"ai": {"label": "AI", "feeds": ["https://f.test/a.xml"]}},
    "rules": {"never": []},
    "writer": {"polish": "gemini", "model": "gemini-2.5-flash"},
    "delivery": {"slack_user": "U123"},
}


def bad(path, value):
    cfg = copy.deepcopy(GOOD)
    node = cfg
    for k in path[:-1]:
        node = node[k]
    if value is None:
        del node[path[-1]]
    else:
        node[path[-1]] = value
    return cfg


def test_good_config_passes():
    config.validate(copy.deepcopy(GOOD))


@pytest.mark.parametrize("path,value,msg", [
    (("site", "timezone"), "Mars/Base", "timezone"),
    (("site", "keep_days"), 0, "keep_days"),
    (("sections", "markets"), {"max": 1}, "markets"),
    (("sections", "idea", "max"), "one", "idea.max"),
    (("sections", "sports", "feeds"), None, "sports.feeds"),
    (("topics", "ai", "feeds"), [], "topics.ai"),
    (("max_per_source",), 0, "max_per_source"),
    (("delivery", "slack_user"), "karun", "slack_user"),
    (("writer", "polish"), "gpt", "writer.polish"),
])
def test_bad_config_names_the_field(path, value, msg):
    with pytest.raises(config.ConfigError, match=msg):
        config.validate(bad(path, value))


def test_repo_config_is_valid():
    config.load()
