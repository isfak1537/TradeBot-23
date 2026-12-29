"""Signals, the equity curve, the capital limit in the database and `run.py limit`."""
import contextlib
import io
import json
import os
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_core as tc
import testdb
from core import config, daily, gate, signals
from core.book import Book
import run

DHAKA = timezone(timedelta(hours=6))
FEE = 0.004


def at(day, clock="15:00"):
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=DHAKA)


class TestTradeDate(tc.Base):
    def market(self, name):
        return config.market(name)

    def test_every_market_names_its_trading_days(self):
        # 2026-12-17 is a Thursday, 2026-12-18 a Friday.
        for name, after_thursday, after_friday in [("dse", "2026-12-20", "2026-12-20"), ("cse", "2026-12-20", "2026-12-20"),
                                                   ("binance", "2026-12-18", "2026-12-19"), ("us", "2026-12-18", "2026-12-21")]:
            cfg = self.market(name)
            self.assertEqual((signals.trade_date(cfg, "2026-12-17"), signals.trade_date(cfg, "2026-12-18")),
                             (after_thursday, after_friday), name)

    def test_dse_and_cse_open_at_ten_in_dhaka(self):
        for name in ("dse", "cse"):
            self.assertEqual(self.market(name)["opens"], "10:00+06:00")

    def test_today_counts_only_before_the_market_opens(self):
        cfg = self.market("dse")
        for clock, day in [("09:00", "2026-12-15"), ("09:59", "2026-12-15"), ("10:00", "2026-12-16"), ("15:00", "2026-12-16")]:
            self.assertEqual(signals.trade_date(cfg, "2026-12-14", at("2026-12-15", clock)), day, clock)

    def test_the_time_of_the_run_is_read_in_dhaka(self):
        # 03:00 UTC is 09:00 in Dhaka; 05:00 UTC is 11:00.
        cfg = self.market("dse")
        for hour, day in [(3, "2026-12-15"), (5, "2026-12-16")]:
            now = datetime(2026, 12, 15, hour, tzinfo=timezone.utc)
            self.assertEqual(signals.trade_date(cfg, "2026-12-14", now), day)

    def test_never_the_signal_date_itself_or_earlier(self):
        self.assertEqual(signals.trade_date(self.market("dse"), "2026-12-14", at("2026-12-14", "08:00")), "2026-12-15")

    def test_without_an_opening_time_today_does_not_count(self):
        self.assertEqual(signals.trade_date(self.market("binance"), "2026-12-14", at("2026-12-16", "08:00")), "2026-12-17")

    def test_a_market_without_trading_days_stops(self):
        with self.assertRaises(SystemExit) as stop:
            signals.trade_date({"name": "xx"}, "2026-12-14")
        self.assertIn("trading_days", str(stop.exception))


