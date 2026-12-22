"""The new-format issue (data/D.json, `sections` is an object). Used by build.py and check.py."""
import collections
import datetime as dt
import re

FIELDS = {
    "must_know": ("topic", "headline", "summary", "why", "source", "url"),
    "local": ("topic", "headline", "summary", "why", "source", "url"),
    "try": ("topic", "headline", "summary", "why", "source", "url"),
    "reads": ("topic", "headline", "summary", "why", "source", "url"),
    "idea": ("name", "pitch", "demand", "who", "pays", "gap", "what"),
    "sports": ("kind", "headline", "summary", "source", "url", "found_by"),
}
KINDS = ("result", "fixture", "story")
LOCAL_TOPICS = ("bangalore", "india")  # in page order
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


def card_errors(c, kind):
    """The optional scorecard on a sports item: {match, teams: [{name, score?, overs?}] x2,
    winner? (0|1), status (results), note?, time? (fixtures)}."""
    if not isinstance(c, dict):
        return ["must be an object"]
    errs = []
    if not str(c.get("match", "")).strip():
        errs.append("needs 'match', like '3rd ODI · Ahmedabad'")
    teams = c.get("teams")
    if not isinstance(teams, list) or len(teams) != 2 or not all(
            isinstance(t, dict) and str(t.get("name", "")).strip() for t in teams):
        errs.append("needs exactly two teams, each with a 'name'")
    if "winner" in c and c["winner"] not in (0, 1):
        errs.append("'winner' must be 0 or 1 (the index into teams), or left out for a tie or no result")
    if kind == "result" and not str(c.get("status", "")).strip():
        errs.append("a result needs 'status', like 'India won by 9 wickets'")
    return errs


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
            if k == "local" and it.get("topic") not in LOCAL_TOPICS:
                errs.append(f"local: {name!r} topic must be one of {LOCAL_TOPICS}")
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
                if "card" in it:
                    errs += [f"sports: {name!r} card: {x}" for x in card_errors(it["card"], it.get("kind"))]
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
