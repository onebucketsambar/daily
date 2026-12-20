import datetime as dt
from zoneinfo import ZoneInfo


def today(cfg, now=None):
    now = now or dt.datetime.now(dt.timezone.utc)
    return now.astimezone(ZoneInfo(cfg["site"]["timezone"])).date().isoformat()


def nice(iso):
    d = dt.date.fromisoformat(iso)
    return f"{d:%A}, {d.day} {d:%B %Y}"


def short(iso):
    return dt.date.fromisoformat(iso).strftime("%a %-d %b")
