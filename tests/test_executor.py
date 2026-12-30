"""The broker interface, the fake broker and the executor that sends the bot's own orders. No network and no key."""
import contextlib
import io
import os
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import psycopg

import test_core as tc
import testdb
from core import broker as br
from core import daily, executor, gate, records
from plugins.base import MarketPlugin
from plugins.local_bd import LocalBD

TODAY = "2026-12-15"
FEE = 0.004
UNKNOWN_BODY = "একটা order পৌঁছেছে কি না জানা যাচ্ছে না: {}। Bot আর কোনো order পাঠাচ্ছে না। Broker-এ দেখুন।"
MISMATCH_BODY = "Broker আর bot-এর হিসাবে এই শেয়ার মিলছে না: {}। Bot কোনো order পাঠাচ্ছে না। দলনেতাকে জানান।"
REJECTED_BODY = "Broker এই শেয়ার বেচার order নেয়নি: {}। শেয়ার এখনো হাতে আছে। দলনেতাকে জানান।"


class Crash(BaseException):
    """The process dies. Not an Exception, so nothing in the executor may treat it as a broker error."""


def at_close(row):
    return row["last_close"]


def signal(symbol="AAA", side="BUY", qty=10, close=100.0, available=None, mode="paper", trade_date=TODAY, **more):
    if available is None and side == "BUY":
        available = round(qty * close * (1 + FEE) + 1, 2)
    mark = "paper-" if mode == "paper" else ""
    row = {"id": f"dse-{mark}{trade_date}-{symbol}-{side}", "market": "dse", "currency": "BDT", "mode": mode,
           "signal_date": "2026-12-14", "trade_date": trade_date, "symbol": symbol, "side": side, "suggested_qty": qty,
           "last_close": close, "low_balance": False, "available": available, "one_share_cost": None, "state": "waiting",
           "news_result": "buy" if side == "BUY" else "sell", "needs_confirm": False, "reason": "test", "news_reason": None,
           "news_checked": False}
    return dict(row, **more)


