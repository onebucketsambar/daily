#!/usr/bin/env python3
"""Build the Daily site and Atom feed from data/YYYY-MM-DD.json.

Site settings come from config.yaml. Issues from 2026-12-21 use the five-section format
defined in daily/schema.py (`sections` is an object). The older list format documented
below still renders until the last such issue ages out (2027-01-03).

Run from anywhere:  python3 build.py
It validates every data file, then regenerates feed.xml, index.html,
archive.html, issues/<date>.html and s/<date>-<slug>.html. Data older than
KEEP_DAYS (relative to the newest data file) is deleted with its pages.

Data file schema (one file per IST date), current format:
{
  "date": "2026-12-19",                       # IST date, matches the file name
  "generated_at": "2026-12-19T02:20:00Z",     # UTC time the issue was written
  "sections": [
    {"slug": "top5", "groups": [{"items": [STORY x up to 5]}]},          # every day
    {"slug": "quick", "groups": [{"items": [QUICK x up to 12]}]},        # every day
    {"slug": "markets", "take": "One-sentence mood.",                    # weekdays after a session
     "table": [{"name": "Nifty 50", "close": "24,512.30", "change": "+0.42%"}],
     "groups": [{"items": [QUICK x up to 2]}]},                          # optional movers
    {"slug": "signal", "groups": [{"items": [SIGNAL x 1]}]},             # every day
    {"slug": "dayidea", "idea": DAYIDEA},                                # Sunday to Friday
    {"slug": "idea", "idea": IDEA},                                      # Saturdays only
    {"slug": "week", "groups": [{"items": [STORY x up to 5]}]}           # Saturdays only
  ]
}
STORY  = {"topic": "Agents", "tag": "upgrade|try|read (optional)", "headline": "...",
          "summary": "2-3 factual sentences.", "why": "One sentence.",
          "source": "Publication", "url": "https://..."}
QUICK  = {"topic": "India", "tag": "(optional)", "headline": "...",
          "summary": "One sentence.", "source": "...", "url": "https://..."}
SIGNAL = {"topic": "Demand", "headline": "What people are asking for",
          "summary": "The evidence, in 1-2 sentences.", "why": "What it could become.",
          "source": "...", "url": "https://..."}
DAYIDEA = {"name", "pitch", "demand", "evidence": [1+ links, first-hand], "who", "pays", "gap", "what"}
IDEA   = {"name", "pitch", "demand" (the evidence people want it),
          "evidence": [{"text", "url"}, ...] (3+ links, at least one first-hand: a thread, post or reviews),
          "who" (who uses it), "pays" (who pays and roughly how much), "gap" (named competitors and
          what they miss), "durable" (why it still matters in two years), "fit" (why it suits the
          reader's skills), "what" (MVP scope), "stack", "first_weekend"}

Older issues (before 2026-12-19) used the sections top3, india, adtech, agents, reads,
releases, headlines, build and week (with an idea); they still render.
"""
import datetime as dt
import html
import json
import pathlib
import re
import sys
import xml.etree.ElementTree as ET

from zoneinfo import ZoneInfo

from daily import config as _config
from daily import schema as _schema

ROOT = pathlib.Path(__file__).resolve().parent
CFG = _config.load(ROOT / "config.yaml")
BASE = CFG["site"]["base_url"].rstrip("/")
TITLE = CFG["site"]["title"]
KEEP_DAYS = CFG["site"]["keep_days"]
TZ = ZoneInfo(CFG["site"]["timezone"])
STRICT_FROM = "2026-12-12"  # issues from this date must give every story a summary and a why
NEW_FROM = "2026-12-20"     # issues from this date must use the Top 5 format (19 Dec may use either)

SECTIONS = {
    # current format
    "top5": "Top 5",
    "quick": "Quick hits",
    "markets": "Markets",
    "signal": "Demand signal",
    "dayidea": "Idea",
    "idea": "Idea of the week",
    "week": "Best of the week",
    # older format
    "top3": "Today in 3",
    "india": "India",
    "adtech": "Ad tech",
    "agents": "Agents & dev tools",
    "reads": "Worth reading",
    "releases": "Releases & security",
    "headlines": "Headlines",
    "build": "Build this",
    # five-section format (2026-12-21 on), see daily/schema.py
    "must_know": "Must know",
    "local": "Bangalore & India",
    "try": "Try this",
    "sports": "Sports",
}
ORDER = ["must_know", "local", "top5", "top3", "quick", "india", "markets", "adtech", "agents", "try", "reads",
         "releases", "headlines", "sports", "signal", "build", "dayidea", "idea", "week"]
