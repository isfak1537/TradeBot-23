"""Task L9, part B: a book fed by broker fills, `run.py execute`, the cancel rules and `run.py repair`.
The broker is FakeBroker; all prices are invented and nothing uses the network."""
import contextlib
import io
import json
import os
import random
import unittest
import zlib
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

import test_core as tc
import testdb
from core import broker as br
from core.book import Book
from core import config, daily, executor, gate, holdings, news, notify, records, repair, signals
import run

NY = ZoneInfo("America/New_York")
FEE = 0.004
MISMATCH = "Broker আর bot-এর হিসাবে এই শেয়ার মিলছে না"
UNREADABLE = "Broker থেকে তথ্য পড়া যাচ্ছে না"
NOT_CONNECTED = "Broker-এর সাথে সংযোগ নেই"
CANCEL_FAILED = "Broker-এ order বাতিল করা যায়নি"


def ny(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=NY)


class BrokerBD(tc.FakeBD):
    """A market with a broker: New York hours, Monday to Friday, on the invented prices."""
    has_broker = True

    def __init__(self, cfg, fake=None):
        super().__init__(cfg)
        self.fake = fake or br.FakeBroker(cash=100000.0)

    def broker(self):
        return self.fake

    def session(self, day):
        if date.fromisoformat(day).weekday() > 4:
            return None
        return ny(day, "09:30"), ny(day, "16:00")

    def settle_days(self, date_str):
        return 1


class Script:
    name = "sma_20_50"

    def __init__(self):
        self.buy, self.sell = True, False

    def prepare(self, df):
        return df.copy()

    def signal(self, df, i, holding):
        if holding:
            return ("SELL", "test sell") if self.sell else None
        return ("BUY", "test buy") if self.buy else None


class Base(tc.DBBase):
    def setUp(self):
        super().setUp()
        self.cfg.update(mode="paper", zone="America/New_York", trading_days=["mon", "tue", "wed", "thu", "fri"],
                        max_positions=3, daily_loss_limit=0.9)
        self.cfg.pop("opens")
        self.plugin = BrokerBD(self.cfg)
        self.broker = self.plugin.fake
        self.script = Script()
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            json.dump([f"S{i:02d}" for i in range(8)], f)

    def quiet(self, fn, *args, **kwargs):
        with contextlib.redirect_stdout(io.StringIO()):
            return fn(*args, **kwargs)

    def daily(self, day, rec=None):
        """The run after the close of `day`."""
        return self.quiet(daily.run, self.cfg, {}, self.plugin, self.script, self.h, rec or self.rec,
                          now=ny(day, "17:30"), sleep=lambda s: None)

    def execute(self, day, clock="09:35", **kwargs):
        return "\n".join(self.quiet(executor.run, self.cfg, {}, self.plugin, self.script, self.h, self.rec,
                                    self.broker, now=ny(day, clock), sleep=lambda s: None, **kwargs))

    def book(self):
        return self.rec.get_state("dse")

    def rows(self, state=None, side=None):
        return sorted((r for r in self.rec.signals("dse") if state in (None, r["state"]) and side in (None, r["side"])),
                      key=lambda r: r["id"])

    def messages(self, text=""):
        return [m for m in self.rec.messages("dse") if text in m["body"]]

    def fill_all(self, price=None):
        for o in list(self.broker.orders.values()):
            if o.state in br.OPEN:
                self.broker.fill(o.client_order_id, o.qty, price or self.limits[o.client_order_id])

    @property
    def limits(self):
        return {r["id"]: r["last_close"] for r in self.rows()}

    def stop(self):
        self.rec.stop("dse", "lead", datetime.now(timezone.utc) - timedelta(minutes=5))

    def holding(self):
        """Three shares bought through the broker and in the book, after the daily run of Tuesday the 15th."""
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        self.fill_all()
        self.execute("2026-12-15", "09:45")
        self.script.buy = False
        self.daily("2026-12-15")
        return {s: p["qty"] for s, p in self.book()["positions"].items()}


class TestLimitPrice(unittest.TestCase):
    def row(self, side, close, reason="rule"):
        return {"side": side, "last_close": close, "reason": reason}

    def test_the_rules(self):
        self.assertEqual(executor.limit_price(self.row("BUY", 100.0)), 101.0)
        self.assertEqual(executor.limit_price(self.row("BUY", 33.339)), 33.67)  # down to the cent
        self.assertEqual(executor.limit_price(self.row("SELL", 100.0)), 97.0)
        self.assertEqual(executor.limit_price(self.row("SELL", 100.0, "kill switch")), 90.0)
        self.assertEqual(executor.limit_price(self.row("BUY", 0.5)), 0.505)


