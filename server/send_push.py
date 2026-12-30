"""Sends the waiting messages to the client's phones once, then ends (task P6). On the server a systemd timer runs it
every 5 minutes (deploy/tradebot-push.timer), so each failed message gets its next try 5 minutes later.

    python -m server.send_push

Settings come from the environment: API_DATABASE_URL (the user tradebot_server) and FIREBASE_CREDENTIALS_FILE (the
path of the service-account file, which is never in git).
"""
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Mapping

import firebase_admin
from firebase_admin import credentials, messaging

from core import records

from . import push
from .config import ConfigError, _database_url, _need

TIMEOUT_SECONDS = 20  # the message's database row stays locked while a send waits, so it must not wait long

log = logging.getLogger("tradebot.push")


def settings(env: Mapping[str, str]):
    """(database url, path of the credentials file). The error names the setting and never shows its value."""
    return _database_url(env), _need(env, "FIREBASE_CREDENTIALS_FILE")


class DbBox:
    """The box of server/push.py on the real database."""

    def __init__(self, rec):
        self._rec = rec
        self.next_message = rec.claim_message
        self.sent = rec.message_sent
        self.tried = rec.message_tried
        self.devices = rec.phones
        self.remove_device = rec.remove_phone


class FirebaseSender:
    def __init__(self, app, send=messaging.send):
        self._app, self._send = app, send

    def send(self, installation_id, title, body, data):
        message = messaging.Message(
            fid=installation_id, data=data, notification=messaging.Notification(title=title, body=body),
            # high: a waiting order must not sit until the phone wakes up by itself. After a day it is old news.
            android=messaging.AndroidConfig(priority="high", ttl=push.MAX_AGE))
        try:
            self._send(message, app=self._app)
        except messaging.UnregisteredError:
            raise push.Gone() from None


class _Counting:
    """Passes each send on and counts what came of it."""

    def __init__(self, sender):
        self._sender, self.reached, self.failed = sender, 0, 0

    def send(self, installation_id, title, body, data):
        try:
            self._sender.send(installation_id, title, body, data)
        except push.Gone:
            raise  # the phone is no longer registered: normal, not a failure
        except Exception:
            self.failed += 1
            raise
        self.reached += 1


def run(box, sender, now) -> int:
    """Sends what waits. Returns the exit code: 1 when sends were tried and none got through (a wrong key or Firebase
    down), so that systemd shows the run as failed."""
    counting = _Counting(sender)
    sent = push.send_pending(box, counting, now)
    if sent:
        log.info("sent %d message(s)", sent)
    if counting.failed and not counting.reached:
        log.error("no notification could be sent (%d tries failed)", counting.failed)
        return 1
    return 0


def main(env: Mapping[str, str] = os.environ) -> int:
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    try:
        url, key_file = settings(env)
    except ConfigError as e:
        log.error("%s", e)
        return 2
    try:
        app = firebase_admin.initialize_app(credentials.Certificate(key_file), {"httpTimeout": TIMEOUT_SECONDS})
    except (OSError, ValueError):
        log.error("FIREBASE_CREDENTIALS_FILE cannot be read as a service-account file")
        return 2
    rec = records.Records(url)
    try:
        return run(DbBox(rec), FirebaseSender(app), datetime.now(timezone.utc))
    finally:
        rec.close()


if __name__ == "__main__":
    sys.exit(main())
