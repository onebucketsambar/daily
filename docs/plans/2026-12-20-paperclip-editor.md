# Daily on Paperclip: Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to work through this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the claude.ai scheduled task with scripts plus one Paperclip Editor agent. The agent writes a five-section issue each morning from feeds listed in `config.yaml`, then publishes it and DMs the reader on Slack. It runs exactly once a day and sends a notification when it fails.

**Architecture:** Plain Python scripts in `daily/` do the mechanical work:
- read the config and compute the date;
- run a once-a-day guard;
- gather feeds;
- check the schema and the rules;
- build, push and post to Slack;
- run a watchdog.

The Editor agent only chooses, reads and writes. Its instructions are in `prompts/editor.md`. `build.py` keeps its existing renderers for old-format issues and learns the new five-section format.

**Tech Stack:** Python 3.11+ (the board has 3.13), uv, pyyaml, feedparser, pytest, git, Slack Web API (`chat.postMessage`), Gemini API (`generateContent`, free AI Studio key). There are no other dependencies.

**Spec:** `docs/specs/2026-12-20-paperclip-editor-design.md`

---

## File map

| File | Status | Responsibility |
|---|---|---|
| `pyproject.toml` | create | uv project, deps, pytest config |
| `.gitignore` | modify | add `state/`, `work/`, `.venv/` |
| `config.yaml` | create | everything the reader tunes (replaces `site.json`) |
| `site.json` | delete | superseded |
| `daily/__init__.py` | create | `ROOT` path |
| `daily/config.py` | create | load and validate `config.yaml` |
| `daily/dates.py` | create | today's date D in the configured timezone, plus display helpers |
| `daily/guard.py` | create | `state/D.{started,failed,done}` markers, once-a-day guard |
| `daily/schema.py` | create | validate a new-format issue against config (shared by build and check) |
| `daily/gather.py` | create | feeds → `work/D/candidates.json`; `recent_urls`; `--check` mode |
| `daily/check.py` | create | schema + urls-from-candidates + no-recent-repeat |
| `daily/slack.py` | create | `post(token, channel, text)` |
| `daily/publish.py` | create | `run` (build, commit, push, DM, done) and `notify-failure` |
| `daily/watchdog.py` | create | DM when a run started but never finished |
| `daily/polish.py` | create | one Gemini call that rewrites prose fields only; skips cleanly on any problem |
| `build.py` | modify | read config.yaml, render new format, keep legacy, real footer time |
| `prompts/editor.md` | create | the Editor agent's instructions |
| `tests/…` | create | one test file per module plus `tests/fixtures/` |

Run all commands from the repo root `~/github/daily`. The commit author is already set in this clone (`papernews98`). Never add Co-Authored-By lines.

---

### Task 1: Project scaffold

**Files:** create `pyproject.toml`, `daily/__init__.py`, `tests/__init__.py`; modify `.gitignore`

- [ ] **Step 1: Write `pyproject.toml`**

```toml
[project]
name = "daily"
version = "0.1.0"
requires-python = ">=3.11"
dependencies = ["pyyaml>=6", "feedparser>=6"]

[dependency-groups]
dev = ["pytest>=8"]

[tool.pytest.ini_options]
testpaths = ["tests"]

[tool.uv]
package = false
```

- [ ] **Step 2: Write `daily/__init__.py`**

```python
import pathlib

ROOT = pathlib.Path(__file__).resolve().parent.parent
```

Create an empty `tests/__init__.py`.

- [ ] **Step 3: Append the following to `.gitignore`**

```
state/
work/
.venv/
```

- [ ] **Step 4: Sync and confirm pytest runs**

Run: `uv sync && uv run pytest -q`
Expected: `no tests ran`, exit code 5. That is fine at this point.

- [ ] **Step 5: Commit**

```bash
git add pyproject.toml uv.lock daily/__init__.py tests/__init__.py .gitignore
git commit -m "Scaffold uv project for the Paperclip editor"
```

---

### Task 2: config.yaml and daily/config.py

**Files:** create `config.yaml`, `daily/config.py`, `tests/test_config.py`

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_config.py -q`
Expected: FAIL with `ImportError` (no module `daily.config`).

- [ ] **Step 3: Write `daily/config.py`**

```python
"""Load and validate config.yaml: the one file the reader edits."""
import pathlib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from daily import ROOT

SECTION_KEYS = ("must_know", "try", "reads", "idea", "sports")


class ConfigError(Exception):
    pass


def load(path=None):
    path = pathlib.Path(path or ROOT / "config.yaml")
    try:
        cfg = yaml.safe_load(path.read_text())
    except yaml.YAMLError as err:
        raise ConfigError(f"config.yaml: invalid YAML: {err}") from err
    validate(cfg)
    return cfg


