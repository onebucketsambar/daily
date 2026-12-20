# tests/test_watchdog.py
from daily import guard, watchdog


def test_alerts_only_when_started_but_unfinished(tmp_path):
    D = "2026-12-21"
    assert watchdog.should_alert(D, tmp_path) is False          # never started: board down or not 07:00 yet
    guard.start(D, tmp_path)
    assert watchdog.should_alert(D, tmp_path) is True           # died silently
    guard.mark(D, "done", tmp_path)
    assert watchdog.should_alert(D, tmp_path) is False
    guard.clear(D, tmp_path); guard.start(D, tmp_path); guard.mark(D, "failed", tmp_path)
    assert watchdog.should_alert(D, tmp_path) is False          # failure already reported
