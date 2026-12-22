"""Load and validate config.yaml: the one file the reader edits."""
import pathlib
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import yaml

from daily import ROOT

SECTION_KEYS = ("must_know", "local", "try", "reads", "idea", "sports")


class ConfigError(Exception):
    pass


def load(path=None):
    path = pathlib.Path(path or ROOT / "config.yaml")
    try:
        cfg = yaml.safe_load(path.read_text())
    except yaml.YAMLError as err:
        raise ConfigError(f"config.yaml: invalid YAML: {err}") from err
    validate(cfg)
    return cfg


def validate(cfg):
    def need(ok, msg):
        if not ok:
            raise ConfigError(f"config.yaml: {msg}")

    need(isinstance(cfg, dict), "must be a mapping")
    site = cfg.get("site") or {}
    for k in ("title", "base_url", "timezone", "keep_days"):
        need(k in site, f"site.{k} is required")
    try:
        ZoneInfo(site["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        need(False, f"site.timezone {site['timezone']!r} is not a known timezone")
    need(isinstance(site["keep_days"], int) and site["keep_days"] > 0, "site.keep_days must be a positive integer")

    secs = cfg.get("sections") or {}
    need(secs, "sections: turn on at least one")
    for k, v in secs.items():
        need(k in SECTION_KEYS, f"sections.{k}: unknown section; use {', '.join(SECTION_KEYS)}")
        need(isinstance(v, dict) and isinstance(v.get("max"), int) and v["max"] > 0,
             f"sections.{k}.max must be a positive integer")
    if "sports" in secs:
        need(secs["sports"].get("feeds"), "sections.sports.feeds: list at least one feed")

    topics = cfg.get("topics") or {}
    need(topics, "topics: list at least one")
    for k, t in topics.items():
        need(isinstance(t, dict) and t.get("label") and t.get("feeds"), f"topics.{k} needs a label and feeds")

    need(isinstance(cfg.get("max_per_source"), int) and cfg["max_per_source"] > 0,
         "max_per_source must be a positive integer")
    writer = cfg.get("writer") or {"polish": "off"}
    need(writer.get("polish") in ("gemini", "off"), "writer.polish must be gemini or off")
    need(writer["polish"] == "off" or writer.get("model"), "writer.model is required when writer.polish is gemini")
    need(str((cfg.get("delivery") or {}).get("slack_user", "")).startswith("U"),
         "delivery.slack_user must be a Slack member ID (starts with U)")