def validate(cfg):
    def need(ok, msg):
        if not ok:
            raise ConfigError(f"config.yaml: {msg}")

    need(isinstance(cfg, dict), "must be a mapping")
    site = cfg.get("site") or {}
    for k in ("title", "base_url", "timezone", "keep_days"):
        need(k in site, f"site.{k} is required")
    try:
        ZoneInfo(site["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        need(False, f"site.timezone {site['timezone']!r} is not a known timezone")
    need(isinstance(site["keep_days"], int) and site["keep_days"] > 0, "site.keep_days must be a positive integer")

    secs = cfg.get("sections") or {}
    need(secs, "sections: turn on at least one")
    for k, v in secs.items():
        need(k in SECTION_KEYS, f"sections.{k}: unknown section; use {', '.join(SECTION_KEYS)}")
        need(isinstance(v, dict) and isinstance(v.get("max"), int) and v["max"] > 0,
             f"sections.{k}.max must be a positive integer")
    if "sports" in secs:
        need(secs["sports"].get("feeds"), "sections.sports.feeds: list at least one feed")

    topics = cfg.get("topics") or {}
    need(topics, "topics: list at least one")
    for k, t in topics.items():
        need(isinstance(t, dict) and t.get("label") and t.get("feeds"), f"topics.{k} needs a label and feeds")

    need(isinstance(cfg.get("max_per_source"), int) and cfg["max_per_source"] > 0,
         "max_per_source must be a positive integer")
    writer = cfg.get("writer") or {"polish": "off"}
    need(writer.get("polish") in ("gemini", "off"), "writer.polish must be gemini or off")
    need(writer["polish"] == "off" or writer.get("model"), "writer.model is required when writer.polish is gemini")
    need(str((cfg.get("delivery") or {}).get("slack_user", "")).startswith("U"),
         "delivery.slack_user must be a Slack member ID (starts with U)")
```

- [ ] **Step 4: Write `config.yaml`**

The feed URLs are proposals. Task 6 Step 6 verifies each one with `gather --check`, and any URL that fails is dropped then.

```yaml
site:
  title: Daily
  base_url: https://news.zippyatom.cc
  timezone: Asia/Kolkata
  keep_days: 14

reader: >
  Experienced software engineer in India, working in ad tech (a DSP) and
  building AI agents; Scala, TypeScript, Python. India-first coverage.
  Wants a 5-minute read.

sections:                 # order = page order; remove a block to turn it off
  must_know: {max: 5}
  try:       {max: 3}
  reads:     {max: 2}
  idea:      {max: 1}
  sports:
    max: 3
    focus: India men's and women's teams, IPL, WPL. Results, upcoming fixtures, one story.
    feeds:
      - https://www.espncricinfo.com/rss/content/story/feeds/0.xml
      - https://feeds.bbci.co.uk/sport/cricket/rss.xml

max_per_source: 2         # no single site dominates an issue (counted by web host)

topics:                   # feed must_know / try / reads
  ai_agents:
    label: AI & agents
    feeds:
      - https://simonwillison.net/atom/everything/
      - https://huggingface.co/blog/feed.xml
      - https://openai.com/news/rss.xml
      - https://hnrss.org/frontpage?points=200
  adtech:
    label: Ad tech
    feeds:
      - https://www.adexchanger.com/feed/
      - https://digiday.com/feed/
      - https://ppc.land/rss/
  india_tech:
    label: India
    feeds:
      - https://inc42.com/feed/
      - https://entrackr.com/feed/
      - https://www.medianama.com/feed/
      - https://www.livemint.com/rss/technology
  engineering:
    label: Engineering
    feeds:
      - https://blog.cloudflare.com/rss/
      - https://netflixtechblog.com/feed
      - https://www.databricks.com/feed
      - https://zerodha.tech/index.xml
      - https://lobste.rs/rss
      - https://github.blog/changelog/feed/
  security:
    label: Security
    feeds:
      - https://www.bleepingcomputer.com/feed/
      - https://krebsonsecurity.com/feed/
      - https://feeds.feedburner.com/TheHackersNews

rules:
  never: [US stock market and US economy, partisan outlets, SEO content farms]

writer:
  polish: gemini            # gemini = one Gemini pass rewrites the prose; off = Claude's wording as is
  model: gemini-2.5-flash

delivery:
  slack_user: U0000000000   # replace with your Slack member ID (Task 12)
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `uv run pytest tests/test_config.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add config.yaml daily/config.py tests/test_config.py
git commit -m "config.yaml with validation"
```

---

### Task 3: dates and the once-a-day guard

**Files:** create `daily/dates.py`, `daily/guard.py`, `tests/test_guard.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_guard.py
import datetime as dt

from daily import dates, guard

CFG = {"site": {"timezone": "Asia/Kolkata"}}


def test_today_uses_configured_timezone():
    # 20:00 UTC on the 20th is 01:30 IST on the 21st
    now = dt.datetime(2026, 12, 20, 20, 0, tzinfo=dt.timezone.utc)
    assert dates.today(CFG, now) == "2026-12-21"


def test_nice_date():
    assert dates.nice("2026-12-21") == "Monday, 21 December 2026"


def test_start_only_once(tmp_path):
    assert guard.start("2026-12-21", tmp_path) is True
    assert guard.start("2026-12-21", tmp_path) is False
    assert guard.status("2026-12-21", tmp_path) == {"started"}


def test_mark_and_clear(tmp_path):
    guard.start("2026-12-21", tmp_path)
    guard.mark("2026-12-21", "failed", tmp_path)
    assert guard.status("2026-12-21", tmp_path) == {"started", "failed"}
    guard.clear("2026-12-21", tmp_path)
    assert guard.status("2026-12-21", tmp_path) == set()
    assert guard.start("2026-12-21", tmp_path) is True
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_guard.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Write `daily/dates.py`**

```python
import datetime as dt
from zoneinfo import ZoneInfo


def today(cfg, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.astimezone(ZoneInfo(cfg["site"]["timezone"])).date().isoformat()


def nice(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d:%A}, {d.day} {d:%B %Y}"
```

- [ ] **Step 4: Write `daily/guard.py`**

```python
"""Once-a-day run markers in state/: D.started, D.failed, D.done.

  python -m daily.guard            print today's D; exit 1 if today already started
  python -m daily.guard --clear D  remove D's markers (a deliberate rerun)
"""
import datetime as dt
import sys

from daily import ROOT, config, dates

STATE = ROOT / "state"
KINDS = ("started", "failed", "done")


def _path(D, kind, state):
    return state / f"{D}.{kind}"


def start(D, state=STATE):
    state.mkdir(parents=True, exist_ok=True)
    try:
        with open(_path(D, "started", state), "x") as f:  # atomic: two wakes can't both start
            f.write(dt.datetime.now(dt.timezone.utc).isoformat())
        return True
    except FileExistsError:
        return False


def mark(D, kind, state=STATE):
    state.mkdir(parents=True, exist_ok=True)
    _path(D, kind, state).write_text(dt.datetime.now(dt.timezone.utc).isoformat())


def status(D, state=STATE):
    return {k for k in KINDS if _path(D, k, state).exists()}


def clear(D, state=STATE):
    for k in KINDS:
        _path(D, k, state).unlink(missing_ok=True)


def main(argv):
    if argv[:1] == ["--clear"]:
        D = argv[1] if len(argv) > 1 else dates.today(config.load())
        clear(D)
        print(f"cleared {D}")
        return 0
    D = dates.today(config.load())
    if not start(D):
        print(f"{D} already ran ({', '.join(sorted(status(D)))}); stopping", file=sys.stderr)
        return 1
    print(D)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `uv run pytest tests/test_guard.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add daily/dates.py daily/guard.py tests/test_guard.py
git commit -m "Once-a-day guard with IST date"
```

---

### Task 4: Issue schema

**Files:** create `daily/schema.py`, `tests/test_schema.py`, `tests/fixtures/issue.json`

- [ ] **Step 1: Write the fixture `tests/fixtures/issue.json`**

```json
{
  "date": "2026-12-21",
  "generated_at": "2026-12-21T01:40:00Z",
  "sections": {
    "must_know": [
      {"topic": "ai_agents", "headline": "Model X ships", "summary": "It shipped. It is fast.",
       "why": "Cheaper agents.", "source": "Simon Willison", "url": "https://simonwillison.net/2026/Dec/20/x/"}
    ],
    "try": [
      {"topic": "engineering", "headline": "Tool Y", "summary": "A tool.", "why": "Saves time.",
       "source": "Cloudflare", "url": "https://blog.cloudflare.com/y/"}
    ],
    "idea": [
      {"name": "Z", "pitch": "Do z.", "demand": "People ask.", "who": "Students", "pays": "Parents, 99/mo",
       "gap": "A misses b", "what": "An app.",
       "evidence": [{"text": "Thread asking for z", "url": "https://www.reddit.com/r/india/comments/abc/", "found_by": "search"}]}
    ],
    "sports": [
      {"kind": "fixture", "headline": "India v Australia, 1st Test", "summary": "Starts Friday.",
       "source": "ESPNcricinfo", "url": "https://www.espncricinfo.com/series/x", "found_by": "candidates",
       "when": "2026-12-26"}
    ]
  }
}
```

- [ ] **Step 2: Write the failing tests**

```python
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


def test_idea_needs_evidence():
    assert any("evidence" in e for e in errs(lambda d: d["sections"]["idea"][0].update(evidence=[])))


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
```

- [ ] **Step 3: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_schema.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 4: Write `daily/schema.py`**

```python
"""The new-format issue (data/D.json, `sections` is an object). Used by build.py and check.py."""
import collections
import datetime as dt
import re

FIELDS = {
    "must_know": ("topic", "headline", "summary", "why", "source", "url"),
    "try": ("topic", "headline", "summary", "why", "source", "url"),
    "reads": ("topic", "headline", "summary", "why", "source", "url"),
    "idea": ("name", "pitch", "demand", "who", "pays", "gap", "what"),
    "sports": ("kind", "headline", "summary", "source", "url", "found_by"),
}
KINDS = ("result", "fixture", "story")
FOUND_BY = ("search", "candidates")


def host(url):
    return re.sub(r"^www\.", "", re.sub(r"^https?://", "", url).split("/")[0].lower())


def urls(d):
    """[(section, url, found_by)] for every link in the issue."""
    out = []
    for k, items in d.get("sections", {}).items():
        for it in items:
            if k == "idea":
                out += [(k, ev.get("url", ""), ev.get("found_by", "")) for ev in it.get("evidence", [])]
            else:
                found_by = it.get("found_by", "candidates") if k == "sports" else "candidates"
                out.append((k, it.get("url", ""), found_by))
    return out


def validate_issue(d, cfg, strict=True):
    """strict=False checks structure only (used by build.py for every stored issue, so editing
    config.yaml can't break old issues); strict=True adds the config rules (check.py, today only)."""
    errs = []
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", str(d.get("date", ""))):
        errs.append("date must be YYYY-MM-DD")
    try:
        dt.datetime.fromisoformat(str(d.get("generated_at", "")).replace("Z", "+00:00"))
    except ValueError:
        errs.append("generated_at must be an ISO UTC time like 2026-12-21T01:40:00Z")
    secs = d.get("sections")
    if not isinstance(secs, dict) or not secs:
        return errs + ["sections must be a non-empty object"]

    on = cfg["sections"]
    for k, items in secs.items():
        if k not in FIELDS or (strict and k not in on):
            errs.append(f"{k}: section is unknown or switched off in config.yaml")
            continue
        if not isinstance(items, list) or not items:
            errs.append(f"{k}: must be a non-empty list (leave the section out instead)")
            continue
        if strict and len(items) > on[k]["max"]:
            errs.append(f"{k}: at most {on[k]['max']} items, got {len(items)}")
        for it in items:
            name = it.get("headline") or it.get("name") or "?"
            for f in FIELDS[k]:
                if not str(it.get(f, "")).strip():
                    errs.append(f"{k}: {name!r} is missing {f!r}")
            if strict and k in ("must_know", "try", "reads") and it.get("topic") not in cfg["topics"]:
                errs.append(f"{k}: {name!r} topic {it.get('topic')!r} is not a key in config.yaml topics")
            if k == "sports":
                if it.get("kind") not in KINDS:
                    errs.append(f"sports: {name!r} kind must be one of {KINDS}")
                if it.get("found_by") not in FOUND_BY:
                    errs.append(f"sports: {name!r} found_by must be one of {FOUND_BY}")
                if it.get("kind") == "fixture":
                    try:
                        dt.date.fromisoformat(str(it.get("when", "")))
                    except ValueError:
                        errs.append(f"sports: fixture {name!r} needs 'when' as YYYY-MM-DD")
            if k == "idea":
                ev = it.get("evidence") or []
                if not ev:
                    errs.append(f"idea: {name!r} needs at least one evidence link")
                for x in ev:
                    if not str(x.get("text", "")).strip() or x.get("found_by") not in FOUND_BY:
                        errs.append(f"idea: evidence needs text and found_by {FOUND_BY}: {x}")
    for k, url, _ in urls(d):
        if not str(url).startswith(("http://", "https://")):
            errs.append(f"{k}: bad url {url!r}")

    per_host = collections.Counter(host(u) for k, u, _ in urls(d) if k != "idea")
    for h, n in per_host.items():
        if strict and n > cfg["max_per_source"]:
            errs.append(f"{h}: {n} items, max_per_source is {cfg['max_per_source']}")
    return errs
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `uv run pytest tests/test_schema.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add daily/schema.py tests/test_schema.py tests/fixtures/issue.json
git commit -m "Five-section issue schema"
```

---

### Task 5: Gather feeds

**Files:** create `daily/gather.py`, `tests/test_gather.py`, `tests/fixtures/feed.xml`

- [ ] **Step 1: Write the fixture `tests/fixtures/feed.xml`**

```xml
<?xml version="1.0" encoding="utf-8"?>
<rss version="2.0"><channel><title>Example News</title>
<item><title>Fresh story</title><link>https://example.test/fresh</link>
  <pubDate>Sun, 20 Dec 2026 20:00:00 +0000</pubDate></item>
<item><title>Old story</title><link>https://example.test/old</link>
  <pubDate>Mon, 14 Dec 2026 10:00:00 +0000</pubDate></item>
<item><title>Already used</title><link>https://example.test/used</link>
  <pubDate>Sun, 20 Dec 2026 21:00:00 +0000</pubDate></item>
<item><title>No date</title><link>https://example.test/nodate</link></item>
</channel></rss>
```

- [ ] **Step 2: Write the failing tests**

```python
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
```

- [ ] **Step 3: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_gather.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 4: Write `daily/gather.py`**

```python
"""Fetch every feed in config.yaml into work/D/candidates.json. No LLM.

  python -m daily.gather D          write candidates; exit 1 if there are none
  python -m daily.gather --check    print each feed's item count or error, write nothing
"""
import datetime as dt
import json
import re
import sys
import urllib.request

import feedparser

from daily import ROOT, config, dates

WINDOW = dt.timedelta(hours=36)
RECENT_ISSUES = 3


def fetch(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": "daily-digest/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def norm(url):
    url = re.sub(r"#.*$", "", url.strip()).rstrip("/")
    m = re.match(r"(https?://)([^/]+)(.*)", url)
    return f"{m[1]}{m[2].lower()}{m[3]}" if m else url


def feeds_of(cfg):
    for key, t in cfg["topics"].items():
        for url in t["feeds"]:
            yield url, key
    for url in cfg["sections"].get("sports", {}).get("feeds", []):
        yield url, "sports"


def _urls_in(obj):
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "url" and isinstance(v, str):
                yield v
            else:
                yield from _urls_in(v)
    elif isinstance(obj, list):
        for v in obj:
            yield from _urls_in(v)


def recent_urls(data_dir, D, n=RECENT_ISSUES):
    files = sorted(p for p in data_dir.glob("????-??-??.json") if p.stem < D)[-n:]
    return {norm(u) for p in files for u in _urls_in(json.loads(p.read_text()))}


def parse(raw, bucket, since):
    fp = feedparser.parse(raw)
    source = fp.feed.get("title", "").strip()
    out = []
    for e in fp.entries:
        t = e.get("published_parsed") or e.get("updated_parsed")
        link = e.get("link", "")
        if not t or not link:
            continue  # undated items can't be judged fresh
        published = dt.datetime(*t[:6], tzinfo=dt.timezone.utc)
        if published < since:
            continue
        out.append({"bucket": bucket, "source": source, "title": e.get("title", "").strip(),
                    "url": link, "published": published.isoformat()})
    return out


def gather(cfg, D, now, fetch=fetch, data_dir=ROOT / "data"):
    used = recent_urls(data_dir, D)
    cands, errors, seen = [], [], set()
    for url, bucket in feeds_of(cfg):
        try:
            items = parse(fetch(url), bucket, now - WINDOW)
        except Exception as err:  # one dead feed must not stop the run
            errors.append(f"{url}: {err}")
            continue
        for it in items:
            key = (bucket, norm(it["url"]))
            if norm(it["url"]) in used or key in seen:
                continue
            seen.add(key)
            cands.append(it)
    cands.sort(key=lambda c: c["published"], reverse=True)
    return cands, errors


def main(argv):
    cfg = config.load()
    now = dt.datetime.now(dt.timezone.utc)
    if argv[:1] == ["--check"]:
        for url, bucket in feeds_of(cfg):
            try:
                print(f"{len(parse(fetch(url), bucket, now - WINDOW)):4d}  {bucket:12s} {url}")
            except Exception as err:
                print(f"FAIL  {bucket:12s} {url}: {err}")
        return 0
    D = argv[0] if argv else dates.today(cfg)
    cands, errors = gather(cfg, D, now)
    for e in errors:
        print(f"feed error: {e}", file=sys.stderr)
    out = ROOT / "work" / D / "candidates.json"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(cands, indent=1, ensure_ascii=False))
    print(f"{len(cands)} candidates from {len({c['source'] for c in cands})} sources -> {out}")
    return 0 if cands else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `uv run pytest tests/test_gather.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add daily/gather.py tests/test_gather.py tests/fixtures/feed.xml
git commit -m "Gather candidates from config feeds"
```

---

### Task 6: check.py, plus verifying the real feeds

**Files:** create `daily/check.py`, `tests/test_check.py`; modify `config.yaml` (feeds that fail)

- [ ] **Step 1: Write the failing tests**

```python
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
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_check.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Write `daily/check.py`**

```python
"""Check data/D.json: schema, links came from today's candidates, nothing repeated.

  python -m daily.check D     print problems; exit 1 if any
"""
import json
import sys

from daily import ROOT, config, gather, schema


def check(D, cfg, root=ROOT):
    path = root / "data" / f"{D}.json"
    try:
        d = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as err:
        return [f"{path.name}: {err}"]
    errs = schema.validate_issue(d, cfg)
    if d.get("date") != D:
        errs.append(f"date is {d.get('date')!r}, expected {D}")
    cands = {gather.norm(c["url"]) for c in json.loads((root / "work" / D / "candidates.json").read_text())}
    recent = gather.recent_urls(root / "data", D)
    for k, url, found_by in schema.urls(d):
        if found_by != "search" and gather.norm(url) not in cands:
            errs.append(f"{k}: {url} is not in today's candidates (only idea evidence and sports may be search-found)")
        if gather.norm(url) in recent:
            errs.append(f"{k}: {url} was used in a recent issue")
    return errs


def main(argv):
    errs = check(argv[0], config.load())
    for e in errs:
        print(e)
    print("ok" if not errs else f"{len(errs)} problem(s)")
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 4: Run the tests and confirm they pass**

Run: `uv run pytest tests/test_check.py -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add daily/check.py tests/test_check.py
git commit -m "Check issue links against candidates and recent issues"
```

- [ ] **Step 6: Verify the real feeds (network)**

Run: `uv run python -m daily.gather --check`
For every `FAIL` line, and every feed showing 0 items on a weekday, remove it from `config.yaml` or replace it. To find the correct feed URL, open the site's homepage and look for its RSS link. Rerun until no line says FAIL. Every topic and sports must keep at least one feed.

- [ ] **Step 7: Commit the trimmed feeds**

```bash
git add config.yaml
git commit -m "Keep only feeds that answer"
```

---

### Task 7: build.py reads config.yaml and renders the new format

**Files:** modify `build.py`; delete `site.json`; create `tests/test_build.py`

`build.py` keeps everything for the old format. It gains a config loader, a normaliser that turns the new `sections` object into its internal list form, renderers for the new sections, and a real footer time.

- [ ] **Step 1: Write the failing test**

```python
# tests/test_build.py
import json
import pathlib
import shutil
import subprocess
import sys
import xml.etree.ElementTree as ET

REPO = pathlib.Path(__file__).resolve().parent.parent
FIX = REPO / "tests" / "fixtures"


def make_site(tmp_path):
    for name in ("build.py", "config.yaml"):
        shutil.copy(REPO / name, tmp_path / name)
    shutil.copytree(REPO / "daily", tmp_path / "daily")
    (tmp_path / "data").mkdir()
    issue = json.loads((FIX / "issue.json").read_text())
    issue["sections"]["must_know"][0]["topic"] = next(iter(
        __import__("yaml").safe_load((REPO / "config.yaml").read_text())["topics"]))
    issue["sections"]["try"][0]["topic"] = issue["sections"]["must_know"][0]["topic"]
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(issue))
    shutil.copy(REPO / "data" / "2026-12-19.json", tmp_path / "data")  # legacy Top 5 format
    return tmp_path


def test_builds_new_and_legacy_issues(tmp_path):
    site = make_site(tmp_path)
    r = subprocess.run([sys.executable, "build.py"], cwd=site, capture_output=True, text=True)
    assert r.returncode == 0, r.stdout + r.stderr
    index = (site / "index.html").read_text()
    for text in ("Must know", "Model X ships", "Try this", "Sports", "India v Australia", "Idea", "07:10 IST"):
        assert text in index, text
    assert "7:42" not in index
    assert (site / "issues" / "2026-12-19.html").exists()
    ET.fromstring((site / "feed.xml").read_bytes())
    assert "Must know" in (site / "feed.xml").read_text()


def test_bad_new_issue_fails_with_reason(tmp_path):
    site = make_site(tmp_path)
    p = site / "data" / "2026-12-21.json"
    d = json.loads(p.read_text())
    del d["sections"]["must_know"][0]["why"]
    p.write_text(json.dumps(d))
    r = subprocess.run([sys.executable, "build.py"], cwd=site, capture_output=True, text=True)
    assert r.returncode != 0 and "'why'" in r.stderr
```

Note: the fixture's `generated_at` is 01:40Z, which is 07:10 IST. That is why the test asserts `07:10 IST`.

- [ ] **Step 2: Run the test and confirm it fails**

Run: `uv run pytest tests/test_build.py -q`
Expected: FAIL (build.py reads `site.json` and rejects the dict-shaped `sections`).

- [ ] **Step 3: Replace the config block at the top of `build.py`**

Replace these lines:

```python
ROOT = pathlib.Path(__file__).resolve().parent
CFG = json.loads((ROOT / "site.json").read_text())
BASE = CFG["base_url"].rstrip("/")
TITLE = CFG.get("title", "Daily")
KEEP_DAYS = 14
```

with:

```python
from zoneinfo import ZoneInfo

from daily import config as _config
from daily import schema as _schema

ROOT = pathlib.Path(__file__).resolve().parent
CFG = _config.load(ROOT / "config.yaml")
BASE = CFG["site"]["base_url"].rstrip("/")
TITLE = CFG["site"]["title"]
KEEP_DAYS = CFG["site"]["keep_days"]
TZ = ZoneInfo(CFG["site"]["timezone"])
```

Update the docstring's first paragraph to say that site settings come from `config.yaml`, that new-format issues follow `daily/schema.py`, and that the old-format schema below stays only until 2027-01-03.

- [ ] **Step 4: Add the new sections to `SECTIONS` and `ORDER`**

Add these to `SECTIONS`:

```python
    # five-section format (2026-12-21 on), see daily/schema.py
    "must_know": "Must know",
    "try": "Try this",
    "reads": "Worth reading",
    "sports": "Sports",
```

`reads` already exists as an old-format slug labelled "Worth reading", so the new section reuses both the slug and the label. The two formats never appear in the same issue. `try` goes just before `reads` so that the old issues keep their order. Replace `ORDER` with:

```python
ORDER = ["must_know", "top5", "top3", "quick", "india", "markets", "adtech", "agents", "try", "reads",
         "releases", "headlines", "sports", "signal", "build", "dayidea", "idea", "week"]
```

- [ ] **Step 5: Normalise and validate new-format files in `load()`**

In `load()`, replace `validate(p.name, d)` with:

```python
        if isinstance(d.get("sections"), dict):  # five-section format
            errs = _schema.validate_issue(d, CFG, strict=False)
            if str(d.get("date")) + ".json" != p.name:
                errs.append("'date' must match the file name")
            if errs:
                fail(f"{p.name}: " + "; ".join(errs))
            d = normalize(d)
        else:
            validate(p.name, d)
```

Add this function after `items_of`:

```python
def normalize(d):
    """Five-section issue -> the internal list-of-sections form the renderers use."""
    out = []
    for k, items in d["sections"].items():
        if k == "idea":
            out.append({"slug": "dayidea", "idea": items[0]})
        else:
            out.append({"slug": k, "groups": [{"items": items}]})
    return {**d, "sections": out, "five": True}
```

- [ ] **Step 6: Treat `must_know` like `top5` in `sections_of`**

Change `if k in ("top3", "top5"):` to `if k in ("top3", "top5", "must_know"):`.

- [ ] **Step 7: Show topic labels, add the new renderers, and register them**

Add this after `src_html`:

```python
def topic_label(it):
    t = it.get("topic", "")
    return CFG["topics"].get(t, {}).get("label", t)
```

In `web_top5` and `feed_item`, replace `it.get("topic", "")` with `topic_label(it)`. Then give `web_top5` a `label` parameter:

```python
def web_top5(s, h="h2", label="Top 5"):
```

Use `{label}` in place of the literal `Top 5` in its `<{h}>` element, and `id="{s["slug"]}"` in place of `id="top5"`.

Add this after `web_week`:

```python
def web_must_know(s, h="h2"):
    return web_top5(s, h, label="Must know")


SPORT_KIND = {"result": "Result", "fixture": "Coming up", "story": "Story"}


def web_sports(s, h="h2"):
    lis = []
    for it in items_of(s):
        when = f' · {nice_date(it["when"], short=True)}' if it.get("when") else ""
        lis.append(f'<li><p class="topic">{SPORT_KIND[it["kind"]]}{when}</p>'
                   f'<p class="q"><b>{e(it["headline"])}.</b> {e(it["summary"])} {src_html(it)}</p></li>')
    return (f'<section id="sports" class="quick"><{h} class="lbl">Sports</{h}>'
            f'<ul class="q-list">{"".join(lis)}</ul></section>')
```

Add these entries to the `RENDER` dict: `"must_know": web_must_know, "sports": web_sports`. `try` and `reads` already render through `web_std`, which shows the section label, the summary and "Why it matters".

- [ ] **Step 8: Add the new-format branch to `issue_body`**

The page layout is fixed: Must know, Try and Reads in the main column, Sports in the sidebar, and the Idea band last. The order in `config.yaml` sets the order of the Slack DM. Update the spec's config comment to say so.

At the start of `issue_body`, after the `out = [...]` nav line, add:

```python
    if day.get("five"):
        main = "".join(RENDER.get(k, web_std)(secs[k]) for k in ("must_know", "try", "reads") if k in secs)
        side = web_sports(secs["sports"]) if "sports" in secs else ""
        out.append(f'<div class="cols"><main class="main">{main}</main>'
                   + (f'<aside class="side">{side}</aside>' if side else "") + "</div>")
        if "dayidea" in secs:
            out.append(web_dayidea(secs["dayidea"]))
        return "".join(out)
```

In `web_dayidea`, label the new format "Idea" and keep "Idea of the day" for old issues. The renderer cannot see which format the day uses, so keep it simple: change the label to `"Idea"` for both. Old issues will show "Idea" from now on, which is acceptable.

Update the nav label too: in `SECTIONS`, set `"dayidea": "Idea"`.

- [ ] **Step 9: Feed summary for the new sections**

In `summary_of`, change `if s["slug"] in ("top3", "top5"):` to `if s["slug"] in ("top3", "top5", "must_know"):`, and change `if s["slug"] == "quick":` to `if s["slug"] in ("quick", "sports", "try", "reads"):`.

- [ ] **Step 10: Show the real write time in the footer**

Change the `page` signature to `def page(title, body, rel, date_line="", written=""):`. Then replace the footer's `<span>{e(TITLE)} · written each morning at 7:42 IST</span>` with:

```python
<footer class="foot"><span>{e(TITLE)}{f" · written at {e(written)}" if written else ""}</span><span><a href="{rel}archive.html">Archive</a> · <a href="{rel}feed.xml">RSS</a></span></footer>
```

Add this after `nice_date`:

```python
def written_at(day):
    t = dt.datetime.fromisoformat(day["generated_at"].replace("Z", "+00:00")).astimezone(TZ)
    return t.strftime("%H:%M %Z")
```

In `main()`, pass `written=written_at(d)` to the issue page and each section page, and pass `written=written_at(latest)` to the index page.

- [ ] **Step 11: Delete `site.json`**

Run: `git rm site.json`
Then confirm nothing else reads it: `grep -rn "site.json" --include=*.py .` should print nothing.

- [ ] **Step 12: Run the build tests and the full suite**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 13: Rebuild the real site and confirm nothing changed except the footer**

Run: `uv run python build.py && git status --short && git diff --stat`
Expected: `built N issue(s)`. The diff only touches the generated HTML (the footer text and the "Idea" label). There must be no data deletions beyond the normal `keep_days` pruning.

- [ ] **Step 14: Commit**

```bash
git add build.py tests/test_build.py index.html archive.html feed.xml issues s
git commit -m "build.py: config.yaml, five-section format, real write time"
```

---

### Task 8: Slack and publish

**Files:** create `daily/slack.py`, `daily/publish.py`, `tests/test_publish.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_publish.py
import json

import pytest

from daily import publish
from tests.test_schema import CFG, ISSUE

CFG = {**CFG, "site": {**CFG["site"], "title": "Daily", "base_url": "https://news.test"},
       "delivery": {"slack_user": "U123"}}


class Recorder:
    def __init__(self, fail_on=None):
        self.cmds, self.posts, self.fail_on = [], [], fail_on

    def sh(self, cmd, **kw):
        self.cmds.append(cmd)
        line = " ".join(map(str, cmd))
        if self.fail_on and self.fail_on in line:
            raise publish.subprocess.CalledProcessError(1, cmd, stderr="boom")
        rc = 1 if "diff --cached --quiet" in line else 0  # 1 = there are staged changes to commit
        return publish.subprocess.CompletedProcess(cmd, rc, stdout="", stderr="")

    def post(self, token, channel, text):
        self.posts.append((token, channel, text))


@pytest.fixture
def repo(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(ISSUE))
    return tmp_path


ENV = {"SLACK_BOT_TOKEN": "xoxb-t", "GITHUB_TOKEN": "ghp-t"}


def test_digest_text():
    text = publish.digest_text(ISSUE, CFG)
    assert "Model X ships" in text and "India v Australia" in text and "Z: Do z." in text
    assert "https://news.test/issues/2026-12-21.html" in text


def test_digest_mentions_skipped_polish():
    assert "Polish skipped: quota" in publish.digest_text(ISSUE, CFG, skipped="quota")


def test_run_builds_pushes_posts_and_marks_done(repo):
    r = Recorder()
    publish.run("2026-12-21", CFG, root=repo, sh=r.sh, post=r.post, env=ENV)
    flat = [" ".join(map(str, c)) for c in r.cmds]
    assert any("build.py" in c for c in flat)
    assert any(c.startswith("git add data issues s index.html archive.html feed.xml") for c in flat)
    assert any("git commit" in c and "Digest 2026-12-21" in c for c in flat)
    assert any("push" in c for c in flat)
    assert not any("ghp-t" in c for c in flat)  # token never on the command line
    assert r.posts[0][:2] == ("xoxb-t", "U123")
    assert (repo / "state" / "2026-12-21.done").exists()


def test_dry_run_never_commits_or_pushes(repo):
    r = Recorder()
    publish.run("2026-12-21", CFG, root=repo, sh=r.sh, post=r.post, env=ENV, dry_run=True)
    flat = [" ".join(map(str, c)) for c in r.cmds]
    assert not any("commit" in c or "push" in c for c in flat)
    assert r.posts[0][2].startswith("[dry run]")


def test_rebase_conflict_aborts_and_raises(repo):
    r = Recorder(fail_on="pull")
    with pytest.raises(publish.subprocess.CalledProcessError):
        publish.run("2026-12-21", CFG, root=repo, sh=r.sh, post=r.post, env=ENV)
    assert any("rebase --abort" in " ".join(map(str, c)) for c in r.cmds)
    assert not (repo / "state" / "2026-12-21.done").exists()


def test_notify_failure_posts_and_marks(repo):
    r = Recorder()
    publish.notify_failure("2026-12-21", "gather", "no candidates", CFG, root=repo, post=r.post, env=ENV)
    assert "gather" in r.posts[0][2] and "no candidates" in r.posts[0][2]
    assert (repo / "state" / "2026-12-21.failed").exists()
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_publish.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Write `daily/slack.py`**

```python
import json
import urllib.request


def post(token, channel, text):
    """chat.postMessage; a member ID as channel DMs that user from the bot (needs only chat:write)."""
    req = urllib.request.Request(
        "https://slack.com/api/chat.postMessage",
        data=json.dumps({"channel": channel, "text": text, "unfurl_links": False}).encode(),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json; charset=utf-8"})
    with urllib.request.urlopen(req, timeout=20) as r:
        body = json.loads(r.read())
    if not body.get("ok"):
        raise RuntimeError(f"Slack: {body.get('error')}")
```

- [ ] **Step 4: Write `daily/publish.py`**

```python
"""Publish today's issue, or report a failure. Never retries.

  python -m daily.publish run D [--dry-run]
  python -m daily.publish notify-failure D STEP ERROR
"""
import json
import os
import subprocess
import sys

from daily import ROOT, config, dates, guard, slack

STAGE = ["data", "issues", "s", "index.html", "archive.html", "feed.xml"]
LABELS = {"must_know": "Must know", "try": "Try this", "reads": "Worth reading", "sports": "Sports"}
# git reads the token from the environment at push time; it never lands in .git/config or argv
CRED = ["-c", "credential.helper=",
        "-c", 'credential.helper=!f() { echo username=x-access-token; echo "password=$GITHUB_TOKEN"; }; f']


def digest_text(d, cfg, skipped=""):
    lines = [f"*{cfg['site']['title']} · {dates.nice(d['date'])}*"]
    for k in cfg["sections"]:
        items = d["sections"].get(k)
        if not items:
            continue
        if k == "idea":
            lines.append(f"\n*Idea:* {items[0]['name']}: {items[0]['pitch']}")
            continue
        lines.append(f"\n*{LABELS[k]}*")
        lines += [f"• {it['headline']}" for it in items]
    lines.append(f"\n{cfg['site']['base_url'].rstrip('/')}/issues/{d['date']}.html")
    if skipped:
        lines.append(f"_Polish skipped: {skipped}_")
    return "\n".join(lines)


def run(D, cfg, root=ROOT, sh=subprocess.run, post=slack.post, env=os.environ, dry_run=False):
    git = lambda *a: sh(["git", *a], cwd=root, check=True, capture_output=True, text=True)
    sh([sys.executable, "build.py"], cwd=root, check=True, capture_output=True, text=True)
    if not dry_run:
        git("add", *STAGE)
        if sh(["git", "diff", "--cached", "--quiet"], cwd=root).returncode != 0:
            git("commit", "-m", f"Digest {D}")
        try:
            git(*CRED, "pull", "--rebase", "origin", "main")
        except subprocess.CalledProcessError:
            sh(["git", "rebase", "--abort"], cwd=root)
            raise
        git(*CRED, "push", "origin", "main")
    d = json.loads((root / "data" / f"{D}.json").read_text())
    note = root / "work" / D / "polish_skipped"
    text = digest_text(d, cfg, note.read_text().strip() if note.exists() else "")
    post(env["SLACK_BOT_TOKEN"], cfg["delivery"]["slack_user"], ("[dry run] " if dry_run else "") + text)
    guard.mark(D, "done", root / "state")


def notify_failure(D, step, error, cfg, root=ROOT, post=slack.post, env=os.environ):
    guard.mark(D, "failed", root / "state")
    post(env["SLACK_BOT_TOKEN"], cfg["delivery"]["slack_user"],
         f"Daily {D} failed at *{step}*: {error}\nNo retry. To rerun, tell the Editor \"rerun today\".")


def main(argv):
    cfg = config.load()
    if argv[:1] == ["notify-failure"] and len(argv) >= 4:
        notify_failure(argv[1], argv[2], " ".join(argv[3:]), cfg)
        return 0
    if argv[:1] == ["run"] and len(argv) >= 2:
        D = argv[1]
        try:
            run(D, cfg, dry_run="--dry-run" in argv)
        except Exception as err:
            detail = getattr(err, "stderr", "") or str(err)
            notify_failure(D, "publish", str(detail).strip()[-500:], cfg)
            return 1
        return 0
    print(__doc__, file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 5: Run the tests and confirm they pass**

Run: `uv run pytest tests/test_publish.py -q`
Expected: all pass.

- [ ] **Step 6: Commit**

```bash
git add daily/slack.py daily/publish.py tests/test_publish.py
git commit -m "Publish: build, push, Slack DM; failure notice"
```

---

### Task 9: Watchdog

**Files:** create `daily/watchdog.py`, `tests/test_watchdog.py`

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_watchdog.py
from daily import guard, watchdog


def test_alerts_only_when_started_but_unfinished(tmp_path):
    D = "2026-12-21"
    assert watchdog.should_alert(D, tmp_path) is False          # never started: board down or not 07:00 yet
    guard.start(D, tmp_path)
    assert watchdog.should_alert(D, tmp_path) is True           # died silently
    guard.mark(D, "done", tmp_path)
    assert watchdog.should_alert(D, tmp_path) is False
    guard.clear(D, tmp_path); guard.start(D, tmp_path); guard.mark(D, "failed", tmp_path)
    assert watchdog.should_alert(D, tmp_path) is False          # failure already reported
```

- [ ] **Step 2: Run the test and confirm it fails**

Run: `uv run pytest tests/test_watchdog.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Write `daily/watchdog.py`**

```python
"""Run from cron at 08:30 IST: DM if today's run started but neither finished nor reported a failure."""
import os
import sys

from daily import config, dates, guard, slack


def should_alert(D, state=guard.STATE):
    s = guard.status(D, state)
    return "started" in s and not s & {"done", "failed"}


def main():
    cfg = config.load()
    D = dates.today(cfg)
    if should_alert(D):
        guard.mark(D, "failed")
        slack.post(os.environ["SLACK_BOT_TOKEN"], cfg["delivery"]["slack_user"],
                   f"Daily {D}: the run started but never finished (agent crashed, timed out or ran out of usage). "
                   "No retry. To rerun, tell the Editor \"rerun today\".")
    return 0


if __name__ == "__main__":
    sys.exit(main())
```

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add daily/watchdog.py tests/test_watchdog.py
git commit -m "Watchdog for silent run deaths"
```

---

### Task 9b: Gemini polish

**Files:** create `daily/polish.py`, `tests/test_polish.py`

It rewrites only prose fields: `summary` and `why` in must_know, try, reads and sports, plus the idea's `pitch`, `demand`, `who`, `pays`, `gap` and `what`. Headlines, urls, sources and topics are never sent. The rewrite is rejected, and the whole polish skipped, if any of these hold:
- an id is missing or extra;
- a text is empty;
- a text grew by more than 50%;
- any number in the new text is not in the original. This catches invented figures.

On any problem (no key, an HTTP error, quota, bad JSON, a failed guard), the file stays untouched, the reason goes in `work/D/polish_skipped`, and the script exits 0. The issue is already complete without the polish, so skipping it never fails the run. It runs before check.py and the Checker, so the fact-check covers the final wording.

- [ ] **Step 1: Write the failing tests**

```python
# tests/test_polish.py
import copy
import json

from daily import polish
from tests.test_schema import ISSUE

CFG = {"writer": {"polish": "gemini", "model": "m"}, "reader": "r"}


def setup(tmp_path):
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "2026-12-21.json").write_text(json.dumps(ISSUE))
    return tmp_path


def fake(rewrite):
    def call(model, key, prompt):
        items = json.loads(prompt.split("ITEMS:\n", 1)[1])
        return {"items": [{"id": i["id"], "text": rewrite(i["text"])} for i in items]}
    return call


def run(tmp_path, call, env={"GEMINI_API_KEY": "k"}, cfg=CFG):
    return polish.polish("2026-12-21", cfg, root=tmp_path, call=call, env=env)


def issue(tmp_path):
    return json.loads((tmp_path / "data" / "2026-12-21.json").read_text())


def test_rewrites_prose_only(tmp_path):
    setup(tmp_path)
    assert run(tmp_path, fake(lambda s: s.upper())) == "polished"
    d = issue(tmp_path)
    mk = d["sections"]["must_know"][0]
    assert mk["summary"] == "IT SHIPPED. IT IS FAST." and mk["headline"] == "Model X ships"
    assert d["sections"]["idea"][0]["pitch"] == "DO Z."
    assert d["sections"]["sports"][0]["url"] == ISSUE["sections"]["sports"][0]["url"]


def test_invented_number_skips_and_keeps_file(tmp_path):
    setup(tmp_path)
    before = (tmp_path / "data" / "2026-12-21.json").read_text()
    reason = run(tmp_path, fake(lambda s: s + " Up 40%."))
    assert "40" in reason
    assert (tmp_path / "data" / "2026-12-21.json").read_text() == before
    assert (tmp_path / "work" / "2026-12-21" / "polish_skipped").exists()


def test_error_or_missing_key_skips(tmp_path):
    setup(tmp_path)
    def boom(*a):
        raise OSError("429 quota")
    assert "429" in run(tmp_path, boom)
    assert "GEMINI_API_KEY" in run(tmp_path, fake(str), env={})


def test_off_does_nothing(tmp_path):
    setup(tmp_path)
    cfg = copy.deepcopy(CFG); cfg["writer"]["polish"] = "off"
    assert run(tmp_path, fake(str.upper), cfg=cfg) == "off"
    assert issue(tmp_path) == ISSUE


def test_numbers_guard():
    assert polish.new_numbers("Raised 40 crore in 2026", "In 2026 it raised 40 crore") == set()
    assert polish.new_numbers("Raised 40 crore", "Raised 45 crore") == {"45"}
```

- [ ] **Step 2: Run the tests and confirm they fail**

Run: `uv run pytest tests/test_polish.py -q`
Expected: FAIL with `ImportError`.

- [ ] **Step 3: Write `daily/polish.py`**

```python
"""One Gemini pass over the prose of data/D.json. Never fails the run.

  python -m daily.polish D     prints polished | off | skipped: <reason>; always exits 0
"""
import json
import os
import re
import sys
import urllib.request

from daily import ROOT, config

PROSE = {"must_know": ("summary", "why"), "try": ("summary", "why"), "reads": ("summary", "why"),
         "sports": ("summary",), "idea": ("pitch", "demand", "who", "pays", "gap", "what")}

PROMPT = """You edit a morning news digest for this reader: {reader}
Rewrite each text to be clearer, tighter and more alive, like a sharp colleague talking.
Rules: keep every fact, name and number exactly; add nothing that is not in the text; no hype, no emoji;
never longer than the original by more than a third. Return JSON: {{"items": [{{"id": ..., "text": ...}}]}}
with every id exactly once.
ITEMS:
{items}"""


def gemini(model, key, prompt):
    req = urllib.request.Request(
        f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
        data=json.dumps({"contents": [{"parts": [{"text": prompt}]}],
                         "generationConfig": {"responseMimeType": "application/json", "temperature": 0.4}}).encode(),
        headers={"x-goog-api-key": key, "Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=90) as r:
        body = json.loads(r.read())
    return json.loads(body["candidates"][0]["content"]["parts"][0]["text"])


def new_numbers(old, new):
    nums = lambda s: set(re.findall(r"\d+(?:[.,]\d+)*", s))
    return nums(new) - nums(old)


def fields(d):
    """[(id, section, index, field, text)] for every prose field present."""
    out = []
    for k, names in PROSE.items():
        for i, it in enumerate(d["sections"].get(k, [])):
            for f in names:
                if str(it.get(f, "")).strip():
                    out.append((f"{k}.{i}.{f}", k, i, f, it[f]))
    return out


def polish(D, cfg, root=ROOT, call=gemini, env=os.environ):
    writer = cfg.get("writer") or {"polish": "off"}
    if writer["polish"] == "off":
        return "off"
    path = root / "data" / f"{D}.json"
    skip_file = root / "work" / D / "polish_skipped"

    def skip(reason):
        skip_file.parent.mkdir(parents=True, exist_ok=True)
        skip_file.write_text(reason)
        return f"skipped: {reason}"

    if not env.get("GEMINI_API_KEY"):
        return skip("GEMINI_API_KEY is not set")
    d = json.loads(path.read_text())
    todo = fields(d)
    items = json.dumps([{"id": i, "text": t} for i, _, _, _, t in todo], ensure_ascii=False)
    try:
        got = {x["id"]: x["text"] for x in call(writer["model"], env["GEMINI_API_KEY"],
                                                 PROMPT.format(reader=cfg.get("reader", ""), items=items))["items"]}
    except Exception as err:  # quota, outage, bad JSON: Claude's wording stands
        return skip(f"Gemini call failed: {err}"[:300])
    if set(got) != {i for i, *_ in todo}:
        return skip("Gemini returned a different set of items")
    for i, k, n, f, old in todo:
        new = str(got[i]).strip()
        if not new or len(new) > 1.5 * len(old) + 20:
            return skip(f"{i}: empty or too long")
        if new_numbers(old, new):
            return skip(f"{i}: new numbers {sorted(new_numbers(old, new))}")
        d["sections"][k][n][f] = new
    path.write_text(json.dumps(d, indent=1, ensure_ascii=False))
    skip_file.unlink(missing_ok=True)
    return "polished"


def main(argv):
    print(polish(argv[0], config.load()))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
```

- [ ] **Step 4: Run all tests**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 5: Commit**

```bash
git add daily/polish.py tests/test_polish.py
git commit -m "Gemini prose polish with fact guards"
```

---

### Task 10: The Editor's instructions

**Files:** create `prompts/editor.md`

- [ ] **Step 1: Write `prompts/editor.md`**

````markdown
# Daily: Editor

You write one issue of Daily per day, then publish it. Run every command from the repository root
(`~/work/daily`). If any step below fails, run

    uv run python -m daily.publish notify-failure D <step> "<one-line error>"

and stop. Never retry a step, never improvise a workaround, and never edit code, config.yaml or build.py.

If you were asked to **rerun today**: first run `uv run python -m daily.guard --clear`, then continue below.

Each command runs in a new shell, so shell variables don't carry over. Where these steps say `D`, type the date that step 1
printed, for example `2026-12-21`.

## 1. Guard, then sync
    uv run python -m daily.guard
If this exits non-zero, today has already run: stop now, without notifying anyone. Otherwise it prints today's date D.
    git fetch origin && git reset --hard origin/main
This discards anything an earlier dry run left behind. `state/` and `work/` are git-ignored and survive.

## 2. Gather
    uv run python -m daily.gather D
This writes `work/D/candidates.json`, the only pool of stories you may use. The only exceptions are idea evidence
and sports fixtures, described below.

## 3. Choose and write
Read `config.yaml`. It holds the reader, the sections, their limits, the topics and the rules. Then read the candidates.
- For each section in `config.yaml`, choose up to its `max` items. Fewer, better items beat a full quota, and you can leave
  a section out if nothing earns a place in it.
  - **must_know**: what this reader would be embarrassed not to know.
  - **try**: something concrete to use this week.
  - **reads**: long or deep pieces worth 10 minutes.
  - **sports**: follow `sections.sports.focus`. For fixtures, if no candidate lists them, you may web-search,
    and those items get `"found_by": "search"`.
  - **idea**: one product idea that real people clearly want. Web-search for first-hand evidence, such as threads,
    posts or app-store reviews where people ask for it or complain about the problem. Then search for competitors.
    Mark each evidence link with `"found_by": "search"`.
- Copy every url exactly as it appears in the candidates. Don't tidy or shorten it, or check.py will reject it.
- Open and read every article you choose before you write about it. Every number, name and claim must come from a
  page you read in this run.
- No more than `max_per_source` items from any one site. Respect `rules.never`.
- Write in plain language, like a sharp colleague. Use no hype, no emoji, and nothing about the reader.

Write `data/D.json` in the format defined by `daily/schema.py`, with `generated_at` set to the current UTC time. Always write
the whole file. Never patch an existing one.

## 3b. Polish
    uv run python -m daily.polish D
This always exits 0. Either Gemini rewrote the wording or it was skipped, and both outcomes are fine. Don't undo its wording. If the Checker
later finds that a polished sentence misstates its source, fix the sentence.

## 4. Check
    uv run python -m daily.check D
Fix every problem it reports, then run it again until it prints `ok`.

## 5. Verify
Give `data/D.json` to a fresh sub-agent that has not seen your research. Ask it to open every url and confirm four things:
- the url is the specific article, not a home page;
- it is recent;
- every claim in the item is stated on the page;
- the source name matches the site.

For each flagged item, fix it only if the page supports the fix. Otherwise drop the item. Then run step 4 again. If dropping
leaves the issue without a single must_know item, the run fails with the step `verify`.

## 6. Publish
    uv run python -m daily.publish run D          # add --dry-run while config says so
publish.py notifies on its own failures. When it exits 0, you are done.
````

The `--dry-run` choice lives in the Paperclip routine's task text for the first runs (see Task 12). It does not go in config.

- [ ] **Step 2: Commit**

```bash
git add prompts/editor.md
git commit -m "Editor agent instructions"
```

---

### Task 11: Push the code (user)

The board pulls from GitHub, so the code must be on `main` before setup. Claude's shell can't push.

- [ ] **Step 1: Run the full suite one last time**

Run: `uv run pytest -q`
Expected: all pass.

- [ ] **Step 2: Have the user push from their own terminal**

```bash
cd ~/github/daily && git push origin main
```

**Before pushing, switch off the claude.ai scheduled task.** After this push, its `python3 build.py` call needs pyyaml, which it may not have. If it kept running, it might "fix" the code, and on the go-live morning both writers would collide on the same `data/D.json`. The site stays on its last issue until the Paperclip runs go live.

---

### Task 12: Board setup (user runs; no sudo except where marked)

- [ ] **Step 1: Slack bot token and member ID**

In api.slack.com/apps, open Paperclip, then App Manifest. Add the following and save:

```yaml
features:
  bot_user:
    display_name: Daily
    always_online: false
oauth_config:
  scopes:
    bot:
      - chat:write
```

Keep the existing `user:` scopes and `redirect_urls`. Then go to OAuth & Permissions, click Reinstall to Small Batch Works, and copy the **Bot User OAuth Token** (`xoxb-…`).

In Slack, open your profile, click ⋯, then Copy member ID (`U…`). Put that ID in `config.yaml` under `delivery.slack_user`, commit, and push.

- [ ] **Step 2: GitHub token**

Signed in as papernews98, go to github.com → Settings → Developer settings → Fine-grained tokens → Generate. Set it up as follows:
- Repository access: only `papernews98/daily`.
- Permissions: Contents read and write.
- Expiry: 1 year. Put a reminder in your calendar.

- [ ] **Step 3: Workspace on the board** (in `ssh raspi`)

```bash
sudo -iu paperclip bash -lc '
  curl -LsSf https://astral.sh/uv/install.sh | sh &&
  mkdir -p ~/work && git clone https://github.com/papernews98/daily ~/work/daily &&
  cd ~/work/daily && git config user.name papernews98 &&
  git config user.email papernews98@users.noreply.github.com &&
  ~/.local/bin/uv sync && ~/.local/bin/uv run pytest -q && ~/.local/bin/uv run python -m daily.gather --check'
```

Expected: the tests pass, and every feed shows a count with no FAIL lines.

- [ ] **Step 4: Watchdog cron** (in `ssh raspi`; the board's clock is UTC, so 03:00 UTC is 08:30 IST)

```bash
sudo -iu paperclip bash -lc '
  mkdir -p ~/.config/daily && umask 077 &&
  printf "SLACK_BOT_TOKEN=%s\n" "PASTE-xoxb-TOKEN" > ~/.config/daily/env &&
  (crontab -l 2>/dev/null; echo "0 3 * * * cd ~/work/daily && set -a && . ~/.config/daily/env && set +a && ~/.local/bin/uv run python -m daily.watchdog >> ~/work/watchdog.log 2>&1") | crontab -'
```

Replace `PASTE-xoxb-TOKEN` before running. Note that the token ends up in your shell history, so run `history -d` on that entry afterwards, or paste it with a leading space if `HISTCONTROL=ignorespace` is set.

- [ ] **Step 5: Paperclip agent** (web UI through the tunnel)

1. Create a new agent named **Editor**, using the Claude Code adapter and the default model (Sonnet).
2. Under **Secrets & variables**:
   - add the variable `CLAUDE_CODE_EXECUTABLE=/home/paperclip/.local/bin/claude`;
   - add the secrets `GITHUB_TOKEN`, `SLACK_BOT_TOKEN` and `GEMINI_API_KEY`. Create the Gemini key at aistudio.google.com → Get API key, signed in with your personal Google account. The free tier is enough, because the polish makes one call a day;
   - add the variable `PATH` with `/home/paperclip/.local/bin` prepended, if uv isn't found.
3. Set the working directory or workspace to `/home/paperclip/work/daily`, if the agent settings have that option.
4. Create a routine (schedule) that runs daily at 07:00 Asia/Kolkata. Its task text is: *"Follow prompts/editor.md. Use --dry-run at the publish step."*
5. Turn off retries in the routine's settings, if that setting exists.

- [ ] **Step 6: First dry run, triggered by hand**

Start the routine once now, or tell the Editor: *"Follow prompts/editor.md with --dry-run."* Expected result: a Slack DM from **Daily** that starts with `[dry run]`, and `state/D.done` on the board. Then run `uv run python -m daily.guard --clear` so tomorrow's 07:00 run isn't blocked. Do this through the Editor or with `sudo -iu paperclip`.

---

### Task 13: Go live

- [ ] **Step 1:** After two good dry-run mornings, remove "Use --dry-run" from the routine's task text.
- [ ] **Step 2:** The first live morning should push to `main`, update news.zippyatom.cc, and send a DM without `[dry run]`.
- [ ] **Step 4:** For the first week, check the Claude usage page every day.

Notes:
- GitHub Pages serves the repository root, so `config.yaml`, `prompts/`, `daily/` and `tests/` are publicly readable. None of them holds a secret: the tokens live only on the board, and the Slack member ID is not a credential.
- If a run is still going at 08:30, the watchdog marks it failed and sends a DM, even though it may still publish. If the Slack post fails after a successful push, the run is marked failed although the issue is live. Both cases are rare and visible, so they're accepted.

### Task 14 (on or after 2027-01-04): Remove legacy rendering

- [ ] Every data file now uses the five-section format. Delete the legacy section slugs, the renderers (`web_top3`, `web_markets`, `web_build`, `web_signal`, `web_quick`, `web_idea_week`, `web_week`, `web_std` if nothing else uses it), `validate()` and its constants (`STRICT_FROM`, `NEW_FROM`, `LEGACY_MAIN`, `NO_WHY`), and the old schema in the docstring. Drop the legacy-issue part of `tests/test_build.py`. Run `uv run pytest -q`, then commit.
