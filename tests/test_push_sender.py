"""P6: the sender that runs on the server. Firebase is replaced by a stand-in and nothing uses the internet. The
database part runs as tradebot_server. All data is invented."""
import unittest
from unittest import mock
from datetime import datetime, timedelta, timezone

from fastapi.testclient import TestClient
from firebase_admin import messaging

import test_api_records as ta
import test_push as tp
import test_server as ts
import testdb
from core import records
from server import auth, push, send_push
from server.app import create_app
from server.config import load_settings
from server.real_store import RealStore

NOW = datetime.now(timezone.utc)


class TestFirebaseSender(unittest.TestCase):
    def setUp(self):
        self.messages, self.error = [], None

        def fake_send(message, app=None):
            self.messages.append((message, app))
            if self.error:
                raise self.error

        self.sender = send_push.FirebaseSender("the-app", fake_send)

    def test_the_message_goes_to_the_installation_id(self):
        self.sender.send("fid-1", "DSE: title", "body", {"order_id": "dse-2026-12-29-AAA-BUY"})
        [(m, app)] = self.messages
        self.assertEqual((m.fid, m.token, app), ("fid-1", None, "the-app"))
        self.assertEqual((m.notification.title, m.notification.body), ("DSE: title", "body"))
        self.assertEqual(m.data, {"order_id": "dse-2026-12-29-AAA-BUY"})

    def test_it_is_delivered_at_once_and_dropped_after_a_day(self):
        self.sender.send("fid-1", "t", "b", {})
        android = self.messages[0][0].android
        self.assertEqual((android.priority, android.ttl), ("high", push.MAX_AGE))

    def test_an_unregistered_phone_is_reported_as_gone(self):
        self.error = messaging.UnregisteredError("gone")
        with self.assertRaises(push.Gone):
            self.sender.send("fid-1", "t", "b", {})

    def test_other_errors_are_passed_on(self):
        self.error = OSError("network")
        with self.assertRaises(OSError):
            self.sender.send("fid-1", "t", "b", {})


class TestSettings(unittest.TestCase):
    ENV = {"API_DATABASE_URL": "postgresql://tradebot_server@localhost:5432/tradebot",
           "FIREBASE_CREDENTIALS_FILE": "/etc/tradebot/key.json"}

    def test_both_settings_are_read(self):
        self.assertEqual(send_push.settings(self.ENV),
                         (self.ENV["API_DATABASE_URL"], self.ENV["FIREBASE_CREDENTIALS_FILE"]))

    def test_a_missing_setting_is_named(self):
        for name in self.ENV:
            with self.assertRaisesRegex(send_push.ConfigError, name):
                send_push.settings(dict(self.ENV, **{name: " "}))

    def test_only_the_server_database_user_is_accepted_and_the_url_is_not_shown(self):
        url = "postgresql://tradebot_bot:secret-word@localhost:5432/tradebot"
        with self.assertRaises(send_push.ConfigError) as e:
            send_push.settings(dict(self.ENV, API_DATABASE_URL=url))
        self.assertNotIn("secret-word", str(e.exception))


class FakeSender:
    def __init__(self, gone=(), fail=()):
        self.calls, self.gone, self.fail = [], set(gone), set(fail)

    def send(self, installation_id, title, body, data):
        if installation_id in self.gone:
            raise push.Gone()
        if installation_id in self.fail:
            raise OSError("network")
        self.calls.append((installation_id, title, data))


class TestARunThatCannotSend(unittest.TestCase):
    """A wrong key or Firebase down must be noticed: the run ends with an error, so systemd shows it as failed."""

    def run_with(self, sender, phones=("phone-a",), messages=1):
        box = tp.FakeBox([{"id": i} for i in range(1, messages + 1)], devices=phones)
        return send_push.run(box, sender, tp.NOW)

    def test_every_send_failing_is_an_error(self):
        with self.assertLogs("tradebot.push", "ERROR"):
            self.assertEqual(self.run_with(FakeSender(fail={"phone-a"}), messages=2), 1)

    def test_one_phone_reached_is_not_an_error(self):
        self.assertEqual(self.run_with(FakeSender(fail={"phone-a"}), phones=("phone-a", "phone-b")), 0)

    def test_a_phone_that_is_gone_is_not_an_error(self):
        self.assertEqual(self.run_with(FakeSender(gone={"phone-a"})), 0)

    def test_nothing_waiting_is_not_an_error(self):
        self.assertEqual(self.run_with(FakeSender(fail={"phone-a"}), messages=0), 0)


