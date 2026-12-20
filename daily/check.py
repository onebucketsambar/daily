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
