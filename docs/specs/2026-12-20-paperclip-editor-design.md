# Daily on Paperclip: design

Date: 2026-12-20. Status: approved in conversation; revised after spec review.

## Why

The digest is written today by a claude.ai scheduled task. It has two problems:

- It stops to ask permission before reading pages, so unattended runs stall.
- It finds stories through web search, which keeps returning the same few sites. In 18–20 Dec,
  Inc42, The Hacker News, PPC Land and AdExchanger supplied most items.

It also isn't read much. The reader wants the digest to come to them, rather than having to go to it.

The old prompt is retired, not ported. This design starts from what the reader wants.

## What the reader gets

One issue per morning (IST), built as today: a static site and Atom feed on GitHub Pages at
news.zippyatom.cc. With it comes a **Slack DM from a bot**, with the headlines and a link.

Five sections. Each one is switched on or off and sized in `config.yaml`:

| Section | Content | Default max |
|---|---|---|
| `must_know` | stories in the reader's areas they shouldn't miss | 5 |
| `try` | a tool, library, model or technique to use | 3 |
| `reads` | long reads and engineering write-ups | 2 |
| `idea` | one product idea, with first-hand demand evidence | 1 |
| `sports` | cricket first: India men's and women's teams, IPL, WPL. Results, fixtures, one story | 3 |

These sections from the old format are dropped: markets, demand signal, idea of the week, and best of the week.
Demand evidence now lives inside `idea`.

## Architecture: scripts gather, the agent edits

Everything mechanical is a script, so it can be tested and never hits a permission prompt. An agent does only the
work that needs judgement.

```
07:00 IST  Paperclip routine wakes the Editor agent (Claude Code)
  0. guard.py     computes D; state/D.started exists → exit 1 → Editor stops (no usage)
  1. gather.py D  config.yaml feeds → work/D/candidates.json (no LLM)
  2. Editor       picks, reads each chosen article, writes data/D.json;
                  web-searches only for idea evidence and sports fixtures
  2b. polish.py D one Gemini call rewrites prose fields only (no new numbers, same items);
                  any problem → keep Claude's wording, note it in the DM, carry on
  3. check.py D   data/D.json vs config and schema
  4. Checker      fresh sub-agent re-opens every link, confirms every fact
  5. publish.py run D   build.py → commit → push → Slack DM → state/D.done
  any failure  →  publish.py notify-failure D <step> <error>: DM, state/D.failed, stop
08:30 IST  watchdog.py (cron, no LLM): D.started but no D.done/D.failed → DM "run died"
```

D is the date in `site.timezone`, written as YYYY-MM-DD. `guard.py` computes it with `zoneinfo`, because the board's clock is UTC.
Every script takes D as an argument, so the scripts never disagree about which day it is.

## config.yaml

`config.yaml` replaces `site.json`. Everything the reader tunes lives here. The prompt reads this file and
hardcodes no editorial rules.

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

sections:                 # order = Slack DM order (page layout is fixed); remove a block to turn it off
  must_know: {max: 5}
  try:       {max: 3}
  reads:     {max: 2}
  idea:      {max: 1}
  sports:
    max: 3
    focus: India men's and women's teams, IPL, WPL. Results, upcoming fixtures, one story.
    feeds: [...]          # sports has its own feeds; topics never feed it

max_per_source: 2         # no single site dominates an issue

topics:                   # feed must_know / try / reads
  ai_agents:   {label: AI & agents, feeds: [...]}
  adtech:      {label: Ad tech,     feeds: [...]}
  india_tech:  {label: India,       feeds: [...]}
  engineering: {label: Engineering, feeds: [...]}
  security:    {label: Security,    feeds: [...]}

rules:
  never: [US stock market and US economy, partisan outlets, SEO content farms]

delivery:
  slack_user: U...        # the reader's Slack member ID; the bot DMs it
