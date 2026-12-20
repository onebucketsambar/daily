"""One Gemini pass over the prose of data/D.json. Never fails the run.

  python -m daily.polish D     prints polished | off | skipped: <reason>; always exits 0
"""
import json
import pathlib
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


# shortcut: Paperclip doesn't inject this one secret into runs (2026-12-20); drop the fallback once it does.
ENV_FILE = pathlib.Path.home() / ".config" / "daily" / "env"


def key_from(env, env_file):
    if env.get("GEMINI_API_KEY"):
        return env["GEMINI_API_KEY"]
    if env_file.exists():
        for line in env_file.read_text().splitlines():
            name, _, value = line.partition("=")
            if name.strip() == "GEMINI_API_KEY":
                return value.strip()
    return ""


def polish(D, cfg, root=ROOT, call=gemini, env=os.environ, env_file=ENV_FILE):
    writer = cfg.get("writer") or {"polish": "off"}
    if writer["polish"] == "off":
        return "off"
    path = root / "data" / f"{D}.json"
    skip_file = root / "work" / D / "polish_skipped"

    def skip(reason):
        skip_file.parent.mkdir(parents=True, exist_ok=True)
        skip_file.write_text(reason)
        return f"skipped: {reason}"

    key = key_from(env, env_file)
    if not key:
        return skip("GEMINI_API_KEY is not set")
    d = json.loads(path.read_text())
    todo = fields(d)
    items = json.dumps([{"id": i, "text": t} for i, _, _, _, t in todo], ensure_ascii=False)
    try:
        got = {x["id"]: x["text"] for x in call(writer["model"], key,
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