class Base(tc.DBBase):
    def setUp(self):
        super().setUp()
        self.cfg["mode"] = "paper"
        self.broker = br.FakeBroker(cash=100000)
        self.book()

    def book(self, book="paper", cash=100000.0, positions=None, halted=False, **more):
        held = {s: {"qty": q, "px": 100.0, "d": "2026-12-01", "k": 0} for s, q in (positions or {}).items()}
        self.rec.put_state("dse", dict({"cash": cash, "peak": 100000.0, "equity": 100000.0, "halted": halted,
                                        "positions": held, "pending": [], "last_close": {}, "k": 5,
                                        "last_date": "2026-12-14"}, **more), book)

    def holds(self, **shares):
        """The same shares in the book and at the broker."""
        self.book(positions=shares)
        self.broker.held = dict(shares)

    def add(self, *args, **kwargs):
        row = signal(*args, **kwargs)
        self.rec.add_signal(row)
        return row["id"]

    def execute(self, price=at_close, plugin=None, appr=None, today=TODAY, rec=None, broker=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return "\n".join(executor.run(self.cfg, appr or {}, plugin or tc.FakeBD(self.cfg), self.st, self.h,
                                          rec or self.rec, broker or self.broker, price, today, sleep=lambda s: None))

    def row(self, signal_id):
        return next(r for r in self.rec.signals("dse") if r["id"] == signal_id)

    def state_of(self, signal_id):
        r = self.row(signal_id)
        return r["state"], r["filled_qty"], r["filled_price"]

    def warnings(self):
        return [m["body"] for m in self.rec.messages("dse") if m["kind"] == "warning"]

    def stop(self, ago=timedelta(minutes=5)):
        self.rec.stop("dse", "lead", datetime.now(timezone.utc) - ago)


class TestFakeBroker(unittest.TestCase):
    def test_the_same_id_never_makes_a_second_order(self):
        b = br.FakeBroker(cash=1000)
        b.place_order("a", "AAA", "BUY", 5, 10.0)
        b.place_order("a", "AAA", "BUY", 5, 10.0)
        self.assertEqual(b.sent, ["a"])

    def test_fills_move_positions_and_cash(self):
        b = br.FakeBroker(cash=1000)
        b.place_order("a", "AAA", "BUY", 5, 10.0)
        b.fill("a", 2, 10.0)
        self.assertEqual((b.order_status("a").state, b.positions(), b.cash()), ("partially_filled", {"AAA": 2}, 980))
        b.fill("a", 5, 10.0)
        self.assertEqual((b.order_status("a").state, b.positions(), b.cash()), ("filled", {"AAA": 5}, 950))

    def test_a_lost_reply_after_the_order_was_accepted(self):
        b = br.FakeBroker(cash=1000)
        b.lose_reply = 1
        with self.assertRaises(br.BrokerError):
            b.place_order("a", "AAA", "BUY", 5, 10.0)
        self.assertEqual(b.order_status("a").state, "open")
        self.assertIsNone(b.order_status("never-sent"))


class TestNotConnected(Base):
    def test_every_call_raises_a_clear_error(self):
        b = br.NotConnected("dse")
        for call in (lambda: b.place_order("a", "AAA", "BUY", 1, 1.0), lambda: b.order_status("a"),
                     lambda: b.cancel_order("a"), b.positions, b.cash):
            with self.assertRaisesRegex(br.NotConnectedError, "dse"):
                call()

    def test_it_is_the_default_of_every_market_and_live_stays_impossible(self):
        for cls in (MarketPlugin, LocalBD, tc.FakeBD):
            plugin = cls(self.cfg)
            self.assertIsInstance(plugin.broker(), br.NotConnected)
            self.assertFalse(plugin.live_ready()[0])

    def test_the_executor_does_nothing_without_a_broker(self):
        key = self.add()
        out = self.execute(broker=br.NotConnected("dse"))
        self.assertIn("not connected", out)
        self.assertEqual(self.row(key)["state"], "waiting")


class TestSending(Base):
    def test_a_waiting_order_of_today_is_saved_before_it_is_sent(self):
        key = self.add()
        seen = []
        place = self.broker.place_order

        def check(*args):
            with testdb.connect(testdb.URL) as other:  # another connection sees only what is committed
                seen.append(other.execute("SELECT state FROM tradebot.broker_orders WHERE client_order_id=%s",
                                          (key,)).fetchone())
                seen.append(other.execute("SELECT state FROM tradebot.signals WHERE id=%s", (key,)).fetchone())
            return place(*args)

        self.broker.place_order = check
        self.execute()
        self.assertEqual(seen, [("sending",), ("placed",)])
        self.assertEqual(self.broker.sent, [key])

    def test_running_again_sends_nothing_new(self):
        self.add()
        self.execute()
        self.execute()
        self.assertEqual(len(self.broker.sent), 1)

    def test_only_todays_rows_that_may_be_sent(self):
        self.add("OLD", trade_date="2026-12-14")
        self.add("LOW", low_balance=True)
        self.add("BLK", news_result="block")
        self.add("ASK", needs_confirm=True)
        self.add("ALT", mode="alert")
        self.execute()
        self.assertEqual(self.broker.sent, [])

    def test_in_paper_a_broker_that_is_not_marked_paper_gets_nothing(self):
        self.add()
        for flag in (False, None, "yes"):
            self.broker.is_paper = flag
            self.assertIn("is_paper", self.execute())
        self.assertEqual((self.broker.sent, self.broker.calls), ([], []))

    def test_off_sends_nothing(self):
        self.add()
        self.cfg["mode"] = "off"
        self.assertIn("Mode off", self.execute())
        self.assertEqual(self.broker.sent, [])

    def test_alert_sends_nothing(self):
        self.add(mode="alert")
        appr = self.live()
        self.cfg["mode"] = "alert"
        self.assertIn("Mode alert", self.execute(appr=appr))
        self.assertEqual(self.broker.sent, [])

    def test_a_refused_alert_runs_in_paper_and_only_for_a_paper_broker(self):
        key = self.add()
        self.cfg["mode"] = "alert"  # no check passes, so the gate falls back to paper
        self.broker.is_paper = False
        self.execute()
        self.assertEqual(self.broker.sent, [])
        self.broker.is_paper = True
        self.execute()
        self.assertEqual(self.broker.sent, [key])

    def live(self, legal=True):
        self.cfg["mode"] = "live"
        self.cfg["name"] = "dse"
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 5000)
        self.book("real", cash=5000.0)
        return {"client_approved": True, "paper_days_required": 3, "legal_ok": legal}

    def test_live_only_after_the_gate_allows_it(self):
        key = self.add(mode="live")
        appr = self.live(legal=False)
        self.execute(plugin=tc.FakeLive(self.cfg), appr=appr)
        self.assertEqual(self.broker.sent, [])
        self.execute(plugin=tc.FakeLive(self.cfg), appr=dict(appr, legal_ok=True))
        self.assertEqual(self.broker.sent, [key])

    def test_a_real_money_broker_gets_nothing_even_when_the_gate_allows_live(self):
        self.add(mode="live")
        appr = self.live()
        self.broker.is_paper = False
        self.assertIn("is_paper", self.execute(plugin=tc.FakeLive(self.cfg), appr=appr))
        self.assertEqual((self.broker.sent, self.broker.calls), ([], []))

    def test_in_live_the_current_limit_counts(self):
        key = self.add(mode="live", available=4000.0, qty=39)
        appr = self.live()
        self.rec.set_capital_limit("dse", 1000)  # lowered after the signal
        self.execute(plugin=tc.FakeLive(self.cfg), appr=appr)
        self.assertEqual(self.broker.orders[key].qty, 9)


