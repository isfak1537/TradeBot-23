"""The functions of core/records.py that the app's server calls (task P5). Every call here is made as the database
user tradebot_server, not as the owner, so a missing permission shows up as an error."""
import hashlib
import threading
import unittest
from datetime import date, datetime, timedelta, timezone

import psycopg

import test_core as tc
import test_executor as te
import testdb
from core import records


def at(**kw):
    return datetime.now(timezone.utc) + timedelta(**kw)


class ServerBase(tc.DBBase):
    def setUp(self):
        super().setUp()
        self.srv = records.Records(testdb.as_user("tradebot_server"))
        self.addCleanup(self.srv.close)

    def signal(self, symbol="AAA", side="BUY", **more):
        row = te.signal(symbol=symbol, side=side, needs_confirm=True, **more)
        self.rec.add_signal(row)
        return row["id"]

    def table(self, name, where="true", params=()):
        """Read as the owner of the test, whatever the server may see."""
        with testdb.connect(testdb.as_user("tradebot_owner")) as c:
            c.execute("SET search_path TO tradebot")
            return c.execute(f"SELECT * FROM {name} WHERE {where}", params).fetchall()


class TestCapitalLimit(ServerBase):
    def test_the_client_limit_works_as_the_server_user_and_is_written_as_client(self):
        self.srv.set_capital_limit("dse", 50000, set_by="client")
        self.assertEqual(self.srv.capital_limit("dse"), 50000)
        rows = self.table("capital_limits")
        self.assertEqual([(r[1], float(r[2]), r[3]) for r in rows], [("dse", 50000.0, "client")])

    def test_the_lead_limit_still_says_lead(self):
        self.rec.set_capital_limit("dse", 70000)
        self.assertEqual([r[3] for r in self.table("capital_limits")], ["lead"])

    def test_the_server_cannot_write_a_limit_as_lead(self):
        with self.assertRaises(psycopg.errors.InsufficientPrivilege):
            self.srv.set_capital_limit("dse", 50000, set_by="lead")


class TestLastDailyRun(ServerBase):
    def test_none_before_any_run(self):
        self.assertIsNone(self.srv.last_daily_run("dse"))

    def test_the_newest_daily_run_not_a_news_run(self):
        a = self.rec.start_run("daily", "dse")
        self.rec.finish_run(a, True, "")
        b = self.rec.start_run("news", "dse")
        self.rec.finish_run(b, False, "news failed")
        run = self.srv.last_daily_run("dse")
        self.assertTrue(run["ok"])
        self.assertEqual(run["message"], "")
        self.assertIsNotNone(run["finished"])

    def test_a_run_that_did_not_finish_is_not_a_good_run(self):
        self.rec.start_run("daily", "dse")
        run = self.srv.last_daily_run("dse")
        self.assertFalse(run["ok"])
        self.assertIsNone(run["finished"])

    def test_other_markets_are_not_mixed_in(self):
        self.rec.finish_run(self.rec.start_run("daily", "cse"), True, "")
        self.assertIsNone(self.srv.last_daily_run("dse"))


class TestOrderDetails(ServerBase):
    def test_decision_suggestion_news_and_skip_reason_of_a_signal(self):
        sid = self.signal()
        now = at()
        n1 = self.rec.save_news("dse", "AAA", {"headline": "Example", "event": "earnings", "direction": "good",
                                               "url": "https://example.com/a", "published": date(2026, 12, 14)}, now)
        self.rec.put_decision(sid, "warn", "Example reason", [n1])
        self.rec.add_suggestion("dse", "AAA", sid, "caution", "Example opinion", ["https://example.com/a"])
        d = self.srv.decision(sid)
        self.assertEqual((d["result"], d["reason"], d["news_ids"]), ("warn", "Example reason", [n1]))
        s = self.srv.newest_suggestion(sid)
        self.assertEqual((s["stance"], s["text"], s["urls"]), ("caution", "Example opinion", ["https://example.com/a"]))
        news = self.srv.news_by_ids([n1])
        self.assertEqual([(n["id"], n["headline"]) for n in news], [(n1, "Example")])

    def test_nothing_saved_gives_none_and_no_rows(self):
        sid = self.signal()
        self.assertIsNone(self.srv.decision(sid))
        self.assertIsNone(self.srv.newest_suggestion(sid))
        self.assertEqual(self.srv.news_by_ids([]), [])
        self.assertIsNone(self.srv.latest_skip(sid))

    def test_the_newest_suggestion_wins(self):
        sid = self.signal()
        self.rec.add_suggestion("dse", "AAA", sid, "neutral", "First", [])
        self.rec.add_suggestion("dse", "AAA", sid, "caution", "Second", [])
        self.assertEqual(self.srv.newest_suggestion(sid)["text"], "Second")

    def test_the_latest_skip_reason(self):
        sid = self.signal()
        self.srv.answer(sid, "skipped", reason="first reason")
        self.srv.answer(sid, "skipped", reason="second reason")
        self.assertEqual(self.srv.latest_skip(sid), "second reason")


