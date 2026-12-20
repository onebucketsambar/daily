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