LEGACY_MAIN = ["india", "adtech", "agents", "reads", "releases", "headlines"]
NO_WHY = ("markets", "week", "quick")  # sections whose items don't need a why
TAGS = {"upgrade": "Upgrade", "try": "Try", "read": "Read"}
IDEA_FIELDS = [("demand", "Demand"), ("why_now", "Why now"), ("who", "Who it's for"),
               ("pays", "Who pays"), ("gap", "Competition"), ("durable", "Why it lasts"),
               ("fit", "Why you"), ("what", "MVP"), ("stack", "Stack"),
               ("first_weekend", "First weekend"), ("first_hour", "First hour"),
               ("saturday", "Saturday"), ("sunday", "Sunday"), ("done_when", "Done when")]

e = lambda s: html.escape(str(s), quote=True)


# ---------- loading and validation ----------

def fail(msg):
    sys.exit(f"build.py: {msg}")


def load():
    days = []
    for p in sorted((ROOT / "data").glob("*.json")):
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}\.json", p.name):
            continue
        try:
            d = json.loads(p.read_text())
        except json.JSONDecodeError as err:
            fail(f"{p.name}: invalid JSON: {err}")
        if isinstance(d.get("sections"), dict):  # five-section format
            errs = _schema.validate_issue(d, CFG, strict=False)
            if str(d.get("date")) + ".json" != p.name:
                errs.append("'date' must match the file name")
            if errs:
                fail(f"{p.name}: " + "; ".join(errs))
            d = normalize(d)
        else:
            validate(p.name, d)
        days.append(d)
    if not days:
        fail("no data files in data/")
    days.sort(key=lambda d: d["date"], reverse=True)
    return days


def validate(name, d):
    if str(d.get("date")) + ".json" != name:
        fail(f"{name}: 'date' must match the file name")
    try:
        dt.datetime.fromisoformat(d["generated_at"].replace("Z", "+00:00"))
    except Exception:
        fail(f"{name}: 'generated_at' must be an ISO UTC time like 2026-12-11T02:20:00Z")
    new = d["date"] >= NEW_FROM or any(s.get("slug") == "top5" for s in d.get("sections", []))
    seen = set()
    for s in d.get("sections", []):
        slug = s.get("slug")
        if slug not in SECTIONS:
            fail(f"{name}: unknown section slug {slug!r}; use one of {ORDER}")
        if new and slug in ("top3", "india", "adtech", "agents", "reads", "releases", "headlines", "build"):
            fail(f"{name}: {slug!r} is the old format; use top5, quick, markets, signal, idea, week")
        if slug in seen:
            fail(f"{name}: section {slug!r} appears twice")
        seen.add(slug)
        for g in s.get("groups", []):
            if not g.get("items"):
                fail(f"{name}/{slug}: a group has no items")
            for it in g["items"]:
                for k in ("headline", "source", "url"):
                    if not str(it.get(k, "")).strip():
                        fail(f"{name}/{slug}: item missing {k!r}: {it}")
                if not (str(it.get("summary", "")).strip() or str(it.get("why", "")).strip()):
                    fail(f"{name}/{slug}: item needs 'summary': {it['headline']}")
                if (d["date"] >= STRICT_FROM and slug not in NO_WHY
                        and not (str(it.get("summary", "")).strip() and str(it.get("why", "")).strip())):
                    fail(f"{name}/{slug}: item needs both 'summary' and 'why': {it['headline']}")
                if new and slug in ("top5", "quick") and not str(it.get("topic", "")).strip():
                    fail(f"{name}/{slug}: item needs a 'topic': {it['headline']}")
                if not it["url"].startswith(("http://", "https://")):
                    fail(f"{name}/{slug}: bad url {it['url']!r}")
                if it.get("tag") and it["tag"] not in TAGS:
                    fail(f"{name}/{slug}: unknown tag {it['tag']!r}")
        if new and slug == "top5" and len(items_of(s)) > 5:
            fail(f"{name}/top5: at most 5 stories")
        for row in s.get("table", []):
            if not all(str(row.get(k, "")).strip() for k in ("name", "close", "change")):
                fail(f"{name}/{slug}: table rows need name, close and change: {row}")
        idea = s.get("idea")
        if slug == "build" or (slug == "week" and not new):
            if not idea:
                fail(f"{name}/{slug}: needs an 'idea'")
            for k in ("name", "pitch", "why_now", "what", "stack"):
                if not str(idea.get(k, "")).strip():
                    fail(f"{name}/{slug}: idea missing {k!r}")
        if slug == "dayidea":
            if not idea:
                fail(f"{name}/dayidea: needs an 'idea'")
            for k in ("name", "pitch", "demand", "who", "pays", "gap", "what"):
                if not str(idea.get(k, "")).strip():
                    fail(f"{name}/dayidea: idea missing {k!r}")
            ev = idea.get("evidence", [])
            if not ev or not all(str(x.get("url", "")).startswith("http") and x.get("text") for x in ev):
                fail(f"{name}/dayidea: needs at least 1 first-hand 'evidence' link with text and url")
        if slug == "idea":
            if not idea:
                fail(f"{name}/idea: needs an 'idea'")
            for k in ("name", "pitch", "demand", "who", "pays", "gap", "durable", "fit", "what", "stack"):
                if not str(idea.get(k, "")).strip():
                    fail(f"{name}/idea: idea missing {k!r}")
            ev = idea.get("evidence", [])
            need = 3 if d["date"] >= "2026-12-20" else 2
            if len(ev) < need or not all(str(x.get("url", "")).startswith("http") and x.get("text") for x in ev):
                fail(f"{name}/idea: needs at least {need} 'evidence' links, each with text and url "
                     "(at least one first-hand: people asking for it or complaining about the problem)")
        if slug not in ("build", "idea", "dayidea") and not s.get("groups") and not s.get("table"):
            fail(f"{name}/{slug}: needs at least one group of items")


