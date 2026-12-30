"""The functions of core/records.py that the notification sender calls (task P6). Every call here is made as the
database user tradebot_server, not as the owner, so a missing permission shows up as an error. All data is invented."""
import unittest

import psycopg

import testdb
import test_api_records as ta
from core import records

at = ta.at
SINCE = dict(hours=-24)


class PushBase(ta.ServerBase):
    def message(self, kind="new_order", title="DSE: title", created=None, signal_id=None):
        self.rec.add_message("dse", kind, title, "body", signal_id, created)
        return self.table("messages", "title=%s", (title,))[-1][0]

    def claim(self, server=None, max_tries=5, skip=()):
        return (server or self.srv).claim_message(at(**SINCE), max_tries, skip)

    def next(self, **kw):
        with self.claim(**kw) as m:
            return m

    def row(self, message_id):
        sent, tries = self.table("messages", "id=%s", (message_id,))[0][-2:]
        return sent, tries


class TestClaimMessage(PushBase):
    def test_nothing_waiting_gives_none(self):
        self.assertIsNone(self.next())

    def test_gives_what_the_sender_needs(self):
        order = self.signal()
        first = self.message(signal_id=order)
        self.assertEqual(self.next(), {"id": first, "kind": "new_order", "title": "DSE: title", "body": "body",
                                       "signal_id": order})

    def test_oldest_first_and_skipped_ids_are_left_out(self):
        first, second = self.message(title="one"), self.message(title="two")
        self.assertEqual(self.next()["id"], first)
        self.assertEqual(self.next(skip={first})["id"], second)
        self.assertIsNone(self.next(skip={first, second}))

    def test_a_report_is_never_given(self):
        self.message(kind="report")
        self.assertIsNone(self.next())

    def test_a_message_older_than_the_limit_is_not_given(self):
        self.message(created=at(hours=-25))
        self.assertIsNone(self.next())

    def test_a_sent_message_is_not_given_again(self):
        first = self.message()
        self.srv.message_sent(first, at())
        self.assertIsNotNone(self.row(first)[0])
        self.assertIsNone(self.next())

    def test_each_failed_try_is_counted_and_the_last_one_ends_it(self):
        first = self.message()
        for n in range(1, 4):
            self.srv.message_tried(first)
            self.assertEqual(self.row(first), (None, n))
        self.assertIsNone(self.next(max_tries=3))
        self.assertEqual(self.next(max_tries=4)["id"], first)

    def test_two_senders_at_once_never_hold_the_same_message(self):
        first, second = self.message(title="one"), self.message(title="two")
        other = records.Records(testdb.as_user("tradebot_server"))
        self.addCleanup(other.close)
        other.db.execute("SET lock_timeout = '5s'")  # without SKIP LOCKED the second sender would wait: fail instead
        with self.claim() as a:
            with self.claim(server=other) as b:
                self.assertEqual((a["id"], b["id"]), (first, second))
                with self.claim(server=other, skip={second}) as c:
                    self.assertIsNone(c)

    def test_what_is_written_while_holding_is_saved(self):
        first = self.message()
        with self.claim() as m:
            self.srv.message_sent(m["id"], at())
        self.assertIsNotNone(self.row(first)[0])

    def test_a_sender_that_breaks_off_leaves_the_message_unsent_and_free(self):
        first = self.message()
        with self.assertRaises(KeyboardInterrupt):
            with self.claim() as m:
                self.srv.message_sent(m["id"], at())
                raise KeyboardInterrupt
        self.assertEqual(self.row(first), (None, 0))
        self.assertEqual(self.next()["id"], first)

    def test_the_server_still_cannot_change_the_text(self):
        first = self.message()
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            self.srv.db.execute("UPDATE tradebot.messages SET body='x' WHERE id=%s", (first,))


class TestPhones(PushBase):
    def test_lists_registered_phones(self):
        self.srv.register_device("phone-b", "android")
        self.srv.register_device("phone-a", "android")
        self.assertEqual(self.srv.phones(), ["phone-a", "phone-b"])

    def test_a_removed_phone_is_not_listed_and_its_row_stays(self):
        self.srv.register_device("phone-a", "android")
        self.srv.remove_phone("phone-a")
        self.assertEqual(self.srv.phones(), [])
        self.assertEqual(len(self.table("devices")), 1)

    def test_a_removed_phone_that_registers_again_is_listed_again(self):
        self.srv.register_device("phone-a", "android")
        self.srv.remove_phone("phone-a")
        self.srv.register_device("phone-a", "android")
        self.assertEqual(self.srv.phones(), ["phone-a"])


if __name__ == "__main__":
    unittest.main()
