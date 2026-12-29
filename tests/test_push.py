"""P6 tests: sending the unsent messages to the phones. No Firebase, no internet, no database here: a fake box and a fake
sender stand in. All data is invented."""
import contextlib
import logging
import os
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import push  # noqa: E402

NOW = datetime(2026, 12, 29, 15, 0, tzinfo=timezone(timedelta(hours=6)))


class FakeBox:
    """The messages and devices, with the same promises the database version must keep: a message is held by one sender
    at a time, `report` and old messages are never offered."""

    def __init__(self, messages=(), devices=("phone-1",)):
        self.rows = {m["id"]: dict({"kind": "new_order", "title": "DSE: title", "body": "body", "signal_id": None,
                                    "created": NOW, "sent": None, "tries": 0}, **m) for m in messages}
        self.phones = list(devices)
        self.held = set()
        self.lock = threading.Lock()

    @contextlib.contextmanager
    def next_message(self, since, max_tries, skip):
        with self.lock:
            free = [r for r in self.rows.values() if r["sent"] is None and r["kind"] != "report" and r["created"] >= since
                    and r["tries"] < max_tries and r["id"] not in skip and r["id"] not in self.held]
            row = min(free, key=lambda r: r["id"]) if free else None
            if row:
                self.held.add(row["id"])
        try:
            yield dict(row) if row else None
        finally:
            if row:
                with self.lock:
                    self.held.discard(row["id"])

    def sent(self, message_id, at):
        self.rows[message_id]["sent"] = at

    def tried(self, message_id):
        self.rows[message_id]["tries"] += 1

    def devices(self):
        return list(self.phones)

    def remove_device(self, installation_id):
        self.phones.remove(installation_id)


class FakeSender:
    def __init__(self, fail=(), gone=(), slow=False):
        self.calls, self.fail, self.gone, self.slow = [], set(fail), set(gone), slow

    def send(self, installation_id, title, body, data):
        if self.slow:
            threading.Event().wait(0.02)
        self.calls.append((installation_id, title, body, data))
        if installation_id in self.gone:
            raise push.Gone()
        if installation_id in self.fail:
            raise OSError("network down for " + installation_id)


class TestSending(unittest.TestCase):
    def test_a_message_is_sent_once_and_marked(self):
        box, sender = FakeBox([{"id": 1, "signal_id": "dse-2026-12-29-AAA-BUY"}]), FakeSender()
        self.assertEqual(push.send_pending(box, sender, NOW), 1)
        self.assertEqual(sender.calls, [("phone-1", "DSE: title", "body", {"order_id": "dse-2026-12-29-AAA-BUY"})])
        self.assertEqual(box.rows[1]["sent"], NOW)
        self.assertEqual(push.send_pending(box, sender, NOW), 0)  # never twice after success
        self.assertEqual(len(sender.calls), 1)

    def test_a_message_without_an_order_has_no_data(self):
        box, sender = FakeBox([{"id": 1, "kind": "run_failed"}]), FakeSender()
        push.send_pending(box, sender, NOW)
        self.assertEqual(sender.calls[0][3], {})

    def test_a_report_is_never_sent_even_if_the_box_offers_it(self):
        class Careless(FakeBox):
            @contextlib.contextmanager
            def next_message(self, since, max_tries, skip):
                yield dict(self.rows[1]) if 1 not in skip else None

        box, sender = Careless([{"id": 1, "kind": "report", "body": "total 1234"}]), FakeSender()
        self.assertEqual(push.send_pending(box, sender, NOW), 0)
        self.assertEqual(sender.calls, [])

    def test_old_messages_are_not_sent(self):
        box, sender = FakeBox([{"id": 1, "created": NOW - timedelta(hours=25)}]), FakeSender()
        self.assertEqual(push.send_pending(box, sender, NOW), 0)
        self.assertEqual(sender.calls, [])

    def test_a_failed_send_is_retried_up_to_the_limit_then_left(self):
        box, sender = FakeBox([{"id": 1}]), FakeSender(fail=["phone-1"])
        for _ in range(push.MAX_TRIES + 3):
            self.assertEqual(push.send_pending(box, sender, NOW), 0)
        self.assertEqual((box.rows[1]["sent"], box.rows[1]["tries"], len(sender.calls)), (None, push.MAX_TRIES, push.MAX_TRIES))

    def test_one_good_phone_of_two_is_enough(self):
        box, sender = FakeBox([{"id": 1}], devices=("phone-1", "phone-2")), FakeSender(fail=["phone-2"])
        self.assertEqual(push.send_pending(box, sender, NOW), 1)
        self.assertEqual((box.rows[1]["sent"], box.rows[1]["tries"]), (NOW, 0))

    def test_a_removed_phone_is_marked_and_not_counted_as_a_try(self):
        box, sender = FakeBox([{"id": 1}], devices=("old-phone",)), FakeSender(gone=["old-phone"])
        push.send_pending(box, sender, NOW)
        self.assertEqual((box.devices(), box.rows[1]["sent"], box.rows[1]["tries"]), ([], None, 0))

    def test_with_no_phone_nothing_is_touched(self):
        box, sender = FakeBox([{"id": 1}], devices=()), FakeSender()
        self.assertEqual(push.send_pending(box, sender, NOW), 0)
        self.assertEqual((sender.calls, box.rows[1]["tries"]), ([], 0))

    def test_two_senders_at_once_do_not_send_twice(self):
        box, sender = FakeBox([{"id": i} for i in range(1, 9)]), FakeSender(slow=True)
        threads = [threading.Thread(target=push.send_pending, args=(box, sender, NOW)) for _ in range(2)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        self.assertEqual(len(sender.calls), 8)

    def test_the_log_never_holds_the_phone_id_or_the_error_text(self):
        box, sender = FakeBox([{"id": 1}], devices=("secret-phone-id",)), FakeSender(fail=["secret-phone-id"])
        with self.assertLogs("tradebot.push", level=logging.DEBUG) as logs:
            push.send_pending(box, sender, NOW)
        text = "\n".join(logs.output)
        self.assertNotIn("secret-phone-id", text)
        self.assertNotIn("network down", text)


if __name__ == "__main__":
    unittest.main()