def items_of(s):
    return [i for g in s.get("groups", []) for i in g["items"]]


def normalize(d):
    """Five-section issue -> the internal list-of-sections form the renderers use."""
    out = []
    for k, items in d["sections"].items():
        if k == "idea":
            out.append({"slug": "dayidea", "idea": items[0]})
        elif k == "local":  # Bangalore first, then India, each under its own label
            out.append({"slug": k, "groups": [
                {"label": t.capitalize(), "items": [i for i in items if i["topic"] == t]}
                for t in _schema.LOCAL_TOPICS if any(i["topic"] == t for i in items)]})
        else:
            out.append({"slug": k, "groups": [{"items": items}]})
    return {**d, "sections": out, "five": True}


def story_key(it):
    """Same story = same article URL (or same headline when the URL is just a site root)."""
    url = re.sub(r"[?#].*$", "", it["url"]).rstrip("/").lower()
    if url.count("/") <= 2:  # e.g. https://www.moneycontrol.com
        return "h:" + re.sub(r"\W+", " ", it["headline"]).strip().lower()
    return "u:" + re.sub(r"^https?://(www\.)?", "", url)


def sections_of(day):
    """Sections in display order, with each story shown once: a story in the top
    stories is dropped from later sections, and a story is never repeated. The
    weekly recap keeps its picks, minus today's top stories."""
    by = {s["slug"]: s for s in day.get("sections", [])}
    shown, out = set(), []
    for k in ORDER:
        if k not in by:
            continue
        s = by[k]
        if k in ("top3", "top5", "must_know"):
            shown.update(story_key(i) for i in items_of(s))
            out.append(s)
            continue
        groups = []
        for g in s.get("groups", []):
            items, mine = [], set()
            for it in g["items"]:
                key = story_key(it)
                if key in shown:
                    continue
                items.append(it)
                mine.add(key)
            if k != "week":
                shown.update(mine)
            if items:
                groups.append({**g, "items": items})
        if groups or s.get("table") or s.get("idea"):
            out.append({**s, "groups": groups})
    return out


def nice_date(iso, short=False):
    d = dt.date.fromisoformat(iso)
    return f"{d.day} {d:%b}" if short else f"{d:%A}, {d.day} {d:%B %Y}"


def written_at(day):
    t = dt.datetime.fromisoformat(day["generated_at"].replace("Z", "+00:00")).astimezone(TZ)
    return t.strftime("%H:%M %Z")


def body_text(it):
    """(summary, why) with old-style items (why only) shown as the summary."""
    if it.get("summary"):
        return it["summary"], it.get("why", "")
    return it.get("why", ""), ""