class TestFlow(Base):
    def test_the_daily_run_gives_orders_that_nobody_confirms_and_fills_nothing(self):
        report = self.daily("2026-12-14")
        rows = self.rows("waiting")
        self.assertEqual(len(rows), 3)
        self.assertEqual({(r["needs_confirm"], r["trade_date"]) for r in rows}, {(False, "2026-12-15")})
        self.assertIn("The bot sends these orders itself", report)
        self.assertIn("Paper day 1 of 20", report)
        self.daily("2026-12-15")  # nothing was executed
        self.assertEqual((self.book()["positions"], self.rec.orders("dse"), self.rows("filled")), ({}, [], []))
        self.assertTrue(self.book()["broker"])
        self.assertNotIn("confirm", self.book())

    def test_broker_fills_reach_the_book_the_orders_and_a_message(self):
        held = self.holding()
        self.assertEqual(len(held), 3)
        self.assertEqual({o.symbol: o.filled_qty for o in self.broker.orders.values()}, held)
        self.assertEqual(self.broker.positions(), held)
        self.assertEqual(len(self.rec.orders("dse")), 3)
        self.assertEqual([m["kind"] for m in self.rec.messages("dse")].count("order_filled"), 1)
        self.assertEqual(gate.paper_days(self.cfg, self.rec, self.h), 2)
        self.assertEqual(holdings.view(self.cfg, self.rec)["positions"].keys(), held.keys())

    def test_the_view_has_fills_that_no_run_has_taken_in_yet(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        self.fill_all()
        self.execute("2026-12-15", "09:45")
        self.assertEqual(len(holdings.view(self.cfg, self.rec)["positions"]), 3)

    def test_a_part_fill_of_an_expired_order_is_what_the_book_holds(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        order = next(iter(self.broker.orders.values()))
        self.broker.fill(order.client_order_id, 2, self.limits[order.client_order_id])
        for o in list(self.broker.orders.values()):
            self.broker.end(o.client_order_id, "expired")
        self.script.buy = False
        report = self.daily("2026-12-15")  # asks the broker by itself
        self.assertEqual({s: p["qty"] for s, p in self.book()["positions"].items()}, {order.symbol: 2})
        self.assertIn("Filled at the broker:", report)
        self.assertEqual(len(self.rows("expired")), 2)

    def test_a_sell_is_signalled_again_until_it_is_sold(self):
        held = self.holding()
        self.script.sell = True
        self.daily("2026-12-16")
        self.script.sell = False  # the rule no longer says sell
        self.execute("2026-12-17")
        sells = [o for o in self.broker.orders.values() if o.side == "SELL"]
        self.assertEqual(len(sells), 3)
        sold = sells[0]
        self.broker.fill(sold.client_order_id, sold.qty, 100.0)
        for o in sells[1:]:
            self.broker.end(o.client_order_id, "expired")
        self.daily("2026-12-17")
        again = self.rows("waiting", "SELL")
        self.assertEqual({r["symbol"] for r in again}, set(held) - {sold.symbol})
        self.assertEqual({r["trade_date"] for r in again}, {"2026-12-18"})

    def test_paper_confirm_is_refused(self):
        self.cfg["paper_confirm"] = True
        with self.assertRaises(SystemExit) as stop:
            self.daily("2026-12-14")
        self.assertIn("paper_confirm", str(stop.exception))
        self.assertEqual(self.rows(), [])

    def test_a_low_slot_buy_never_costs_more_than_the_book_has(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        total = sum(o.qty * executor.limit_price(r) * (1 + FEE) for o in self.broker.orders.values()
                    for r in self.rows() if r["id"] == o.client_order_id)
        self.assertLessEqual(total, 100000)


class TestWindow(Base):
    def setUp(self):
        super().setUp()
        self.daily("2026-12-14")
        self.broker.calls.clear()  # the daily run reads the broker

    def test_nothing_outside_the_first_hour_of_the_trade_date(self):
        for day, clock in [("2026-12-15", "09:29"), ("2026-12-15", "10:30"), ("2026-12-15", "15:00"),
                           ("2026-12-14", "09:35"), ("2026-12-19", "09:35")]:
            self.execute(day, clock)
        self.assertEqual(self.broker.sent, [])
        self.execute("2026-12-15", "10:29")
        self.assertEqual(len(self.broker.sent), 3)

    def test_a_closed_market_with_no_open_order_ends_quietly(self):
        self.assertEqual(self.execute("2026-12-15", "08:00"), "")
        self.assertEqual(self.execute("2026-12-19", "12:00"), "")
        self.assertEqual(self.broker.calls, [])

    def test_off_is_quiet(self):
        self.cfg["mode"] = "off"
        self.assertEqual(self.execute("2026-12-15"), "")

    def test_a_broker_without_is_paper_gets_nothing_in_any_mode(self):
        self.broker.is_paper = False
        out = self.execute("2026-12-15")
        self.assertIn("is_paper", out)
        self.assertEqual((self.broker.sent, self.broker.calls), ([], []))


class TestCancel(Base):
    def setUp(self):
        super().setUp()
        self.daily("2026-12-14")
        self.execute("2026-12-15")

    def states(self):
        return sorted(o.state for o in self.broker.orders.values())

    def test_the_loss_limit_cancels_open_buys(self):
        state = self.book()
        state["halted"] = True
        self.rec.put_state("dse", state)
        self.execute("2026-12-15", "11:00")
        self.assertEqual(self.states(), ["cancelled"] * 3)

    def test_severe_news_cancels_the_buy_of_that_share_only(self):
        key = self.rows("placed")[0]["id"]
        self.rec.set_news(key, "block", "invented", True)
        self.execute("2026-12-15", "11:00")
        self.assertEqual(self.broker.orders[key].state, "cancelled")
        self.assertEqual(self.states(), ["cancelled", "open", "open"])

    def test_stop_cancels_also_after_the_sending_time(self):
        self.stop()
        self.execute("2026-12-15", "15:30")
        self.assertEqual(self.states(), ["cancelled"] * 3)

    def test_a_cancel_that_fails_during_stop_gives_one_message(self):
        self.stop()
        with mock.patch.object(self.broker, "cancel_order", side_effect=br.BrokerError("no line")):
            self.execute("2026-12-15", "11:00")
            self.execute("2026-12-15", "11:05")
        self.assertEqual(len(self.messages(CANCEL_FAILED)), 1)
        self.execute("2026-12-15", "11:10")
        self.assertEqual(self.states(), ["cancelled"] * 3)

    def test_run_stop_cancels_the_open_orders(self):
        with mock.patch.object(run, "setup", return_value=(self.cfg, self.plugin, self.script, self.h)), \
                mock.patch.object(config, "approvals", return_value={}), \
                mock.patch.object(executor.time, "sleep", lambda s: None), \
                mock.patch.object(records, "UNDO_WINDOW", timedelta(0)):
            self.quiet(run.stop, self.rec, "dse")
        self.assertEqual(self.states(), ["cancelled"] * 3)


class TestSevereNewsRecheck(Base):
    def test_a_placed_buy_is_blocked_so_that_the_executor_cancels_it(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        row = self.rows("placed")[0]
        self.rec.save_news("dse", row["symbol"], {"headline": "invented", "event": "trading_halt", "direction": "bad",
                                                   "url": "https://example.com/a", "published": "2026-12-15"},
                           ny("2026-12-15", "09:40"))
        self.quiet(news.recheck, self.cfg, {}, self.plugin, self.script, self.h, self.rec, None,
                   now=ny("2026-12-15", "09:45"))
        self.assertEqual(self.rec.signal(row["id"])["news_result"], "block")
        self.execute("2026-12-15", "09:50")
        self.assertEqual(self.broker.orders[row["id"]].state, "cancelled")


class TestBrokerTrouble(Base):
    def test_no_connection_does_nothing_and_says_so_once(self):
        self.plugin.fake = br.NotConnected("dse")
        for day in ("2026-12-14", "2026-12-15"):
            report = self.daily(day)
            self.assertIsNone(report)
        self.assertEqual((self.rows(), self.book()), ([], None))
        self.assertEqual(len(self.messages(NOT_CONNECTED)), 1)
        self.assertIn("not connected", self.messages("not connected")[0]["body"])

    def test_an_unreadable_broker_gives_one_message_and_no_paper_day(self):
        self.holding()
        days = gate.paper_days(self.cfg, self.rec, self.h)
        with mock.patch.object(self.broker, "positions", side_effect=br.BrokerError("no line")):
            report = self.daily("2026-12-16")
            self.daily("2026-12-17")
            self.execute("2026-12-18")
        self.assertIn("Broker: not readable", report)
        self.assertEqual(len(self.messages(UNREADABLE)), 1)
        self.assertEqual(gate.paper_days(self.cfg, self.rec, self.h), days)

    def test_while_the_shares_differ_the_daily_run_changes_nothing(self):
        held = self.holding()
        sym = next(iter(held))
        self.broker.held[sym] *= 4  # as after a split
        before = (self.book(), self.rows(), self.rec.equity("dse", "paper"), self.rec.orders("dse"))
        report = self.daily("2026-12-16")
        self.daily("2026-12-17")
        self.assertEqual((self.book(), self.rows(), self.rec.equity("dse", "paper"), self.rec.orders("dse")), before)
        self.assertIn(f"{sym}: ours {held[sym]}, broker {held[sym] * 4}", report)
        self.assertIn("NO sell signal", report)
        self.assertEqual(len(self.messages(MISMATCH)), 1)

    def test_the_report_shows_both_cash_figures(self):
        report = self.daily("2026-12-14")
        self.assertIn("Broker cash BDT 100,000.00 · book cash BDT 100,000.00", report)


class TestOnceWhileItLasts(Base):
    def setUp(self):
        super().setUp()
        self.daily("2026-12-14")

    def test_cash_that_cannot_be_read_gives_one_message(self):
        with mock.patch.object(self.broker, "cash", side_effect=br.BrokerError("no line")):
            self.execute("2026-12-15", "09:35")
            self.execute("2026-12-15", "09:40")
        self.assertEqual(len(self.messages(UNREADABLE)), 1)
        self.assertEqual(self.broker.sent, [])

    def test_a_cancel_that_fails_again_later_is_told_again(self):
        self.execute("2026-12-15")
        self.stop()
        with mock.patch.object(self.broker, "cancel_order", side_effect=br.BrokerError("no line")):
            self.execute("2026-12-15", "11:00")
        self.rec.resume("dse", "lead", datetime.now(timezone.utc), password_ok=True)
        for o in list(self.broker.orders.values()):
            self.broker.end(o.client_order_id, "expired")
        self.execute("2026-12-15", "11:05")  # asks and sees they ended
        self.execute("2026-12-15", "11:10")  # nothing is open any more
        self.assertEqual(self.rec.block("dse", "unreadable"), [])

    def test_a_stop_undone_while_the_market_is_off_sends_nothing(self):
        self.execute("2026-12-15")
        for o in list(self.broker.orders.values()):
            self.broker.orders.pop(o.client_order_id)
        self.rec.db.execute("UPDATE broker_orders SET state = 'sending', acknowledged = false")
        self.broker.sent.clear()
        self.cfg["mode"] = "off"
        self.rec.stop("dse", "lead", datetime.now(timezone.utc))

        def undo(seconds):
            self.rec.resume("dse", "lead", datetime.now(timezone.utc), password_ok=True)

        self.quiet(executor.run, self.cfg, {}, self.plugin, self.script, self.h, self.rec, self.broker,
                   now=ny("2026-12-15", "09:40"), sleep=undo)
        self.assertEqual(self.broker.sent, [])

    def test_a_calendar_that_cannot_be_read_still_lets_stop_cancel(self):
        self.execute("2026-12-15")
        self.stop()
        with mock.patch.object(self.plugin, "session", side_effect=br.BrokerError("no calendar")):
            self.execute("2026-12-15", "11:00")
        self.assertEqual({o.state for o in self.broker.orders.values()}, {"cancelled"})


class TestMorePaths(Base):
    def test_a_later_larger_total_of_the_same_order_reaches_the_book(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        order = next(iter(self.broker.orders.values()))
        price = self.limits[order.client_order_id]
        self.broker.fill(order.client_order_id, 2, price)
        self.script.buy = False
        self.daily("2026-12-15")
        self.assertEqual(self.book()["positions"][order.symbol]["qty"], 2)
        self.broker.fill(order.client_order_id, 5, price)
        self.daily("2026-12-16")
        self.assertEqual(self.book()["positions"][order.symbol]["qty"], 5)
        self.assertEqual([o[3] for o in self.rec.orders("dse")], [5])

    def test_a_holiday_of_the_calendar_moves_the_trade_date(self):
        closed = {"2026-12-15"}
        real = self.plugin.session
        self.plugin.session = lambda day: None if day in closed else real(day)
        self.daily("2026-12-14")
        self.assertEqual({r["trade_date"] for r in self.rows("waiting")}, {"2026-12-16"})

    def test_the_named_zone_has_summer_time_and_the_market_date(self):
        dhaka = ZoneInfo("Asia/Dhaka")
        for when, hour in [("2026-07-15T19:30", 9), ("2026-12-15T20:30", 9)]:
            local = notify.local_time(self.cfg, datetime.fromisoformat(when).replace(tzinfo=dhaka))
            self.assertEqual((local.hour, local.minute), (hour, 30))
        self.assertEqual(self.plugin.today(datetime.fromisoformat("2026-12-16T03:30").replace(tzinfo=dhaka)), "2026-12-15")

    def test_an_order_in_an_unknown_state_stops_the_paper_day(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        self.broker.unreadable = True  # the status cannot be read; the positions can, and match
        report = self.daily("2026-12-15")
        self.assertIn("Not counted as a paper day: the state of an order", report)
        self.assertEqual(gate.paper_days(self.cfg, self.rec, self.h), 1)

    def test_a_broker_book_never_asks_for_a_confirmation_also_in_alert(self):
        book = Book(self.cfg, self.plugin, broker=True)
        book.last_close = {"S00": 50.0}
        rows = signals.rows(self.cfg, book, "alert", "2026-12-14", [{"sym": "S00", "side": "BUY", "why": "x"}], [])
        self.assertFalse(rows[0]["needs_confirm"])

    def test_restart_is_refused_for_a_broker_market(self):
        with mock.patch.object(run, "setup", return_value=(self.cfg, self.plugin, self.script, self.h)):
            with self.assertRaises(SystemExit) as stop:
                run.restart_market(self.rec, "dse")
        self.assertIn("repair", str(stop.exception))

    def test_execute_of_a_market_that_is_off_is_quiet_even_without_its_plug_in(self):
        args = mock.Mock(command="execute", market="us")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            run.command(args, self.rec)
        self.assertEqual(out.getvalue(), "")


def dhaka(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}+06:00")


class Clock:
    """The computer's clock in a test. It moves only when the test says so."""

    def __init__(self, test, start, *modules):
        self.t = start
        clock = self

        class Moving(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock.t.astimezone(tz)

        for module in modules:
            patcher = mock.patch.object(module, "datetime", Moving)
            patcher.start()
            test.addCleanup(patcher.stop)

    def during(self, test, owner, name, later):
        """The clock reads `later` once owner.name has been called: that step was slow."""
        real = getattr(owner, name)

        def slow(*args, **kwargs):
            self.t = later
            return real(*args, **kwargs)

        patcher = mock.patch.object(owner, name, side_effect=slow)
        patcher.start()
        test.addCleanup(patcher.stop)


class TestTheClockOfADailyRunDSE(tc.DBBase):
    """The trade date is decided when the run is saved, after the news step (task L7)."""

    def setUp(self):
        super().setUp()
        self.cfg["mode"] = "paper"
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            json.dump([f"S{i:02d}" for i in range(8)], f)
        self.clock = Clock(self, dhaka("2026-12-16", "09:55:00"), daily)

    def trade_dates(self, sleep=lambda s: None):
        with contextlib.redirect_stdout(io.StringIO()):
            daily.run(self.cfg, {}, tc.FakeBD(self.cfg), Script(), self.h, self.rec, today="2026-12-15", sleep=sleep)
        return {r["trade_date"] for r in self.rec.signals("dse") if r["state"] == "waiting"}

    def test_a_news_step_that_passes_the_opening_gives_the_next_day(self):
        self.clock.during(self, daily, "look", dhaka("2026-12-16", "10:04:00"))
        self.assertEqual(self.trade_dates(), {"2026-12-17"})

    def test_a_wait_for_a_stop_that_passes_the_opening_gives_the_next_day(self):
        self.clock.t = dhaka("2026-12-16", "09:59:50")
        self.rec.stop("dse", "lead", self.clock.t - timedelta(seconds=5))

        def undo(seconds):
            self.clock.t += timedelta(seconds=seconds)
            self.rec.resume("dse", "lead", self.clock.t - timedelta(seconds=seconds), password_ok=True)

        self.assertEqual(self.trade_dates(undo), {"2026-12-17"})
        self.assertGreater(self.clock.t, dhaka("2026-12-16", "10:00:00"))


class TestTheClockOfADailyRunWithABroker(Base):
    def setUp(self):
        super().setUp()
        self.clock = Clock(self, ny("2026-12-15", "09:25:00"), daily)

    def trade_dates(self, sleep=lambda s: None):
        self.quiet(daily.run, self.cfg, {}, self.plugin, self.script, self.h, self.rec, today="2026-12-14", sleep=sleep)
        return {r["trade_date"] for r in self.rows("waiting")}

    def test_a_news_step_that_passes_the_open_gives_the_next_session(self):
        self.clock.during(self, daily, "look", ny("2026-12-15", "09:34:00"))
        self.assertEqual(self.trade_dates(), {"2026-12-16"})

    def test_a_wait_for_a_stop_that_passes_the_open_gives_the_next_session(self):
        self.clock.t = ny("2026-12-15", "09:29:50")
        self.rec.stop("dse", "lead", self.clock.t - timedelta(seconds=5))

        def undo(seconds):
            self.clock.t += timedelta(seconds=seconds)
            self.rec.resume("dse", "lead", self.clock.t - timedelta(seconds=seconds), password_ok=True)

        self.assertEqual(self.trade_dates(undo), {"2026-12-16"})


class TestTheSendingTime(Base):
    """The first 60 minutes are checked with the time of sending, not the time the command started."""

    def setUp(self):
        super().setUp()
        self.daily("2026-12-14")
        self.clock = Clock(self, ny("2026-12-15", "10:29:50"), executor)

    def execute_now(self, sleep=lambda s: None):
        return "\n".join(self.quiet(executor.run, self.cfg, {}, self.plugin, self.script, self.h, self.rec,
                                    self.broker, sleep=sleep))

    def test_inside_the_hour_it_sends(self):
        self.execute_now()
        self.assertEqual(len(self.broker.sent), 3)

    def test_nothing_is_sent_after_a_wait_for_the_market_lock(self):
        self.clock.during(self, self.rec, "lock_market", ny("2026-12-15", "10:31:00"))
        self.execute_now()
        self.assertEqual(self.broker.sent, [])

    def test_nothing_is_sent_after_a_wait_for_a_stop(self):
        self.rec.stop("dse", "lead", self.clock.t - timedelta(seconds=5))

        def undo(seconds):
            self.clock.t += timedelta(seconds=seconds)
            self.rec.resume("dse", "lead", self.clock.t - timedelta(seconds=seconds), password_ok=True)

        self.execute_now(undo)
        self.assertEqual(self.broker.sent, [])

    def test_nothing_is_sent_after_slow_answers_of_the_broker(self):
        for slow in ("positions", "cash"):
            self.clock.t = ny("2026-12-15", "10:29:50")
            with self.subTest(slow):
                self.clock.during(self, self.broker, slow, ny("2026-12-15", "10:31:00"))
                self.execute_now()
                self.assertEqual((self.broker.sent, self.rows("placed")), ([], []))

    def test_the_hour_ends_between_two_orders(self):
        self.clock.during(self, self.broker, "place_order", ny("2026-12-15", "10:31:00"))
        self.execute_now()
        self.assertEqual(len(self.broker.sent), 1)

    def test_an_order_that_did_not_arrive_is_not_sent_again_after_the_hour(self):
        self.broker.drop = 1
        self.clock.during(self, self.broker, "place_order", ny("2026-12-15", "10:31:00"))
        self.execute_now()
        self.assertEqual(self.broker.sent, [])
        self.execute_now()
        self.assertEqual((self.broker.sent, self.rows("placed")), ([], []))


class TestTheClockOfANewsCheck(tc.DBBase):
    """In paper the book fills at the open, so news saved after it must not change the order (task L7)."""

    def setUp(self):
        super().setUp()
        self.cfg["mode"] = "paper"
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            json.dump([f"S{i:02d}" for i in range(8)], f)
        with contextlib.redirect_stdout(io.StringIO()):
            daily.run(self.cfg, {}, tc.FakeBD(self.cfg), Script(), self.h, self.rec, today="2026-12-15",
                      now=dhaka("2026-12-15", "17:00:00"))
        self.row = next(r for r in self.rec.signals("dse") if r["state"] == "waiting")
        self.rec.save_news("dse", self.row["symbol"], {"headline": "invented", "event": "trading_halt", "direction": "bad",
                                                        "url": "https://example.com/a", "published": "2026-12-15"},
                           dhaka("2026-12-16", "09:00:00"))
        self.clock = Clock(self, dhaka("2026-12-16", "09:55:00"), news)

    def result(self):
        with contextlib.redirect_stdout(io.StringIO()):
            news.recheck(self.cfg, {}, tc.FakeBD(self.cfg), Script(), self.h, self.rec, None)
        return self.rec.signal(self.row["id"])["news_result"]

    def test_before_the_opening_the_buy_is_blocked(self):
        self.assertEqual(self.result(), "block")

    def test_a_news_step_that_passes_the_opening_changes_nothing(self):
        self.clock.during(self, news, "gather", dhaka("2026-12-16", "10:04:00"))
        self.assertNotEqual(self.result(), "block")

    def test_a_wait_for_the_market_lock_that_passes_the_opening_changes_nothing(self):
        self.clock.during(self, self.rec, "lock_market", dhaka("2026-12-16", "10:04:00"))
        self.assertNotEqual(self.result(), "block")


class Repair(Base):
    def setUp(self):
        super().setUp()
        self.held = self.holding()
        self.sym = sorted(self.held)[0]

    def repair(self, answers, agree="yes"):
        lines = list(answers) + [agree]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            saved = repair.run(self.cfg, self.plugin, self.rec, lambda prompt="": lines.pop(0),
                               now=ny("2026-12-16", "08:00"))
        return saved, out.getvalue()


class TestRepair(Repair):
    def test_a_split_keeps_the_total_cost(self):
        before = self.book()
        old = before["positions"][self.sym]
        self.broker.held[self.sym] = old["qty"] * 4
        saved, out = self.repair(["split"])
        self.assertTrue(saved)
        after = self.book()
        new = after["positions"][self.sym]
        self.assertEqual(new["qty"], old["qty"] * 4)
        self.assertAlmostEqual(new["qty"] * new["px"], old["qty"] * old["px"])
        self.assertEqual((after["cash"], after["peak"]), (before["cash"], before["peak"]))
        self.assertIn(f"{self.sym}", out)
        self.assertEqual(self.broker.calls.count("place"), 3)  # only the three buys of before
        self.daily("2026-12-16")
        self.assertEqual(self.book()["positions"][self.sym]["qty"], old["qty"] * 4)
        self.assertEqual(len(self.messages(MISMATCH)), 0)

    def test_a_missing_share_is_sold_and_an_extra_one_bought_at_the_newest_close(self):
        close = tc.fake_frame(self.sym, "2026-12-15")["close"].iloc[-1]
        cash = self.book()["cash"]
        self.broker.held[self.sym] -= 2
        self.repair(["trade"])
        self.assertAlmostEqual(self.book()["cash"], cash + 2 * close * (1 - FEE))
        self.assertEqual(self.book()["positions"][self.sym]["qty"], self.held[self.sym] - 2)
        cash = self.book()["cash"]
        self.broker.held[self.sym] += 1
        self.repair(["trade"])
        self.assertAlmostEqual(self.book()["cash"], cash - close * (1 + FEE))

    def test_refused_when_the_cash_is_not_enough(self):
        self.broker.held[self.sym] += 1_000_000
        before = self.book()
        with self.assertRaises(SystemExit) as stop:
            self.repair(["trade"])
        self.assertIn("cash", str(stop.exception))
        self.assertEqual(self.book(), before)

    def test_without_yes_nothing_is_saved(self):
        before = self.book()
        self.broker.held[self.sym] += 1
        saved, _ = self.repair(["trade"], agree="y")
        self.assertFalse(saved)
        self.assertEqual(self.book(), before)

    def test_halted_stays_and_the_peak_never_goes_down(self):
        state = self.book()
        state["halted"], state["peak"] = True, 500000.0
        self.rec.put_state("dse", state)
        self.broker.held.pop(self.sym)
        self.repair(["trade"])
        self.assertEqual((self.book()["halted"], self.book()["peak"]), (True, 500000.0))
        self.assertNotIn(self.sym, self.book()["positions"])

    def test_refused_while_an_order_is_open(self):
        self.script.sell = True
        self.daily("2026-12-16")
        self.execute("2026-12-17")
        with self.assertRaises(SystemExit) as stop:
            self.repair([])
        self.assertIn("open", str(stop.exception))

    def test_no_split_from_nothing(self):
        self.broker.held["S07"] = 5
        with self.assertRaises(SystemExit):
            self.repair(["split"])


class TestRepairRecordsTheFills(Repair):
    """Fills that the repair itself takes into the book are written to `orders`, each exactly once."""

    def setUp(self):
        Base.setUp(self)  # without the three shares that Repair starts with

    def filled(self):
        """What the broker filled, as rows of `orders`."""
        return sorted((r["trade_date"], r["symbol"], r["side"], r["filled_qty"], r["filled_price"], "paper", r["reason"])
                      for r in self.rows("filled"))

    def recorded(self):
        return sorted(o for o in self.rec.orders("dse") if o[6] != "repair")

    def repairs(self):
        return [(o[1], o[2], o[3]) for o in self.rec.orders("dse") if o[6] == "repair"]

    def bought(self):
        """Three buys filled at the broker that no daily run has taken yet."""
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        self.fill_all()
        self.script.buy = False
        return sorted(self.broker.held)[0]

    def test_every_filled_buy_once_plus_the_repair_and_nothing_after_no(self):
        sym = self.bought()
        self.broker.held[sym] -= 1
        self.execute("2026-12-15", "09:45")  # it sees the fills and the difference
        book, signals = self.book(), self.rec.signals("dse")
        self.assertFalse(self.repair(["trade"], agree="no")[0])
        self.assertEqual((self.book(), self.rec.signals("dse"), self.rec.orders("dse")), (book, signals, []))
        self.assertTrue(self.repair(["trade"])[0])
        self.assertEqual(len(self.filled()), 3)
        self.assertEqual(self.recorded(), self.filled())
        self.assertEqual(self.repairs(), [(sym, "SELL", 1)])
        everything = self.rec.orders("dse")
        self.daily("2026-12-15")
        self.assertEqual(self.rec.orders("dse"), everything)
        self.daily("2026-12-15")
        self.daily("2026-12-16")
        self.assertEqual(self.rec.orders("dse"), everything)

    def test_a_part_fill_already_recorded_gets_the_final_total_once(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        first = self.rows()[0]
        self.broker.fill(first["id"], 2, first["last_close"])
        self.script.buy = False
        self.daily("2026-12-15")
        self.assertEqual([o[3] for o in self.rec.orders("dse")], [2])
        self.fill_all()
        self.broker.held[first["symbol"]] += 1
        self.assertTrue(self.repair(["trade"])[0])
        self.assertEqual(self.recorded(), self.filled())
        self.assertEqual(self.repairs(), [(first["symbol"], "BUY", 1)])

    def test_a_filled_sale_is_recorded_with_its_return(self):
        self.holding()
        self.script.sell = True
        self.daily("2026-12-16")
        self.execute("2026-12-17")
        self.fill_all()
        self.script.sell = False
        sym = sorted(r["symbol"] for r in self.rows("placed", "SELL") or self.rows(side="SELL"))[0]
        self.broker.held[sym] = self.broker.held.get(sym, 0) + 2
        lines = ["trade", "yes"]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertTrue(repair.run(self.cfg, self.plugin, self.rec, lambda prompt="": lines.pop(0),
                                       now=ny("2026-12-18", "08:00")))
        self.assertEqual(self.recorded(), self.filled())
        self.assertEqual(len(self.rec.sale_returns("dse", "paper")), 3)


class TestRepairSaysWhatTheBookRefuses(Repair):
    REFUSED = "Broker-এর একটি fill হিসাবে নেওয়া যায়নি"
    WHY = "2.5 is not a whole number of shares"

    def setUp(self):
        Base.setUp(self)
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        self.odd, *others = self.rows()
        self.broker.fill(self.odd["id"], 2.5, self.odd["last_close"])  # a fill the book cannot take
        self.broker.end(self.odd["id"], "cancelled")
        for row in others:
            self.broker.fill(row["id"], self.broker.orders[row["id"]].qty, row["last_close"])
        self.script.buy = False
        self.sym = self.odd["symbol"]

    def told(self):
        return [m["body"] for m in self.messages(self.REFUSED)]

    def test_the_lead_reads_it_before_yes_and_one_message_is_written_with_the_repair(self):
        self.broker.held[self.sym] = 2
        self.execute("2026-12-15", "09:45")
        before = self.book()
        saved, out = self.repair(["trade"], agree="no")
        self.assertFalse(saved)
        self.assertIn(f"BUY {self.sym}: {self.WHY}", out)
        self.assertEqual((self.told(), self.book(), self.rec.orders("dse")), ([], before, []))
        with mock.patch.object(self.rec, "put_block", side_effect=RuntimeError("power cut")):
            with self.assertRaises(RuntimeError):
                self.repair(["trade"])
        self.assertEqual((self.told(), self.book()), ([], before))  # rolled back together
        saved, out = self.repair(["trade"])
        self.assertTrue(saved)
        self.assertEqual(len(self.told()), 1)
        self.assertIn(self.sym, self.told()[0])
        self.daily("2026-12-15")
        self.daily("2026-12-16")
        self.assertEqual(len(self.told()), 1)

    def test_one_that_a_daily_run_already_reported_is_shown_and_not_written_again(self):
        self.daily("2026-12-15")
        self.assertEqual(len(self.told()), 1)
        self.broker.held[self.sym] += 1
        saved, out = self.repair(["trade"])
        self.assertTrue(saved)
        self.assertIn(f"BUY {self.sym}: {self.WHY}", out)
        self.assertEqual(len(self.told()), 1)


class TestOneAtATime(Base):
    def test_execute_and_repair_do_nothing_while_the_daily_run_holds_the_market(self):
        self.daily("2026-12-14")
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        other.lock_market("dse")
        self.assertIn("already running", self.execute("2026-12-15"))
        with self.assertRaises(SystemExit):
            self.quiet(repair.run, self.cfg, self.plugin, self.rec, lambda p="": "yes", now=ny("2026-12-15", "09:00"))
        self.assertEqual(self.broker.sent, [])


class Feeds(tc.DBBase):
    """What feeds the real book depends on the market, not on the mode."""

    def test_a_correction_after_alert_live_alert_still_works(self):
        import test_confirm_daily as cd
        t = cd.TestAlert("test_a_run_twice_takes_the_answer_once")
        t.setUp()
        self.addCleanup(t.doCleanups)
        self.addCleanup(t.tearDown)
        row = t.first()[0]
        t.answer(row["id"], 10, 50.0)
        t.run_day("2026-12-15", "alert")
        t.run_day("2026-12-16", "live")
        t.run_day("2026-12-17", "alert")
        t.answer(row["id"], 4, 50.0)
        t.run_day("2026-12-20", "alert")
        self.assertEqual(t.real()["positions"][row["symbol"]]["qty"], 4)


class Chaos(br.FakeBroker):
    """A broker that behaves badly, by chance."""

    def __init__(self, rng):
        super().__init__(cash=1e7)
        self.rng, self.twice, self.limit = rng, [], {}

    def place_order(self, client_order_id, symbol, side, qty, limit_price):
        if client_order_id in self.orders:
            self.twice.append(client_order_id)
        self.on_place = "reject" if self.rng.random() < 0.08 else "open"
        self.drop = int(self.rng.random() < 0.1)
        self.lose_reply = int(self.rng.random() < 0.15)
        self.limit[client_order_id] = limit_price
        return super().place_order(client_order_id, symbol, side, qty, limit_price)

    def work(self):
        """Some open orders fill, partly or fully, at their limit or better; some end."""
        for o in list(self.orders.values()):
            chance = self.rng.random()
            if o.state not in br.OPEN or chance > 0.7:
                continue
            limit = self.limit.get(o.client_order_id, 1.0)
            price = limit * (0.99 if o.side == "BUY" else 1.01)
            if o.avg_price:
                price = o.avg_price
            if chance < 0.45:
                self.fill(o.client_order_id, o.qty, price)
            elif chance < 0.6 and o.qty - o.filled_qty > 1:
                self.fill(o.client_order_id, o.filled_qty + self.rng.randint(1, int(o.qty - o.filled_qty) - 1), price)
            else:
                self.end(o.client_order_id, self.rng.choice(["cancelled", "expired"]))


class Coin:
    """A strategy that decides by chance, the same every time it is asked."""
    name = "sma_20_50"

    def __init__(self, seed):
        self.seed = seed

    def prepare(self, df):
        return df.copy()

    def signal(self, df, i, holding):
        roll = zlib.crc32(f"{self.seed}{df.index[i]}{df.iloc[i]['close']}".encode()) % 10
        if holding:
            return ("SELL", "coin") if roll < 3 else None
        return ("BUY", "coin") if roll < 5 else None


class Crash(BaseException):
    pass


class TestRandomRun(Base):
    """Many days with part fills, late fills, rejects, lost replies, crashes, Stop and mismatch."""

    def check(self, what, finished=True):
        """finished: the run before came to its end. After a crash only the next run can ask the broker again."""
        state = self.book()
        if state is None:
            return
        self.assertGreaterEqual(state["cash"], -1e-9, what)
        self.assertEqual(self.broker.twice, [], what)
        if not finished:
            return
        p = executor.Pass(self.cfg, self.plugin, self.rec, self.broker, None, "2026-01-01", "paper", print, None)
        expected = {s: q for s, q in p.expected().items() if q}
        blocked = any(self.rec.block("dse", kind) for kind in ("mismatch", "unknown", "unreadable"))
        if expected != self.broker.positions():
            self.assertTrue(blocked, f"{what}: ours {expected}, broker {self.broker.positions()}")

    def maybe_crash(self, rng, fn):
        """Run fn; sometimes the process dies at a random write or broker call. Returns False when it did."""
        if rng.random() > 0.25:
            fn()
            return True
        target, name = rng.choice([(self.rec, "add_broker_order"), (self.rec, "update_broker_order"),
                                   (self.rec, "set_signal"), (self.rec, "put_state"), (self.rec, "put_safety"),
                                   (self.broker, "place_order"), (self.broker, "order_status")])
        real, left = getattr(target, name), [rng.randint(0, 2)]

        def die(*args, **kwargs):
            if left[0]:
                left[0] -= 1
                return real(*args, **kwargs)
            if rng.random() < 0.5:
                real(*args, **kwargs)
            raise Crash

        setattr(target, name, die)
        try:
            fn()
            return True
        except Crash:
            self.crashes += 1
            return False
        finally:
            delattr(target, name)

    def run_seed(self, seed):
        rng = random.Random(seed)
        self.rec.close()
        self.rec = testdb.fresh()
        self.addCleanup(self.rec.close)
        self.cfg.update(slot=0.2, max_positions=5, kill_drawdown=rng.choice([0.2, 0.01]))
        self.broker = self.plugin.fake = Chaos(rng)
        self.script = Coin(seed)
        day = date(2026, 9, 1)
        self.crashes = 0
        for n in range(45):
            day += timedelta(days=1)
            if day.weekday() > 4:
                continue
            today = day.isoformat()
            for clock in ("09:31", "09:36", "09:41", "12:00", "15:55"):
                if rng.random() < 0.04:
                    self.stop()
                self.broker.unreadable = rng.random() < 0.05
                finished = self.maybe_crash(rng, lambda: self.execute(today, clock))
                self.check(f"seed {seed} {today} {clock}", finished)
                self.broker.unreadable = False
                self.broker.work()
                if self.rec.flags("dse") and self.rec.flags("dse")["stopped"] and rng.random() < 0.3:
                    self.rec.resume("dse", "lead", datetime.now(timezone.utc), password_ok=True)
            for o in list(self.broker.orders.values()):  # the day ends
                if o.state in br.OPEN and rng.random() < 0.95:
                    self.broker.end(o.client_order_id, "expired")
            held = sorted(self.broker.positions())
            if held and rng.random() < 0.05:  # someone touches the account
                sym = rng.choice(held)
                self.broker.held[sym] += rng.choice([1, -1])
                finished = self.maybe_crash(rng, lambda: self.daily(today))
                self.check(f"seed {seed} {today} touched", finished)
                if self.rec.block("dse", "mismatch") and rng.random() < 0.7:
                    with contextlib.suppress(SystemExit):
                        self.quiet(repair.run, self.cfg, self.plugin, self.rec,
                                   lambda p="": "yes" if "yes" in p else "trade", now=ny(today, "18:00"))
                    self.check(f"seed {seed} {today} repaired")
            finished = self.maybe_crash(rng, lambda: self.daily(today))
            self.check(f"seed {seed} {today} daily", finished)
        filled = [o for o in self.broker.orders.values() if o.filled_qty]
        keys = [r[0] for r in self.rec.db.execute("SELECT key FROM orders").fetchall()]
        self.assertEqual(len(keys), len(set(keys)))
        return len(self.broker.sent), len(filled), self.crashes

    def test_many_days(self):
        totals = [self.run_seed(seed) for seed in range(12)]
        self.assertGreater(sum(sent for sent, _, _ in totals), 150, totals)
        self.assertGreater(sum(filled for _, filled, _ in totals), 80, totals)
        self.assertGreater(sum(crashes for _, _, crashes in totals), 50, totals)


class TestCrontabExecute(unittest.TestCase):
    """The lines are in Dhaka time; the US market opens at 19:30 there in summer and 20:30 in winter."""

    def minutes(self):
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "deploy", "crontab"),
                  encoding="utf-8") as f:
            return [l.split(None, 5) for l in f if "execute us" in l and not l.startswith("#")]

    def field(self, text, value, low, high):
        for part in text.split(","):
            part, _, step = part.partition("/")
            a, _, b = part.partition("-")
            start, end = (low, high) if a == "*" else (int(a), int(b or a))
            if start <= value <= end and (value - start) % int(step or 1) == 0:
                return True
        return False

    def runs(self, when):
        return any(self.field(l[0], when.minute, 0, 59) and self.field(l[1], when.hour, 0, 23)
                   and self.field(l[4], when.isoweekday() % 7, 0, 6) for l in self.minutes())

    def test_every_five_minutes_of_the_session_in_summer_and_winter(self):
        dhaka = ZoneInfo("Asia/Dhaka")
        for monday in ("2026-07-13", "2026-12-14", "2027-03-15", "2027-11-08"):
            for offset in range(5):
                day = (date.fromisoformat(monday) + timedelta(days=offset)).isoformat()
                when = ny(day, "09:30")
                while when <= ny(day, "16:00"):
                    self.assertTrue(self.runs(when.astimezone(dhaka)), when)
                    when += timedelta(minutes=5)


if __name__ == "__main__":
    unittest.main()
