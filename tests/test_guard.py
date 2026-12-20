# tests/test_guard.py
import datetime as dt

from daily import dates, guard

CFG = {"site": {"timezone": "Asia/Kolkata"}}


def test_today_uses_configured_timezone():
    # 20:00 UTC on the 20th is 01:30 IST on the 21st
    now = dt.datetime(2026, 12, 20, 20, 0, tzinfo=dt.timezone.utc)
    assert dates.today(CFG, now) == "2026-12-21"


def test_nice_date():
    assert dates.nice("2026-12-21") == "Monday, 21 December 2026"


def test_start_only_once(tmp_path):
    assert guard.start("2026-12-21", tmp_path) is True
    assert guard.start("2026-12-21", tmp_path) is False
    assert guard.status("2026-12-21", tmp_path) == {"started"}


def test_mark_and_clear(tmp_path):
    guard.start("2026-12-21", tmp_path)
    guard.mark("2026-12-21", "failed", tmp_path)
    assert guard.status("2026-12-21", tmp_path) == {"started", "failed"}
    guard.clear("2026-12-21", tmp_path)
    assert guard.status("2026-12-21", tmp_path) == set()
    assert guard.start("2026-12-21", tmp_path) is True