class TestMoney(Base):
    def test_a_limit_above_the_last_close_makes_the_buy_smaller_and_still_sends_it(self):
        key = self.add(qty=10, available=1010.0)
        self.execute(price=lambda row: row["last_close"] * 1.02)
        order = self.broker.orders[key]
        self.assertEqual(order.qty, 9)
        self.assertLessEqual(order.qty * 102.0 * (1 + FEE), 1010.0)

    def test_never_more_than_suggested(self):
        key = self.add(qty=3, available=90000.0)
        self.execute()
        self.assertEqual(self.broker.orders[key].qty, 3)

    def test_the_cash_of_the_book_and_of_the_broker_cap_the_buy(self):
        for book_cash, broker_cash, symbol in [(520.0, 100000, "BK"), (100000.0, 520, "BR")]:
            self.book(cash=book_cash)
            self.broker = br.FakeBroker(cash=broker_cash)
            key = self.add(symbol, qty=10)
            self.execute()
            self.assertEqual(self.broker.orders[key].qty, 5, symbol)
            self.broker.end(key, "cancelled")  # leave no open order behind for the next broker
            self.execute()

    def test_open_orders_count_against_the_cash(self):
        self.book(cash=1600.0)
        a, b = self.add("AAA", qty=10), self.add("BBB", qty=10)
        self.execute()
        self.assertEqual([self.broker.orders[a].qty, self.broker.orders[b].qty], [10, 5])

    def test_no_room_for_one_share_sends_nothing_and_says_why(self):
        key = self.add(qty=10, available=100.0)
        out = self.execute()
        self.assertEqual((self.broker.sent, self.state_of(key)), ([], ("expired", 0, None)))
        self.assertIn("AAA", out)
        self.assertIn("available", out)

    def test_never_sells_more_than_held(self):
        self.book(positions={"AAA": 4})
        self.broker.held = {"AAA": 4}
        key = self.add(side="SELL", qty=10)
        self.execute()
        self.assertEqual(self.broker.orders[key].qty, 4)

    def test_no_short_selling(self):
        key = self.add(side="SELL", qty=10)
        self.execute()
        self.assertEqual((self.broker.sent, self.row(key)["state"]), ([], "expired"))

    def test_one_order_at_a_time_for_a_share_and_side(self):
        first = self.add()
        self.execute()
        second = self.add(id="dse-paper-2026-12-15-AAA-BUY-2")
        self.execute()
        self.assertEqual((self.broker.sent, self.row(second)["state"]), ([first], "waiting"))


