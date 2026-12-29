"""Sends the unsent rows of `messages` to the client's phones (task P6).

This file holds the rules only. Where the messages live (the `box`) and how a phone is reached (the `sender`) are passed in:

box.next_message(since, max_tries, skip) -> a context manager giving one unsent message as a dict (id, kind, title, body,
    signal_id) or None. While it is open the message is held, so a second sender cannot take it. `report` rows and rows
    older than `since` are never given, nor those tried `max_tries` times, nor the ids in `skip`.
box.sent(id, at), box.tried(id), box.devices() -> list of installation ids, box.remove_device(id)
sender.send(installation_id, title, body, data) -> raises Gone when the phone is no longer registered

Not wired yet: the database box needs functions in core/records.py (waiting for the lead) and the real sender needs
Firebase.
"""
import logging
from datetime import datetime, timedelta

log = logging.getLogger("tradebot.push")

MAX_TRIES = 5
MAX_AGE = timedelta(hours=24)  # older news is not news: a first start must not flood the phone
NEVER_SEND = ("report",)  # a report holds amounts


class Gone(Exception):
    """This installation id is no longer registered at Firebase."""


def send_pending(box, sender, now: datetime) -> int:
    """Try every waiting message once. Returns how many were sent."""
    if not box.devices():
        return 0  # nothing to send to: the messages stay unsent, without using up their tries
    sent = 0
    seen: set = set()
    while True:
        with box.next_message(now - MAX_AGE, MAX_TRIES, seen) as message:
            if message is None:
                return sent
            seen.add(message["id"])
            if message["kind"] in NEVER_SEND:  # the box must not give it; refused here as well
                continue
            sent += _send_one(box, sender, message, now)


def _send_one(box, sender, message, now) -> int:
    data = {"order_id": message["signal_id"]} if message["signal_id"] else {}
    ok = failed = False
    for installation_id in box.devices():
        try:
            sender.send(installation_id, message["title"], message["body"], data)
            ok = True
        except Gone:
            box.remove_device(installation_id)
            log.info("a phone is no longer registered; removed")
        except Exception as e:  # one failure must not stop the others; the text may hold ids, so only the type is logged
            failed = True
            log.warning("push failed: %s", type(e).__name__)
    if ok:
        box.sent(message["id"], now)
        return 1
    if failed:
        box.tried(message["id"])
    return 0