class TestDbBox(ta.ServerBase):
    def message(self, title, kind="new_order"):
        self.rec.add_message("dse", kind, title, "body")

    def rows(self):
        return [(r[3], r[-2] is not None, r[-1]) for r in self.table("messages", "true ORDER BY id")]

    def send(self, sender):
        return push.send_pending(send_push.DbBox(self.srv), sender, NOW + timedelta(minutes=1))

    def test_waiting_messages_are_sent_and_marked_and_reports_stay(self):
        self.srv.register_device("phone-a", "android")
        self.message("one")
        self.message("two", kind="report")
        sender = FakeSender()
        self.assertEqual(self.send(sender), 1)
        self.assertEqual(sender.calls, [("phone-a", "one", {})])
        self.assertEqual([(sent, tries) for _, sent, tries in self.rows()], [(True, 0), (False, 0)])
        self.assertEqual(self.send(sender), 0)

    def test_a_failed_send_counts_a_try_and_a_gone_phone_is_removed(self):
        self.srv.register_device("phone-a", "android")
        self.srv.register_device("phone-b", "android")
        self.message("one")
        self.assertEqual(self.send(FakeSender(gone={"phone-a"}, fail={"phone-b"})), 0)
        self.assertEqual(self.srv.phones(), ["phone-b"])
        self.assertEqual([(sent, tries) for _, sent, tries in self.rows()], [(False, 1)])


class TestLogoutStopsThePhone(ta.ServerBase):
    """POST /v1/logout on the real database: the sender leaves that phone out, until it registers again."""

    def setUp(self):
        super().setUp()
        self.open = lambda: records.Records(testdb.as_user("tradebot_server"))
        clock = ts.Clock()
        self.app = create_app(load_settings(ts.good_env()), RealStore(self.open, clock), now=clock,
                              revoked=auth.DbRevokedTokens(self.open))
        self.client = TestClient(self.app, raise_server_exceptions=False)
        for phone in ("phone-a", "phone-b"):
            self.srv.register_device(phone, "android")

    def bearer(self):
        r = self.client.post("/v1/login", json={"username": ts.USER, "password": ts.PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def send(self, title):
        self.rec.add_message("dse", "new_order", title, "body")
        sender = FakeSender()
        push.send_pending(send_push.DbBox(self.srv), sender, NOW + timedelta(minutes=1))
        return sorted(phone for phone, _, _ in sender.calls)

    def test_the_sender_leaves_the_phone_out_until_it_registers_again(self):
        headers = self.bearer()
        r = self.client.post("/v1/logout", headers=headers, json={"installation_id": "phone-a"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.send("one"), ["phone-b"])
        self.assertEqual(self.client.get("/v1/home", headers=headers).status_code, 401)
        self.client.post("/v1/devices", headers=self.bearer(), json={"installation_id": "phone-a", "platform": "android"})
        self.assertEqual(self.send("two"), ["phone-a", "phone-b"])

    def test_if_the_token_cannot_be_cancelled_the_phone_is_not_removed_either(self):
        headers = self.bearer()
        with mock.patch.object(records.Records, "revoke_token", side_effect=RuntimeError("boom")):
            r = self.client.post("/v1/logout", headers=headers, json={"installation_id": "phone-a"})
        self.assertEqual(r.status_code, 500)
        self.assertEqual(self.srv.phones(), ["phone-a", "phone-b"])

    def test_an_id_the_database_cannot_hold_matches_nothing(self):
        headers = self.bearer()
        r = self.client.post("/v1/logout", headers=headers, json={"installation_id": "phone\x00a"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.srv.phones(), ["phone-a", "phone-b"])
        self.assertEqual(self.client.get("/v1/home", headers=headers).status_code, 401)


if __name__ == "__main__":
    unittest.main()