class TestStates(Base):
    def setUp(self):
        super().setUp()
        self.key = self.add()
        self.execute()

    def test_accepted_is_placed(self):
        self.assertEqual(self.state_of(self.key), ("placed", 0, None))

    def test_a_part_fill_then_the_rest(self):
        self.broker.fill(self.key, 4, 99.0)
        self.execute()
        self.assertEqual(self.state_of(self.key), ("placed", 4, 99))
        self.broker.fill(self.key, 10, 99.5)
        self.execute()
        self.assertEqual(self.state_of(self.key), ("filled", 10, 99.5))

    def test_how_an_order_can_end(self):
        for state, filled, expected in [("cancelled", 0, "expired"), ("expired", 0, "expired"), ("rejected", 0, "rejected"),
                                        ("cancelled", 4, "filled"), ("expired", 4, "filled"), ("rejected", 4, "filled")]:
            symbol = f"{state[:3].upper()}{filled}"
            key = self.add(symbol)
            self.execute()
            if filled:
                self.broker.fill(key, filled, 99.0)
            self.broker.end(key, state)
            self.execute()
            self.assertEqual(self.state_of(key)[:2], (expected, filled), f"{state} {filled}")

    def test_a_rejected_buy_writes_no_message(self):
        self.broker.end(self.key, "rejected")
        self.execute()
        self.assertEqual(self.warnings(), [])

    def test_an_answer_that_makes_no_sense_is_treated_as_unreadable(self):
        self.broker.orders[self.key] = br.OrderStatus(self.key, "AAA", "BUY", 10, "filled", 0, None)
        self.execute()
        self.assertEqual(self.row(self.key)["state"], "placed")
        self.assertEqual(self.warnings(), [UNKNOWN_BODY.format("AAA")])


class TestRejectedSell(Base):
    def test_one_message_with_the_name_and_no_amounts(self):
        self.holds(AAA=10)
        key = self.add(side="SELL")
        self.broker.on_place = "reject"
        self.execute()
        self.execute()
        self.assertEqual(self.state_of(key)[0], "rejected")
        self.assertEqual(self.warnings(), [REJECTED_BODY.format("AAA")])

    def test_also_when_rejected_later(self):
        self.holds(AAA=10)
        key = self.add(side="SELL")
        self.execute()
        self.broker.end(key, "rejected")
        self.execute()
        self.execute()
        self.assertEqual(self.warnings(), [REJECTED_BODY.format("AAA")])


class TestLostReply(Base):
    def test_exactly_one_order(self):
        key = self.add()
        self.broker.lose_reply = 1
        self.execute()
        self.execute()
        self.assertEqual((self.broker.sent, self.broker.calls.count("place"), self.row(key)["state"]), ([key], 1, "placed"))

    def test_sent_again_only_when_the_broker_does_not_know_it(self):
        key = self.add()
        self.broker.drop = 1
        self.execute()
        self.assertEqual((self.broker.sent, self.broker.calls.count("place")), ([key], 2))

    def test_still_unknown_to_the_broker_after_two_tries_is_left_for_the_next_run(self):
        key = self.add()
        other = self.add("BBB")
        self.broker.drop = 2
        self.execute()
        self.assertEqual((self.broker.sent, self.broker.calls.count("place")), ([], 2))
        self.execute()
        self.assertEqual(self.broker.sent, [key, other])

    def test_an_order_from_an_earlier_day_is_not_sent_again(self):
        key = self.add()
        self.broker.drop = 2
        self.execute()
        self.execute(today="2026-12-16")
        self.assertEqual((self.broker.sent, self.row(key)["state"]), ([], "expired"))

    def test_an_order_the_broker_knew_and_then_forgot_is_not_sent_again(self):
        key = self.add()
        self.execute()
        del self.broker.orders[key]
        self.execute()
        self.assertEqual((self.broker.calls.count("place"), self.row(key)["state"]), (1, "placed"))
        self.assertEqual(self.warnings(), [UNKNOWN_BODY.format("AAA")])


