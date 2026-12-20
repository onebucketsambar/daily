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