```

The first feed lists will be proposed during implementation, starting from the outlets the old
prompt trusted. The reader then trims them. Length is controlled by the section maxima, so there is no word limit.

## Issue schema (data/D.json)

```json
{
  "date": "2026-12-21",
  "generated_at": "2026-12-21T01:40:00Z",
  "sections": {
    "must_know": [ITEM, ...],
    "try":       [ITEM, ...],
    "reads":     [ITEM, ...],
    "idea":      [IDEA],
    "sports":    [SPORT, ...]
  }
}
```

- `ITEM`: `{"topic": "<topics key>", "headline", "summary" (2-3 sentences), "why" (one sentence),
  "source", "url"}`. `topic` is the key from `config.yaml`, and `build.py` shows its label.
- `IDEA`: `{"name", "pitch", "demand", "who", "pays", "gap", "what",
  "evidence": [{"text", "url", "found_by": "search"|"candidates"}, ...]}`. At least one evidence
  link must be first-hand, meaning a thread, a post or reviews.
- `SPORT`: `{"kind": "result"|"fixture"|"story", "headline", "summary", "source", "url",
  "found_by": "search"|"candidates", "when"?}`. `when` is an ISO date and is required for fixtures.
- Sections that are off or empty are left out.

`build.py` validates only the structure of stored issues, so editing `config.yaml` can't break old issues. `check.py` applies the config rules to today's issue only. It checks the following:
- the section keys are known and switched on, and each section is within its max;
- the required fields are present and the urls are http(s);
- each source appears no more than `max_per_source` times across the issue;
- every url, except a `found_by: search` one, is in `work/D/candidates.json`;
- no url was used in the last 3 issues.

## Components

| Unit | What it does | Depends on |
|---|---|---|
| `daily/config.py` | Loads and validates `config.yaml`, and gives a clear error on bad input. | pyyaml |
| `daily/guard.py` | Prints D. Writes `state/D.started`, or exits 1 if it already exists. `--clear D` removes all of D's markers (used for reruns). | config |
| `daily/gather.py` | Fetches every feed with a per-feed timeout, keeps items from the last 36 h, and drops urls used in the last 3 issues. Writes `work/D/candidates.json` with title, source, url, published, and topic or sports. One dead feed is logged, not fatal. Zero candidates in total is fatal. | feedparser, config |
| `prompts/editor.md` | The Editor's instructions: run guard, gather, choose, read, write, check, have the Checker verify, publish. On any failing step, call `notify-failure` and stop. The Checker's findings are fixed when the page supports the fix, otherwise the item is dropped. If no must_know item is left, the run fails. | — |
| `daily/check.py` | Validates the schema and the rules above. | config |
| `build.py` | Renders the new schema and reads site settings from `config.yaml`. See "Old issues". | config |
| `daily/publish.py` | `run D`: build, stage only `data/ issues/ s/ index.html archive.html feed.xml`, commit as papernews98, `pull --rebase`, push, DM, then write `state/D.done`. A rebase conflict aborts the rebase and fails the run; it never resolves the conflict by itself. `notify-failure D step error`: DM and `state/D.failed`. `--dry-run`: build and DM, without committing or pushing. | git, Slack Web API |
| `daily/watchdog.py` | If D has `started` but neither `done` nor `failed`, DM "run died silently". | config, publish |
| `tests/` | pytest | — |

Tooling: a `uv` project, with `pyproject.toml` listing pyyaml, feedparser and pytest. On the board, uv installs into
the paperclip user's home, so it needs no sudo.

`.gitignore` adds `state/` and `work/`. Both stay in the board's working clone only.

### Old issues

`build.py` deletes and re-renders every page on each run. Pages for old-format issues
survive only while their renderers survive. So:

- `build.py` keeps the old-format renderers until the last legacy issue (2026-12-20) ages past
  `keep_days`, which happens on 2027-01-03. The feed and the archive keep listing them until then.
- A follow-up task on or after 2027-01-04 deletes the legacy renderers and the legacy validation. That
  shrinks `build.py` from about 600 lines to about 300.
- The hardcoded "written each morning at 7:42 IST" footer is replaced with the issue's
  `generated_at` time.

## Run once a day, never retry

- `guard.py` writes `state/D.started` before anything else runs. If that file already exists, the run stops
  before fetching anything or using any Claude usage.
- Any failing step sends one DM (`notify-failure`), writes `state/D.failed` and stops. Nothing is
  pushed.
- If the Editor itself dies (it crashes, runs out of usage, or times out), no `notify-failure` is sent. For that case,
  `watchdog.py` runs from the paperclip user's crontab at 08:30 IST and sends the DM.
- The Paperclip routine has retries turned off, where that setting exists. The marker is the backstop.
- A rerun is always the reader's choice. They tell the Editor "rerun today", and it runs `guard.py --clear D`,
  which removes `started`, `failed` and `done`, and then starts over. `data/D.json` is overwritten in full on a rerun.
  It is never patched, so a half-written file can't leak into the new run.
- Known gap: if the board is down at 07:00, nothing can send a notification, and the watchdog can't run either. No DM by about 08:30
  means the board is down. An external dead-man check is out of scope for now.

## On the board

- A Paperclip agent called **Editor**, using the Claude Code adapter with `CLAUDE_CODE_EXECUTABLE` set (as for the
  chief). A routine runs it daily at 07:00 IST. Its workspace is `~paperclip/work/daily`, a clone of this repo.
- Secrets are stored as Paperclip secrets and exposed as environment variables:
  - `GITHUB_TOKEN`: a fine-grained token for the repository papernews98/daily only, with Contents read/write.
    `publish.py` passes it to git through a credential helper that reads the env var. It never goes in the
    remote URL or `.git/config`.
  - `SLACK_BOT_TOKEN`: the bot token of the existing Small Batch Works Slack app, available after adding the
    `chat:write` bot scope and reinstalling the app. It is outgoing only: no events, no socket mode, no public URL.
    The DM is sent with `chat.postMessage(channel=<slack_user>)`, which needs only `chat:write`.
- The watchdog's crontab entry needs the same `SLACK_BOT_TOKEN`. It goes in a file readable only by the
  paperclip user (`~paperclip/.config/daily/env`, mode 600).
- `publish.py` posts the Slack digest using the bot token. The agent doesn't post it through its
  Slack connection. This means the digest needs no "Ask first" approval, and it notifies the phone, which a user
  token posting to its own DM does not.

## Testing and rollout

- Unit tests cover config validation, guard and its markers, gather on saved fixture feeds (no network),
  the check.py rules, the watchdog decision, and build rendering a sample issue in both the new and legacy formats.
  No test calls an LLM, a live feed or Slack.
- The first runs use `publish.py run --dry-run`, which builds and sends the DM but doesn't push. After two good mornings, the runs go live.
- The claude.ai scheduled task is switched off before the new code is pushed, so two writers never collide.
- Watch the Claude usage page for the first week. Usage is expected to be close to today's: one Editor
  and one Checker per day.

## Gemini polish

`writer.polish: gemini` (or `off`) in `config.yaml`, with `writer.model`. A free AI Studio key is stored as the `GEMINI_API_KEY`
secret. One API call a day, about 10k tokens. It only sees prose fields: never headlines, urls, sources or topics.
The result is rejected if items are missing, a text is empty or too long, or it contains a number that is not in the original.
Skipping is never a failure: the DM says "polish skipped: <reason>". It runs before check.py and the Checker,
so the fact-check covers the final wording. On the free tier, Google may use the text to improve its models.
That's acceptable for public news summaries.

## Out of scope

Markets, the weekly sections, an external dead-man check, multiple reporter agents, and Slack
conversations with the Editor (that needs a bot that receives messages, which is a separate decision).