class TestUnknownStatus(Base):
    def setUp(self):
        super().setUp()
        self.first = self.add("AAA")
        self.second = self.add("BBB")
        self.broker.lose_reply = 1
        self.broker.unreadable = True
        self.execute()

    def test_nothing_more_is_sent_and_one_message_is_written(self):
        self.execute()
        self.assertEqual(self.broker.sent, [self.first])
        self.assertEqual((self.row(self.first)["state"], self.row(self.second)["state"]), ("placed", "waiting"))
        self.assertEqual(self.warnings(), [UNKNOWN_BODY.format("AAA")])

    def test_the_block_goes_away_when_the_status_is_clear(self):
        self.broker.unreadable = False
        self.execute()
        self.assertEqual(self.broker.sent, [self.first, self.second])

    def test_the_same_problem_later_writes_a_new_message(self):
        self.broker.unreadable = False
        self.execute()
        self.broker.unreadable = True
        self.execute()
        self.assertEqual(len(self.warnings()), 2)


class TestMismatch(Base):
    def setUp(self):
        super().setUp()
        self.book(positions={"AAA": 10})
        self.key = self.add("BBB")

    def test_nothing_is_sent_and_nothing_is_corrected(self):
        self.broker.held = {"AAA": 7}
        self.execute()
        self.execute()
        self.assertEqual((self.broker.sent, self.broker.held), ([], {"AAA": 7}))
        self.assertEqual(self.rec.get_state("dse")["positions"]["AAA"]["qty"], 10)
        self.assertEqual(self.warnings(), [MISMATCH_BODY.format("AAA")])

    def test_the_block_goes_away_and_a_second_mismatch_writes_a_second_message(self):
        self.broker.held = {"AAA": 7}
        self.execute()
        self.broker.held = {"AAA": 10}
        self.execute()
        self.assertEqual(self.broker.sent, [self.key])
        self.broker.held["AAA"] = 7
        self.execute()
        self.assertEqual(self.warnings(), [MISMATCH_BODY.format("AAA")] * 2)

    def test_fills_that_the_book_has_not_taken_in_are_no_mismatch(self):
        self.broker.held = {"AAA": 10}
        self.execute()
        self.broker.fill(self.key, 10, 100.0)
        self.execute()
        self.assertEqual(self.warnings(), [])

    def test_fills_that_the_book_has_taken_in_are_not_counted_twice(self):
        self.broker.held = {"AAA": 10}
        self.execute()
        self.broker.fill(self.key, 10, 100.0)
        self.execute()
        self.book(positions={"AAA": 10, "BBB": 10}, applied={self.key: 10})
        self.execute()
        self.assertEqual(self.warnings(), [])


