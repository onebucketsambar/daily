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
PER_FEED = 15  # newest items kept per feed, so one busy feed can't flood the pool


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
            items = sorted(parse(fetch(url), bucket, now - WINDOW), key=lambda i: i["published"], reverse=True)[:PER_FEED]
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