def tag_html(it):
    return f'<span class="tag tag-{it["tag"]}">{TAGS[it["tag"]]}</span>' if it.get("tag") else ""


def src_html(it, cls="src"):
    return f'<a class="{cls}" href="{e(it["url"])}">{e(it["source"])} ↗</a>'


def topic_label(it):
    t = it.get("topic", "")
    return CFG["topics"].get(t, {}).get("label", t)


# ---------- web pages: current format ----------

def web_top5(s, h="h2", label="Top 5"):
    lis = []
    for n, it in enumerate(items_of(s), 1):
        summary, why = body_text(it)
        wim = f'<p class="wim"><b>Why it matters:</b> {e(why)}</p>' if why else ""
        lis.append(f'<li class="t5" id="mk-{n}"><span class="t5-n">{n}</span><div class="t5-body">'
                   f'<p class="topic">{e(topic_label(it))}{tag_html(it)}</p>'
                   f'<h3>{e(it["headline"])}</h3><p class="sum">{e(summary)}</p>{wim}'
                   f'{src_html(it)}</div></li>')
    return (f'<section id="{s["slug"]}" class="top5"><{h} class="lbl">{label}</{h}>'
            f'<ol class="t5-list">{"".join(lis)}</ol></section>')


def web_quick(s, h="h2"):
    lis = "".join(
        f'<li><p class="topic">{e(it.get("topic", ""))}{tag_html(it)}</p>'
        f'<p class="q"><b>{e(it["headline"])}.</b> {e(body_text(it)[0])} {src_html(it)}</p></li>'
        for it in items_of(s))
    return (f'<section id="quick" class="quick"><{h} class="lbl">Quick hits</{h}>'
            f'<ul class="q-list">{lis}</ul></section>')


def web_signal(s, h="h2"):
    out = [f'<section id="signal" class="card signal"><{h} class="lbl">Demand signal</{h}>']
    for it in items_of(s):
        summary, why = body_text(it)
        out.append(f'<p class="sig-h">{e(it["headline"])}</p><p class="sig-b">{e(summary)}</p>'
                   + (f'<p class="sig-b"><b>Could become:</b> {e(why)}</p>' if why else "")
                   + src_html(it))
    out.append("</section>")
    return "".join(out)


def idea_rows(idea):
    rows = []
    for k, lab in IDEA_FIELDS:
        if idea.get(k):
            val = e(idea[k])
            if k == "why_now" and idea.get("why_now_url"):
                val += f' <a href="{e(idea["why_now_url"])}">Source ↗</a>'
            rows.append(f"<dt>{lab}</dt><dd>{val}</dd>")
        if k == "demand" and idea.get("evidence"):
            ev = "".join(f'<li><a href="{e(x["url"])}">{e(x["text"])} ↗</a></li>' for x in idea["evidence"])
            rows.append(f'<dt>Evidence</dt><dd><ul class="ev">{ev}</ul></dd>')
    if idea.get("weekend_plan"):
        rows.append(f"<dt>Plan</dt><dd>{e(idea['weekend_plan'])}</dd>")
    return "".join(rows)


def web_idea(idea, label):
    return (f'<article class="idea"><p class="lbl accent">{label}</p><h3>{e(idea["name"])}</h3>'
            f'<p class="pitch">{e(idea["pitch"])}</p><dl>{idea_rows(idea)}</dl></article>')


def web_idea_week(s, h="h2"):
    return (f'<section id="idea" class="band"><div class="band-row">'
            f'{web_idea(s["idea"], "Idea of the week")}</div></section>')


def web_dayidea(s, h="h2"):
    return (f'<section id="dayidea" class="band"><div class="band-row">'
            f'{web_idea(s["idea"], "Idea")}</div></section>')


def web_week(s, h="h2"):
    lis = "".join(
        f'<li><span class="n">{n}</span><span><b>{e(it["headline"])}.</b> '
        f'{e(body_text(it)[1] or body_text(it)[0])} <a href="{e(it["url"])}">{e(it["source"])} ↗</a></span></li>'
        for n, it in enumerate(items_of(s)[:5], 1))
    if s.get("idea"):  # older format: recap plus weekend project
        return (f'<section id="week" class="band"><p class="lbl">Week in review</p>'
                f'<{h} class="band-title">Five stories that mattered this week</{h}>'
                f'<div class="band-row"><ol class="week">{lis}</ol>'
                f'{web_idea(s["idea"], "Weekend project")}</div></section>')
    return (f'<section id="week" class="band"><p class="lbl">Best of the week</p>'
            f'<{h} class="band-title">Five stories that mattered this week</{h}>'
            f'<div class="band-row"><ol class="week">{lis}</ol></div></section>')