class TestRows(tc.Base):
    def book(self, limit=None, cash=100000.0, equity=100000.0, held=None, closes=None):
        positions = {s: {"qty": q, "px": 100.0, "d": "2026-12-01", "k": 0} for s, q in (held or {}).items()}
        state = {"cash": cash, "equity": equity, "peak": equity, "positions": positions, "last_close": closes or {}}
        return Book(self.cfg, tc.FakeBD(self.cfg), state, limit=limit)

    def rows(self, book, mode, orders, low=()):
        return signals.rows(self.cfg, book, mode, "2026-12-14", orders, list(low), at("2026-12-14"))

    def buy(self, sym, **more):
        return dict({"sym": sym, "side": "BUY", "why": "rule"}, **more)

    def test_real_buy_uses_the_amount_the_book_reserved(self):
        row, = self.rows(self.book(5000, closes={"AAA": 33.0}), "alert", [self.buy("AAA", amount=500.0)])
        self.assertEqual(row, {
            "id": "dse-2026-12-15-AAA-BUY", "market": "dse", "currency": "BDT", "mode": "alert",
            "signal_date": "2026-12-14", "trade_date": "2026-12-15", "symbol": "AAA", "side": "BUY",
            "suggested_qty": 15, "last_close": 33.0, "low_balance": False, "available": 500.0,
            "one_share_cost": 33.14, "state": "waiting", "news_result": "buy", "needs_confirm": True,
            "reason": "rule", "news_reason": None, "news_checked": False})

    def test_low_balance_from_the_real_book(self):
        low = {"sym": "AAA", "why": "rule", "cost": 602.4, "available": 499.999}
        row, = self.rows(self.book(5000, closes={"AAA": 600.0}), "alert", [], [low])
        self.assertEqual((row["id"], row["suggested_qty"], row["low_balance"], row["available"], row["one_share_cost"]),
                         ("dse-2026-12-15-AAA-BUY", 0, True, 499.99, 602.4))

    def test_sell_is_the_quantity_held_and_has_no_amounts(self):
        book = self.book(5000, held={"AAA": 7}, closes={"AAA": 120.0})
        row, = self.rows(book, "live", [{"sym": "AAA", "side": "SELL", "why": "rule"}])
        self.assertEqual((row["suggested_qty"], row["available"], row["one_share_cost"], row["news_result"],
                          row["low_balance"], row["needs_confirm"]), (7, None, None, "sell", False, False))

    def test_paper_shares_the_cash_between_waiting_buys_in_order(self):
        book = self.book(cash=15000.0, closes={"AAA": 100.0, "BBB": 100.0, "CCC": 100.0})
        rows = self.rows(book, "paper", [self.buy("AAA"), self.buy("BBB"), self.buy("CCC")])
        self.assertEqual([(r["available"], r["suggested_qty"], r["low_balance"]) for r in rows],
                         [(10000.0, 99, False), (5000.0, 49, False), (0.0, 0, True)])
        self.assertEqual(rows[0]["id"], "dse-paper-2026-12-15-AAA-BUY")
        self.assertFalse(rows[0]["needs_confirm"])

    def test_a_share_dearer_than_one_order_takes_no_paper_cash(self):
        book = self.book(cash=100000.0, closes={"AAA": 20000.0, "BBB": 100.0})
        rows = self.rows(book, "paper", [self.buy("AAA"), self.buy("BBB")])
        self.assertEqual([(r["low_balance"], r["available"]) for r in rows], [(True, 10000.0), (False, 10000.0)])


class SignalsBase(tc.DBBase):
    def setUp(self):
        super().setUp()
        self.cfg["news_unchecked"] = "buy"  # these tests have no news check; without it no alert buy passes
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            json.dump([f"S{i:02d}" for i in range(30)], f)
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 100000)
        self.script = tc.Script()
        self.appr = {"client_approved": True, "paper_days_required": 3, "legal_ok": True}

    def run_day(self, day, mode="paper", now=None, until=None, script=None, plugin=tc.FakeLive):
        """until: the newest price date the source has, when it is older than the run."""
        self.cfg["mode"] = mode
        p = plugin(self.cfg)
        if until:
            load = p.load_history
            p.load_history = lambda start, end, **kw: load(start, min(end, until), **kw)
        with contextlib.redirect_stdout(io.StringIO()):
            return daily.run(self.cfg, self.appr, p, script or self.script, self.h, self.rec, today=day,
                             now=now or at(day))

    def signals(self, state=None, mode=None):
        return [r for r in self.rec.signals("dse")
                if (state is None or r["state"] == state) and (mode is None or r["mode"] == mode)]

    def server(self, statement, params=()):
        with testdb.connect(testdb.as_user("tradebot_server")) as c:
            c.execute("SET search_path TO tradebot")
            c.execute(statement, params)

    def row(self, signal_id):
        return next(r for r in self.rec.signals("dse") if r["id"] == signal_id)


