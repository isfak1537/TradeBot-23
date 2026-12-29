"""Tells the client when a trading day passed without a good daily run."""
from datetime import time, timedelta

from core import notify, signals

TITLE = "আজকের হিসাব হয়নি"
BODY = "আজ bot-এর দৈনিক হিসাব শেষ হয়নি। দলনেতাকে জানান।"  # not the text of a failed run: this one is written once a day


def check(cfg, records, now):
    """One run_failed message per market and day, on a trading day without a good daily run. Returns True when written."""
    opens = time.fromisoformat(cfg["opens"]) if "opens" in cfg else None
    local = now.astimezone(opens.tzinfo if opens else notify.DHAKA)
    mode = cfg.get("mode", "off")
    if mode == "off" or signals.WEEKDAYS[local.weekday()] not in cfg.get("trading_days", signals.WEEKDAYS):
        return False
    start = local.replace(hour=0, minute=0, second=0, microsecond=0)
    end = start + timedelta(days=1)
    box = notify.Outbox(records, cfg, paper=mode == "paper", now=now)
    with records.transaction():
        records.lock_watchdog(cfg["name"])
        if records.daily_run_done(cfg["name"], start, end) or \
                records.message_between(cfg["name"], "run_failed", BODY, start, end):
            return False
        box.add("run_failed", TITLE, BODY)
    box.flush()
    return True