def web_must_know(s, h="h2"):
    return web_top5(s, h, label="Must know")


SPORT_KIND = {"result": "Result", "fixture": "Coming up", "story": "Story"}


def web_card(it):
    c = it["card"]
    meta = f'<p class="sb-meta"><span>{e(c["match"])}</span><span>{SPORT_KIND[it["kind"]]}</span></p>'
    if it["kind"] == "fixture":
        when = dt.date.fromisoformat(it["when"]).strftime("%a %-d %b")
        teams = ' <span class="sb-v">v</span> '.join(e(t["name"]) for t in c["teams"])
        return (f'<li class="sb">{meta}<p class="sb-teams">{teams}</p>'
                f'<p class="sb-when"><b>{when}</b> {e(c.get("time", ""))}</p>'
                f'<p class="sb-note">{src_html(it)}</p></li>')
    rows = "".join(
        f'<div class="sb-row{" win" if i == c.get("winner") else ""}"><span class="sb-team">{e(t["name"])}</span>'
        f'<span class="sb-score">{e(t.get("score", ""))}'
        f'{f"<small>{e(t['overs'])} ov</small>" if t.get("overs") else ""}</span></div>'
        for i, t in enumerate(c["teams"]))
    status = f'<p class="sb-status">{e(c["status"])}</p>' if c.get("status") else ""
    note = f'{e(c["note"])} · ' if c.get("note") else ""
    return f'<li class="sb">{meta}{rows}{status}<p class="sb-note">{note}{src_html(it)}</p></li>'


def web_sports(s, h="h2"):
    lis = []
    for it in items_of(s):
        if it.get("card"):
            lis.append(web_card(it))
            continue
        when = f' · {nice_date(it["when"], short=True)}' if it.get("when") else ""
        lis.append(f'<li><p class="topic">{SPORT_KIND[it["kind"]]}{when}</p>'
                   f'<p class="q"><b>{e(it["headline"])}.</b> {e(it["summary"])} {src_html(it)}</p></li>')
    return (f'<section id="sports" class="quick"><{h} class="lbl">Sports</{h}>'
            f'<ul class="sb-list">{"".join(lis)}</ul></section>')


# ---------- web pages: older format ----------

def web_item(it, anchor=""):
    summary, why = body_text(it)
    wim = f'<p class="wim"><b>Why it matters:</b> {e(why)}</p>' if why else ""
    return (f'<article class="it"{f" id={chr(34)}{anchor}{chr(34)}" if anchor else ""}>{tag_html(it)}<h3 class="hl">{e(it["headline"])}</h3>'
            f'<p class="sum">{e(summary)}</p>{wim}{src_html(it)}</article>')


def local_items(s):
    """Bangalore & India stories in page order, with their group label: [(label, item)]."""
    return [(g["label"], i) for g in s.get("groups", []) for i in g["items"]]


def local_anchor(s, it):
    if s["slug"] != "local":
        return ""
    return f"lc-{[id(i) for _, i in local_items(s)].index(id(it)) + 1}"


def web_brief(secs):
    lis = [f'<li><a href="#mk-{n}">{e(it["headline"])}</a></li>'
           for n, it in enumerate(items_of(secs["must_know"]), 1)] if "must_know" in secs else []
    if "local" in secs:
        lis += [f'<li><a href="#lc-{n}"><span class="brief-tag">{e(label)}</span>{e(it["headline"])}</a></li>'
                for n, (label, it) in enumerate(local_items(secs["local"]), 1)]
    if not lis:
        return ""
    return ('<section class="brief" aria-label="The 30-second version"><p class="lbl">The 30-second version</p>'
            f'<ol>{"".join(lis)}</ol></section>')


def web_std(s, h="h2"):
    out = [f'<section id="{s["slug"]}" class="sec"><{h} class="lbl">{e(SECTIONS[s["slug"]])}</{h}>']
    if s.get("take"):
        out.append(f'<p class="take">{e(s["take"])}</p>')
    for g in s.get("groups", []):
        if g.get("label"):
            out.append(f'<p class="group">{e(g["label"])}</p>')
        out.extend(web_item(i, local_anchor(s, i)) for i in g["items"])
    out.append("</section>")
    return "".join(out)


