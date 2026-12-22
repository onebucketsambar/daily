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
LABELS = {"must_know": "Must know", "local": "Bangalore & India", "try": "Try this", "reads": "Worth reading", "sports": "Sports"}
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
        lines += [f"• {it['headline']}" + (f" ({dates.short(it['when'])})" if it.get("when") else "") for it in items]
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