class TestDailySignals(SignalsBase):
    def test_every_order_in_the_report_has_a_waiting_row(self):
        report = self.run_day("2026-12-14")
        pending = self.rec.get_state("dse")["pending"]
        rows = self.signals()
        self.assertEqual(len(rows), 10)
        self.assertEqual({r["symbol"] for r in rows}, {o["sym"] for o in pending})
        for r in rows:
            self.assertEqual((r["id"], r["state"], r["mode"], r["signal_date"], r["trade_date"], r["filled_qty"],
                              r["filled_price"]),
                             (f"dse-paper-2026-12-15-{r['symbol']}-BUY", "waiting", "paper", "2026-12-14", "2026-12-15",
                              0, None))
            self.assertIn(f"BUY {r['symbol']}", report)

    def test_prices_of_wednesday_run_on_friday(self):
        self.run_day("2026-12-18", until="2026-12-16")
        rows = self.signals()
        self.assertTrue(rows)
        self.assertEqual({(r["state"], r["signal_date"], r["trade_date"]) for r in rows},
                         {("waiting", "2026-12-16", "2026-12-20")})

    def test_prices_of_monday_run_on_tuesday_after_the_open(self):
        self.run_day("2026-12-15", until="2026-12-14", now=at("2026-12-15", "15:00"))
        self.assertEqual({(r["state"], r["trade_date"]) for r in self.signals()}, {("waiting", "2026-12-16")})

    def test_prices_of_monday_run_on_tuesday_before_the_open(self):
        self.run_day("2026-12-15", until="2026-12-14", now=at("2026-12-15", "09:00"))
        self.assertEqual({(r["state"], r["trade_date"]) for r in self.signals()}, {("waiting", "2026-12-15")})

    def test_the_paper_date_changes_no_fill(self):
        self.run_day("2026-12-18", until="2026-12-14")
        self.run_day("2026-12-18", until="2026-12-15")
        self.assertEqual({o[0] for o in self.rec.orders("dse")}, {"2026-12-15"})

    def test_next_run_marks_paper_rows_filled_with_what_the_book_did(self):
        self.run_day("2026-12-14")
        self.script.buy = False
        self.run_day("2026-12-15")
        fills = {o[1]: o for o in self.rec.orders("dse")}
        self.assertTrue(fills)
        for r in self.signals():
            done = fills.get(r["symbol"])
            self.assertEqual((r["state"], r["filled_qty"], r["filled_price"]),
                             ("filled", done[3], done[4]) if done else ("expired", 0, None), r["id"])

    def test_an_unfilled_row_expires(self):
        self.rec.set_capital_limit("dse", 1000)
        self.run_day("2026-12-14", "alert")
        first = [r["id"] for r in self.signals()]
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        # The real book fills on its own until task L8, but only the client's answer makes a row "filled".
        self.assertEqual({self.row(i)["state"] for i in first}, {"expired"})

    def test_a_run_without_new_prices_leaves_rows_open(self):
        self.run_day("2026-12-14")
        before = self.signals()
        self.assertIsNone(self.run_day("2026-12-15", until="2026-12-14"))
        self.assertEqual(self.signals(), before)

    def test_the_same_id_from_a_newer_price_date_stays_open(self):
        self.run_day("2026-12-14")
        self.script.buy, self.script.sell = False, True
        # Tuesday's prices, run late on Wednesday: the sells are for Thursday.
        self.run_day("2026-12-16", until="2026-12-15", now=at("2026-12-16", "15:00"))
        sells = self.signals("waiting")
        self.assertTrue(sells)
        self.assertEqual({(r["side"], r["trade_date"]) for r in sells}, {("SELL", "2026-12-17")})
        # Wednesday's prices arrive that evening. The shares are not settled, so the same sells are still waiting.
        self.run_day("2026-12-16", now=at("2026-12-16", "20:00"))
        pending = {o["sym"] for o in self.rec.get_state("dse")["pending"] if o["side"] == "SELL"}
        self.assertEqual(pending, {r["symbol"] for r in sells})
        self.assertEqual(self.signals("waiting"), sells)

    def test_an_answered_row_is_never_overwritten(self):
        self.run_day("2026-12-14", "alert")
        first = self.signals()[0]["id"]
        self.server("UPDATE signals SET state = 'placed' WHERE id = %s", (first,))
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        self.assertEqual(self.row(first)["state"], "placed")

    def test_missed_days_in_the_real_book_are_saved_as_expired(self):
        self.run_day("2026-12-14", "alert", script=tc.DatedScript(), plugin=tc.TaggedBD)
        script = tc.DatedScript(buys={("S00", "2026-12-15"), ("S01", "2026-12-18")})
        self.run_day("2026-12-18", "alert", script=script, plugin=tc.TaggedBD)
        rows = {r["symbol"]: (r["state"], r["signal_date"], r["trade_date"]) for r in self.signals()}
        self.assertEqual(rows, {"S00": ("expired", "2026-12-15", "2026-12-16"),
                                "S01": ("waiting", "2026-12-18", "2026-12-20")})

    def test_missed_days_in_the_paper_book_are_not_saved(self):
        self.run_day("2026-12-14", script=tc.DatedScript(), plugin=tc.TaggedBD)
        script = tc.DatedScript(buys={("S00", "2026-12-15"), ("S01", "2026-12-18")})
        self.run_day("2026-12-18", script=script, plugin=tc.TaggedBD)
        self.assertEqual([r["symbol"] for r in self.signals()], ["S01"])

    def test_an_alert_run_expires_the_paper_rows(self):
        self.run_day("2026-12-14")
        self.assertTrue(self.signals("waiting", "paper"))
        self.run_day("2026-12-14", "alert")
        self.assertEqual(self.signals("waiting", "paper"), [])

    def test_off_expires_the_paper_rows(self):
        self.run_day("2026-12-14")
        self.run_day("2026-12-14", "off")
        self.assertEqual(self.signals("waiting"), [])
        self.assertEqual(len(self.signals("expired")), 10)

    def test_off_expires_the_real_rows(self):
        self.run_day("2026-12-14", "alert")
        self.run_day("2026-12-14", "off")
        self.assertEqual(self.signals("waiting"), [])
        self.assertTrue(self.signals("expired"))

    def test_equity_has_one_row_for_every_processed_date(self):
        self.run_day("2026-12-14")
        self.run_day("2026-12-16")
        rows = self.rec.equity("dse", "paper")
        self.assertEqual([r["date"] for r in rows], ["2026-12-14", "2026-12-15", "2026-12-16"])
        state = self.rec.get_state("dse")
        self.assertEqual((rows[-1]["with_news"], rows[-1]["without_news"], rows[-1]["cash"], rows[-1]["start_value"],
                          rows[-1]["mode"]),
                         (state["equity"], state["equity"], state["cash"], 100000.0, "paper"))

    def test_alert_to_live_keeps_one_curve(self):
        self.run_day("2026-12-14", "alert")
        self.run_day("2026-12-15", "live")
        rows = self.rec.equity("dse", "real")
        self.assertEqual([(r["date"], r["mode"]) for r in rows], [("2026-12-14", "alert"), ("2026-12-15", "live")])
        self.assertEqual(self.rec.equity("dse", "paper"), [])

    def test_a_crash_leaves_no_signal_and_no_equity(self):
        self.run_day("2026-12-14")
        before = self.signals(), self.rec.equity("dse", "paper"), self.rec.get_state("dse")
        with mock.patch.object(self.rec, "add_paper_day", side_effect=RuntimeError("crash")):
            with self.assertRaises(RuntimeError):
                self.run_day("2026-12-15")
        self.assertEqual((self.signals(), self.rec.equity("dse", "paper"), self.rec.get_state("dse")), before)

    def test_the_same_signal_written_twice_does_nothing(self):
        self.run_day("2026-12-14")
        row = self.signals()[0]
        columns = {k: v for k, v in row.items() if k not in ("filled_qty", "filled_price", "created")}
        self.assertFalse(self.rec.add_signal(dict(columns, reason="other")))
        self.assertEqual(self.row(row["id"]), row)