class TestStop(Base):
    def setUp(self):
        super().setUp()
        self.key = self.add()

    def test_cancels_the_open_order_and_sends_nothing(self):
        self.execute()
        self.stop()
        other = self.add("BBB")
        self.execute()
        self.assertEqual((self.broker.orders[self.key].state, self.state_of(self.key)[0]), ("cancelled", "expired"))
        self.assertEqual((self.broker.sent, self.row(other)["state"]), ([self.key], "waiting"))

    def test_what_was_filled_stays(self):
        self.execute()
        self.broker.fill(self.key, 4, 99.0)
        self.stop()
        self.execute()
        self.assertEqual(self.state_of(self.key), ("filled", 4, 99))

    def test_a_fill_during_the_cancel_counts(self):
        self.execute()
        self.broker.fill_on_cancel = 10
        self.stop()
        self.execute()
        self.assertEqual(self.state_of(self.key), ("filled", 10, 100))

    def test_a_cancel_that_fails_is_tried_again(self):
        self.execute()
        self.stop()
        with mock.patch.object(self.broker, "cancel_order", side_effect=br.BrokerError("no line")):
            self.execute()
        self.assertEqual(self.row(self.key)["state"], "placed")
        self.execute()
        self.assertEqual(self.row(self.key)["state"], "expired")

    def test_waits_out_the_undo_time_and_an_undone_stop_cancels_nothing(self):
        self.execute()
        self.stop(ago=timedelta(0))

        def undo(seconds):
            self.assertGreater(seconds, 0)
            self.rec.resume("dse", "lead", datetime.now(timezone.utc), password_ok=True)

        with contextlib.redirect_stdout(io.StringIO()):
            executor.run(self.cfg, {}, tc.FakeBD(self.cfg), self.st, self.h, self.rec, self.broker, at_close, TODAY,
                         sleep=undo)
        self.assertEqual(self.broker.orders[self.key].state, "open")

    def test_stop_pressed_while_sending_cancels_what_was_just_sent(self):
        other = self.add("BBB")
        place = self.broker.place_order

        def press_stop(*args):
            reply = place(*args)
            self.stop()
            return reply

        self.broker.place_order = press_stop
        self.execute()
        self.assertEqual(self.broker.sent, [self.key])
        self.assertEqual(self.broker.orders[self.key].state, "cancelled")
        self.assertEqual(self.row(other)["state"], "expired")  # the stop itself expired it


class TestStopBeforeASecondTry(Base):
    def test_no_second_try_after_stop_was_pressed(self):
        key = self.add()
        place = self.broker.place_order

        def press_stop(*args):
            self.stop()
            return place(*args)

        self.broker.place_order = press_stop
        self.broker.drop = 1
        self.execute()
        self.assertEqual((self.broker.sent, self.broker.calls.count("place"), self.row(key)["state"]), ([], 1, "expired"))


class TestStopWhileARunIsBusy(Base):
    def test_a_row_that_a_stop_expired_is_not_sent_after_a_resume(self):
        first, second = self.add("AAA"), self.add("BBB")
        place = self.broker.place_order

        def stop_and_resume(*args):
            self.broker.place_order = place
            reply = place(*args)
            self.stop()
            self.rec.resume("dse", "lead", datetime.now(timezone.utc), password_ok=True)
            return reply

        self.broker.place_order = stop_and_resume
        self.execute()
        self.assertEqual((self.broker.sent, self.row(second)["state"]), ([first], "expired"))

    def test_a_slow_broker_does_not_hold_up_stop(self):
        self.add()
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        other.db.execute("SET lock_timeout = '1s'")
        cash, held_up = self.broker.cash, []

        def press_stop():
            try:
                other.stop("dse", "lead", datetime.now(timezone.utc) - timedelta(minutes=5))
            except psycopg.errors.LockNotAvailable:
                held_up.append(True)
            return cash()

        self.broker.cash = press_stop
        self.execute()
        self.assertEqual((held_up, self.broker.sent), ([], []))


class TestHalted(Base):
    def setUp(self):
        super().setUp()
        self.book(positions={"AAA": 10}, halted=True)
        self.broker.held = {"AAA": 10}
        self.sell = self.add("AAA", side="SELL")
        self.buy = self.add("BBB")

    def test_without_stop_sells_are_sent_and_buys_are_not(self):
        self.execute()
        self.assertEqual(self.broker.sent, [self.sell])
        self.assertNotEqual(self.row(self.buy)["state"], "placed")

    def test_with_stop_nothing_is_sent(self):
        self.stop()
        self.add("CCC")  # a row that the stop did not expire
        self.execute()
        self.assertEqual(self.broker.sent, [])