def web_top3(s, h="h2"):
    arts = []
    for n, it in enumerate(items_of(s)[:3], 1):
        summary, why = body_text(it)
        arts.append(f'<article><span class="num">{n:02d}</span><h3>{e(it["headline"])}</h3>'
                    f'<p>{e(summary)}</p><a href="{e(it["url"])}">{e(it["source"])} ↗</a></article>')
    return (f'<section id="top3" class="top3"><{h} class="lbl">Today in 3</{h}>'
            f'<div class="top3-grid">{"".join(arts)}</div></section>')


def web_markets(s, h="h2"):
    out = [f'<section id="markets" class="card"><{h} class="lbl">Markets</{h}>']
    if s.get("take"):
        out.append(f'<p class="card-take">{e(s["take"])}</p>')
    if s.get("table"):
        rows = []
        for r in s["table"]:
            ch = str(r["change"]).strip()
            cls = "neg" if ch.startswith(("-", "−")) else "pos" if ch.startswith("+") else "flat"
            rows.append(f'<tr><th scope="row">{e(r["name"])}</th><td>{e(r["close"])}</td>'
                        f'<td class="{cls}">{e(ch)}</td></tr>')
        out.append('<p class="note">Previous session close</p><table class="mt"><thead><tr>'
                   '<th scope="col">Index</th><th scope="col">Close</th><th scope="col">Change</th>'
                   f'</tr></thead><tbody>{"".join(rows)}</tbody></table>')
    movers = []
    for it in items_of(s):
        summary, why = body_text(it)
        extra = f" {e(why)}" if why else ""
        movers.append(f'<p class="mover"><b>{e(it["headline"])}</b> {e(summary)}{extra} {src_html(it)}</p>')
    if movers:
        out.append(f'<div class="movers">{"".join(movers)}</div>')
    out.append("</section>")
    return "".join(out)


def web_build(s, h="h2"):
    return (f'<section id="build" class="band"><div class="band-row">'
            f'{web_idea(s["idea"], "Build this")}</div></section>')


RENDER = {"top5": web_top5, "quick": web_quick, "signal": web_signal, "idea": web_idea_week,
          "dayidea": web_dayidea, "must_know": web_must_know, "sports": web_sports,
          "week": web_week, "top3": web_top3, "markets": web_markets, "build": web_build}


def render(s, h="h2"):
    return RENDER.get(s["slug"], web_std)(s, h)


# ---------- page shell ----------