class TestClosingAgainstAnAnswer(SignalsBase):
    def test_an_answer_given_at_the_same_time_wins(self):
        self.run_day("2026-12-14", "alert")
        first = self.signals()[0]["id"]
        with testdb.connect(testdb.as_user("tradebot_server")) as server:
            with server.transaction():
                server.execute("UPDATE tradebot.signals SET state = 'filled', filled_qty = 2, filled_price = 9 "
                               "WHERE id = %s", (first,))
                thread = threading.Thread(target=lambda: self.rec.close_signals("dse", "real", "2026-12-15"))
                thread.start()
                thread.join(0.3)
                self.assertTrue(thread.is_alive())  # the bot waits for the answer to be saved
            thread.join(10)
        row = self.row(first)
        self.assertEqual((row["state"], row["filled_qty"], row["filled_price"]), ("filled", 2, 9))
        self.assertEqual(len(self.signals("waiting")), 0)


class TestCapitalLimitInTheDatabase(SignalsBase):
    def setUp(self):
        super().setUp()
        self.rec.close()
        self.rec = testdb.fresh()  # no limit yet
        self.addCleanup(self.rec.close)
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)

    def check(self, appr):
        checks = gate.live_checks(self.cfg, appr, self.rec, "sma_20_50", self.h, tc.FakeLive(self.cfg))
        return next(c for c in checks if c[0] == "client approval")

    def test_without_a_row_alert_is_refused_and_says_how_to_set_it(self):
        report = self.run_day("2026-12-14", "alert")
        self.assertIn("mode PAPER", report)
        self.assertIn("run.py limit dse <amount>", report)

    def test_max_capital_in_approvals_is_not_read(self):
        _, ok, why = self.check(dict(self.appr, max_capital=5000))
        self.assertFalse(ok)
        self.assertIn("max_capital in approvals.json is no longer read", why)

    def test_the_newest_row_counts(self):
        self.rec.set_capital_limit("dse", 9000)
        self.rec.set_capital_limit("dse", 1000)
        self.rec.set_capital_limit("cse", 7000)
        self.assertEqual((self.rec.capital_limit("dse"), self.rec.capital_limit("us")), (1000.0, None))
        self.run_day("2026-12-14", "alert")
        self.assertEqual(self.rec.get_state("dse", "real")["funded"], 1000.0)

    def test_the_client_must_still_approve(self):
        self.rec.set_capital_limit("dse", 1000)
        self.assertFalse(self.check(dict(self.appr, client_approved=False))[1])
        self.assertTrue(self.check(self.appr)[1])


class TestRunLimit(tc.DBBase):
    def command(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["run.py", "limit", *args]), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, {"DATABASE_URL": testdb.as_user("tradebot_bot")}):
            run.main()
        return out.getvalue()

    def rows(self):
        with testdb.connect(testdb.URL) as c:
            return c.execute("SELECT market, max_capital::float8, set_by FROM tradebot.capital_limits ORDER BY id").fetchall()

    def test_the_lead_sets_the_limit(self):
        self.assertIn("BDT 5,000.00", self.command("dse", "5000"))
        self.assertEqual(self.rows(), [("dse", 5000.0, "lead")])

    def test_bad_amounts_and_markets_save_nothing(self):
        for args in (["dse"], ["dse", "0"], ["dse", "-1"], ["dse", "nan"], ["dse", "inf"], ["dse", "much"],
                     ["dse", "1000000000001"], ["mars", "5"], []):
            with self.assertRaises(SystemExit, msg=args):
                self.command(*args)
        self.assertEqual(self.rows(), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