class TestCrash(Base):
    def setUp(self):
        super().setUp()
        self.key = self.add()

    def crash(self, target, name, after=False):
        real = getattr(target, name)

        def die(*args, **kwargs):
            if after:
                real(*args, **kwargs)
            raise Crash

        with mock.patch.object(target, name, die), self.assertRaises(Crash):
            self.execute()

    def recovers(self):
        self.execute()
        self.execute()
        self.assertEqual((self.broker.sent, self.row(self.key)["state"]), ([self.key], "placed"))

    def test_after_the_lock(self):
        self.crash(self.rec, "unfinished_orders")
        self.recovers()

    def test_before_the_order_is_saved(self):
        self.crash(self.rec, "add_broker_order", after=True)  # inside the transaction: rolled back
        self.assertEqual(self.row(self.key)["state"], "waiting")
        self.recovers()

    def test_saved_but_not_sent(self):
        self.crash(self.broker, "place_order")
        self.assertEqual(self.row(self.key)["state"], "placed")
        self.recovers()

    def test_sent_but_no_reply_saved(self):
        self.crash(self.broker, "place_order", after=True)
        self.recovers()
        self.assertEqual(self.broker.calls.count("place"), 1)

    def test_while_saving_the_reply(self):
        self.crash(self.rec, "update_broker_order")
        self.recovers()

    def test_while_cancelling(self):
        self.execute()
        self.stop()
        self.crash(self.broker, "cancel_order", after=True)
        self.execute()
        self.assertEqual(self.row(self.key)["state"], "expired")

    def test_a_fill_is_not_counted_twice_after_a_crash(self):
        self.execute()
        self.broker.fill(self.key, 4, 99.0)
        self.crash(self.rec, "set_signal")
        self.execute()
        self.execute()
        self.assertEqual(self.state_of(self.key), ("placed", 4, 99))


class TestTwoAtOnce(Base):
    def test_the_second_executor_does_nothing(self):
        key = self.add()
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        outputs = []
        place = self.broker.place_order

        def meanwhile(*args):
            outputs.append(self.execute(rec=other))
            return place(*args)

        self.broker.place_order = meanwhile
        self.execute()
        self.assertIn("already running", outputs[0])
        self.assertEqual(self.broker.sent, [key])

    def test_the_lock_is_free_again_after_a_run(self):
        self.execute()
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        self.assertTrue(other.lock_market("dse"))


class TestRights(Base):
    def test_only_the_bot_uses_the_new_tables_and_nobody_deletes(self):
        for user, statement in [("tradebot_server", "UPDATE tradebot.broker_orders SET filled_qty = 0"),
                                ("tradebot_server", "SELECT * FROM tradebot.broker_blocks"),
                                ("tradebot_bot", "DELETE FROM tradebot.broker_orders"),
                                ("tradebot_bot", "DELETE FROM tradebot.broker_blocks")]:
            with testdb.connect(testdb.as_user(user)) as conn, self.assertRaises(psycopg.errors.InsufficientPrivilege):
                conn.execute(statement)


class BrokerLive(tc.FakeLive):
    """A market with a broker whose live checks pass. The broker itself is a fake, so fake money."""
    has_broker = True

    def broker(self):
        return br.FakeBroker(cash=5000.0)

    def session(self, day):
        opens = datetime.fromisoformat(f"{day}T04:00:00+00:00")
        return opens, opens + timedelta(hours=5)


class TestLiveReport(tc.DBBase):
    def test_the_live_report_says_the_bot_sends_the_orders(self):
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w") as f:
            f.write('["S00", "S01"]')
        self.cfg["mode"] = "live"
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 5000)
        appr = {"client_approved": True, "paper_days_required": 3, "legal_ok": True}
        with contextlib.redirect_stdout(io.StringIO()):
            plugin = BrokerLive(self.cfg)
            text = daily.run(self.cfg, appr, plugin, self.st, self.h, self.rec, today="2026-12-14")
        self.assertIn("mode LIVE", text)
        self.assertIn("The bot sends these orders itself", text)
        self.assertNotIn("Simulated", text)


if __name__ == "__main__":
    unittest.main()