def page(title, body, rel, date_line="", written=""):
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex, nofollow">
<title>{e(title)}</title>
<link rel="stylesheet" href="{rel}assets/style.css">
<link rel="icon" type="image/png" href="{rel}assets/icon.png">
<link rel="apple-touch-icon" href="{rel}assets/icon.png">
<link rel="alternate" type="application/atom+xml" title="{e(TITLE)}" href="{rel}feed.xml">
</head>
<body>
<div class="wrap">
<header class="mast"><a class="brand" href="{rel}index.html">{e(TITLE)}</a>
<div class="mast-r">{f"<span>{e(date_line)}</span>" if date_line else ""}<a href="{rel}archive.html">Archive</a><a href="{rel}feed.xml">RSS</a></div></header>
{body}
<footer class="foot"><span>{e(TITLE)}{f" · written at {e(written)}" if written else ""}</span><span><a href="{rel}archive.html">Archive</a> · <a href="{rel}feed.xml">RSS</a></span></footer>
</div>
</body>
</html>
"""


def issue_body(day):
    secs = {s["slug"]: s for s in sections_of(day)}
    nav = [k for k in ORDER if k in secs and k not in ("top3",)]
    out = ['<nav class="toc" aria-label="Sections">' +
           "".join(f'<a href="#{k}">{e(SECTIONS[k])}</a>' for k in nav) + "</nav>"]
    if day.get("five"):
        out.append(web_brief(secs))
        main = "".join(RENDER.get(k, web_std)(secs[k]) for k in ("must_know", "local", "try", "reads") if k in secs)
        side = web_sports(secs["sports"]) if "sports" in secs else ""
        out.append(f'<div class="cols"><main class="main">{main}</main>'
                   + (f'<aside class="side">{side}</aside>' if side else "") + "</div>")
        if "dayidea" in secs:
            out.append(web_dayidea(secs["dayidea"]))
        return "".join(out)
    if "top5" in secs:  # current format
        main = web_top5(secs["top5"]) + (web_quick(secs["quick"]) if "quick" in secs else "")
        side = "".join(RENDER[k](secs[k]) for k in ("markets", "signal") if k in secs)
        out.append(f'<div class="cols"><main class="main">{main}</main>'
                   + (f'<aside class="side">{side}</aside>' if side else "") + "</div>")
        for k in ("dayidea", "idea", "week"):
            if k in secs:
                out.append(RENDER[k](secs[k]))
        return "".join(out)
    if "top3" in secs:
        out.append(web_top3(secs["top3"]))
    main = "".join(web_std(secs[k]) for k in LEGACY_MAIN if k in secs)
    side = web_markets(secs["markets"]) if "markets" in secs else ""
    out.append(f'<div class="cols"><main class="main">{main}</main>'
               + (f'<aside class="side">{side}</aside>' if side else "") + "</div>")
    for k in ("build", "week"):
        if k in secs:
            out.append(RENDER[k](secs[k]))
    return "".join(out)


def archive_body(days):
    lis = "".join(f'<li><a href="issues/{d["date"]}.html">{nice_date(d["date"])}</a>'
                  f'<span>{len(sections_of(d))} sections</span></li>' for d in days)
    return f'<section class="archive"><h1>Archive</h1><ul>{lis}</ul></section>'


# ---------- feed ----------

def feed_item(it, short=False):
    summary, why = body_text(it)
    topic = topic_label(it)
    tag = TAGS[it["tag"]].upper() if it.get("tag") else ""
    kicker = " · ".join(x for x in (topic.upper(), tag) if x)
    kicker = f"<small><b>{e(kicker)}</b></small><br>" if kicker else ""
    if short:
        return (f'<p>{kicker}<b>{e(it["headline"])}.</b> {e(summary)} '
                f'<a href="{e(it["url"])}">{e(it["source"])}&nbsp;↗</a></p>')
    wim = f'<p><b>Why it matters:</b> {e(why)}</p>' if why else ""
    return (f'<p>{kicker}<b>{e(it["headline"])}</b><br>{e(summary)}</p>{wim}'
            f'<p><a href="{e(it["url"])}">{e(it["source"])} ↗</a></p>')


def feed_content(s, day):
    slug = s["slug"]
    out = []
    if s.get("take"):
        out.append(f"<blockquote><p><i>{e(s['take'])}</i></p></blockquote>")
    if s.get("table"):
        rows = "".join(f'<tr><td>{e(r["name"])}</td><td>{e(r["close"])}</td><td>{e(r["change"])}</td></tr>'
                       for r in s["table"])
        out.append('<table><thead><tr><th align="left">Index</th><th align="left">Close</th>'
                   f'<th align="left">Change</th></tr></thead><tbody>{rows}</tbody></table>')
    short = slug in ("quick", "markets")
    for g in s.get("groups", []):
        if g.get("label"):
            out.append(f"<h3>{e(g['label'])}</h3>")
        out.append(("" if short else "<hr>").join(feed_item(i, short) for i in g["items"]))
    if s.get("idea"):
        idea = s["idea"]
        if slug == "week":
            out.append("<h3>Weekend project</h3>")
        out.append(f"<p><b>{e(idea['name'])}</b><br>{e(idea['pitch'])}</p>")
        for k, label in IDEA_FIELDS:
            if idea.get(k):
                link = (f' <a href="{e(idea["why_now_url"])}">Source ↗</a>'
                        if k == "why_now" and idea.get("why_now_url") else "")
                out.append(f"<p><b>{label}:</b> {e(idea[k])}{link}</p>")
            if k == "demand" and idea.get("evidence"):
                ev = "".join(f'<li><a href="{e(x["url"])}">{e(x["text"])}</a></li>' for x in idea["evidence"])
                out.append(f"<p><b>Evidence:</b></p><ul>{ev}</ul>")
        if idea.get("weekend_plan"):
            out.append(f"<p><b>Plan:</b> {e(idea['weekend_plan'])}</p>")
    out.append(f'<p><small><a href="{BASE}/issues/{day["date"]}.html">Full issue · '
               f'{nice_date(day["date"], short=True)}</a></small></p>')
    return "".join(out)


def summary_of(s):
    if s["slug"] in ("top3", "top5", "must_know"):
        return " · ".join(i["headline"] for i in items_of(s))
    if s["slug"] in ("quick", "sports", "try", "reads", "local"):
        return " · ".join(i["headline"] for i in items_of(s)[:4])
    if s.get("idea"):
        return f'{s["idea"]["name"]}: {s["idea"]["pitch"]}'
    if s.get("take"):
        return s["take"]
    return items_of(s)[0]["headline"] if items_of(s) else SECTIONS[s["slug"]]


def iso(t):
    return t.strftime("%Y-%m-%dT%H:%M:%SZ")


def build_feed(days):
    entries, newest = [], None
    for day in days:
        t0 = dt.datetime.fromisoformat(day["generated_at"].replace("Z", "+00:00"))
        for n, s in enumerate(sections_of(day)):
            t = t0 - dt.timedelta(seconds=n)
            newest = max(newest, t) if newest else t
            title = f'{SECTIONS[s["slug"]]} — {nice_date(day["date"], short=True)}'
            url = f'{BASE}/s/{day["date"]}-{s["slug"]}.html'
            entries.append(f"""  <entry>
    <title>{e(title)}</title>
    <id>urn:daily:{day["date"]}-{s["slug"]}</id>
    <link rel="alternate" type="text/html" href="{url}"/>
    <published>{iso(t)}</published>
    <updated>{iso(t)}</updated>
    <summary>{e(summary_of(s))}</summary>
    <content type="html">{e(feed_content(s, day))}</content>
  </entry>""")
    xml = f"""<?xml version="1.0" encoding="utf-8"?>