class TestAnswer(ServerBase):
    def test_filled_writes_the_answer_and_the_signal_together(self):
        sid = self.signal(qty=10)
        row = self.srv.answer(sid, "filled", qty=8, price=101.5)
        self.assertEqual((row["state"], float(row["filled_qty"]), float(row["filled_price"])), ("filled", 8.0, 101.5))
        conf = self.table("confirmations", "signal_id=%s", (sid,))
        self.assertEqual([(c[2], float(c[3]), float(c[4])) for c in conf], [("filled", 8.0, 101.5)])

    def test_placed_and_skipped(self):
        a, b = self.signal("AAA"), self.signal("BBB")
        self.assertEqual(self.srv.answer(a, "placed")["state"], "placed")
        r = self.srv.answer(b, "skipped", reason="changed my mind")
        self.assertEqual((r["state"], float(r["filled_qty"]), r["filled_price"]), ("skipped", 0.0, None))

    def test_a_skip_after_a_fill_clears_the_quantity_and_price(self):
        sid = self.signal()
        self.srv.answer(sid, "filled", qty=5, price=100)
        row = self.srv.answer(sid, "skipped", reason="not really bought")
        self.assertEqual((row["state"], float(row["filled_qty"]), row["filled_price"]), ("skipped", 0.0, None))
        self.assertEqual(len(self.table("confirmations", "signal_id=%s", (sid,))), 2)  # nothing is changed or deleted

    def test_an_unknown_signal_gives_none_and_writes_nothing(self):
        self.assertIsNone(self.srv.answer("dse-2026-12-15-NOPE-BUY", "placed"))
        self.assertEqual(self.table("confirmations"), [])

    def test_the_check_sees_the_locked_row_and_can_refuse_without_writing(self):
        sid = self.signal()
        seen = []

        class Refuse(Exception):
            pass

        def check(row):
            seen.append(row["state"])
            raise Refuse()

        with self.assertRaises(Refuse):
            self.srv.answer(sid, "filled", qty=5, price=100, check=check)
        self.assertEqual(seen, ["waiting"])
        self.assertEqual(self.table("confirmations"), [])
        self.assertEqual(self.rec.signal(sid)["state"], "waiting")

    def test_two_answers_at_the_same_time_are_both_saved_and_the_last_one_wins_consistently(self):
        sid = self.signal(qty=10)
        servers = [records.Records(testdb.as_user("tradebot_server")) for _ in range(2)]
        for s in servers:
            self.addCleanup(s.close)
        barrier = threading.Barrier(2)
        errors = []

        def go(s, qty):
            try:
                barrier.wait(timeout=10)
                s.answer(sid, "filled", qty=qty, price=100)
            except BaseException as e:  # noqa: BLE001
                errors.append(e)

        threads = [threading.Thread(target=go, args=(servers[0], 3)), threading.Thread(target=go, args=(servers[1], 4))]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=30)
        self.assertEqual(errors, [])
        conf = self.table("confirmations", "signal_id=%s ORDER BY id", (sid,))
        self.assertEqual(len(conf), 2)
        last_qty = float(conf[-1][3])  # the answer that was saved last is the one the signal shows
        self.assertEqual(float(self.rec.signal(sid)["filled_qty"]), last_qty)

    def test_an_answer_that_waits_for_the_bots_expire_sees_the_new_state(self):
        """The bot may expire a waiting order at the moment the client answers. The answer takes the row lock first, so
        it checks the state that is really there, and never leaves a row both answered and expired."""
        sid = self.signal()
        bot = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(bot.close)
        entered, release = threading.Event(), threading.Event()
        states, errors = [], []

        def check(row):
            states.append(row["state"])
            entered.set()
            release.wait(timeout=10)

        def client():
            try:
                self.srv.answer(sid, "filled", qty=5, price=100, check=check)
            except BaseException as e:  # noqa: BLE001
                errors.append(e)

        t = threading.Thread(target=client)
        t.start()
        self.assertTrue(entered.wait(timeout=10))
        # The bot's expire runs now. It must wait for the client's transaction, not slip in between.
        expire_done = threading.Event()

        def expire():
            bot.expire_signals("dse", "paper")
            expire_done.set()

        t2 = threading.Thread(target=expire)
        t2.start()
        self.assertFalse(expire_done.wait(timeout=1.5), "the expire must wait for the answer's lock")
        release.set()
        t.join(timeout=30)
        t2.join(timeout=30)
        self.assertEqual(errors, [])
        self.assertEqual(states, ["waiting"])
        row = self.rec.signal(sid)
        self.assertEqual(row["state"], "filled")  # the answer was saved; the expire only touches waiting rows


class TestDevices(ServerBase):
    def test_register_and_register_again(self):
        self.assertTrue(self.srv.register_device("example-id", "android"))
        self.assertTrue(self.srv.register_device("example-id", "ios"))  # the same phone again, nothing is duplicated
        rows = self.table("devices")
        self.assertEqual([(r[0], r[1], r[3]) for r in rows], [("example-id", "ios", None)])

    def test_a_removed_phone_that_registers_again_is_alive_again(self):
        self.srv.register_device("example-id", "android")
        with testdb.connect(testdb.as_user("tradebot_server")) as c:
            c.execute("SET search_path TO tradebot")
            c.execute("UPDATE devices SET removed_at = now() WHERE installation_id = 'example-id'")
        self.srv.register_device("example-id", "android")
        self.assertIsNone(self.table("devices")[0][3])


class TestTokens(ServerBase):
    TOKEN = "example.token.not-real"

    def test_a_cancelled_token_is_found_and_only_its_hash_is_saved(self):
        self.assertFalse(self.srv.token_revoked(self.TOKEN))
        self.srv.revoke_token(self.TOKEN, at(hours=1))
        self.assertTrue(self.srv.token_revoked(self.TOKEN))
        self.assertFalse(self.srv.token_revoked(self.TOKEN + "x"))
        rows = self.table("revoked_tokens")
        self.assertEqual([r[0] for r in rows], [hashlib.sha256(self.TOKEN.encode()).hexdigest()])
        self.assertNotIn(self.TOKEN, " ".join(str(v) for r in rows for v in r))

    def test_cancelling_twice_is_fine(self):
        self.srv.revoke_token(self.TOKEN, at(hours=1))
        self.srv.revoke_token(self.TOKEN, at(hours=1))
        self.assertEqual(len(self.table("revoked_tokens")), 1)


if __name__ == "__main__":
    unittest.main()
