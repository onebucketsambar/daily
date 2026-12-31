"""One Gemini pass over the prose of data/D.json. Never fails the run.

  python -m daily.polish D     prints polished | off | skipped: <reason>; always exits 0
"""
import json
import os
import re
import sys
import urllib.request

from daily import ROOT, config

PROSE = {"must_know": ("summary", "why"), "local": ("summary", "why"), "try": ("summary", "why"), "reads": ("summary", "why"),
         "sports": ("summary",), "idea": ("pitch", "fit", "what", "first_weekend", "demand", "who", "pays", "gap")}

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

    # not GEMINI_API_KEY: Paperclip strips AI-provider key names from agent runs
    if not env.get("DAILY_GEMINI_KEY"):
        return skip("DAILY_GEMINI_KEY is not set")
    d = json.loads(path.read_text())
    todo = fields(d)
    items = json.dumps([{"id": i, "text": t} for i, _, _, _, t in todo], ensure_ascii=False)
    try:
        got = {x["id"]: x["text"] for x in call(writer["model"], env["DAILY_GEMINI_KEY"],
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