<feed xmlns="http://www.w3.org/2005/Atom">
  <title>{e(TITLE)}</title>
  <subtitle>Morning digest</subtitle>
  <id>urn:daily:feed</id>
  <link rel="self" type="application/atom+xml" href="{BASE}/feed.xml"/>
  <link rel="alternate" type="text/html" href="{BASE}/"/>
  <icon>{BASE}/assets/icon.png</icon>
  <logo>{BASE}/assets/icon.png</logo>
  <updated>{iso(newest)}</updated>
  <author><name>{e(TITLE)}</name></author>
{chr(10).join(entries)}
</feed>
"""
    ET.fromstring(xml.encode())  # raises if not well-formed
    return xml


# ---------- main ----------

def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def main():
    days = load()
    cutoff = dt.date.fromisoformat(days[0]["date"]) - dt.timedelta(days=KEEP_DAYS - 1)
    keep = [d for d in days if dt.date.fromisoformat(d["date"]) >= cutoff]
    for d in days:
        if d not in keep:
            (ROOT / "data" / f'{d["date"]}.json').unlink()

    for p in list((ROOT / "issues").glob("*.html")) + list((ROOT / "s").glob("*.html")):
        p.unlink()
    for p in list(ROOT.glob("20??-??-??*.html")) + list((ROOT / "assets").glob("s-*.png")):
        p.unlink()  # leftovers from the first layout

    for d in keep:
        short = nice_date(d["date"], short=True)
        write(ROOT / "issues" / f'{d["date"]}.html',
              page(f"{TITLE} — {short}", issue_body(d), "../", nice_date(d["date"]), written_at(d)))
        for s in sections_of(d):
            body = (f'<p class="crumb"><a href="../issues/{d["date"]}.html#{s["slug"]}">'
                    f'Full issue · {nice_date(d["date"])}</a></p>'
                    f'<div class="solo">{render(s, "h1")}</div>')
            write(ROOT / "s" / f'{d["date"]}-{s["slug"]}.html',
                  page(f'{SECTIONS[s["slug"]]} — {short}', body, "../", nice_date(d["date"]), written_at(d)))

    latest = keep[0]
    write(ROOT / "index.html", page(TITLE, issue_body(latest), "", nice_date(latest["date"]), written_at(latest)))
    write(ROOT / "archive.html", page(f"{TITLE} — Archive", archive_body(keep), ""))
    write(ROOT / "feed.xml", build_feed(keep))
    print(f"built {len(keep)} issue(s); latest {latest['date']} with "
          f"{len(sections_of(latest))} sections")


if __name__ == "__main__":
    main()
