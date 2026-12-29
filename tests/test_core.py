import contextlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
import zlib

import numpy as np
import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdb  # noqa: E402
from core import backtest, config, daily, gate, strategy as strat  # noqa: E402
from core.book import Book  # noqa: E402
from plugins.local_bd import LocalBD  # noqa: E402

REAL_ROOT = config.ROOT


def fake_frame(sym, end="2026-12-21"):
    rng = np.random.default_rng(zlib.crc32(sym.encode()))
    d = pd.bdate_range("2024-12-22", "2026-12-21")
    drift = rng.normal(0.0005, 0.001)
    c = 50 * np.exp(np.cumsum(rng.normal(drift, 0.02, len(d))))
    o = c * (1 + rng.normal(0, 0.004, len(d)))
    h, l = np.maximum(o, c) * 1.01, np.minimum(o, c) * 0.99
    k = rng.integers(0, len(d), 5)
    h[k] = l[k] = c[k]
    df = pd.DataFrame({"date": d.strftime("%Y-%m-%d"), "open": o, "high": h, "low": l, "close": c, "volume": rng.integers(1000, 100000, len(d))})
    return df[df["date"] <= end].reset_index(drop=True)


class FakeBD(LocalBD):
    def symbols(self):
        return [f"S{i:02d}" for i in range(40)]

    def load_history(self, start, end, symbols=None, use_cache=True):
        syms = symbols if symbols is not None else self.symbols()
        return {s: fake_frame(s, end) for s in syms}


class FakeLive(FakeBD):
    def live_ready(self):
        return True, "test key present"


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        shutil.copytree(os.path.join(REAL_ROOT, "config"), os.path.join(self.tmp, "config"))
        shutil.copytree(os.path.join(REAL_ROOT, "strategies"), os.path.join(self.tmp, "strategies"))
        config.ROOT = self.tmp
        self.cfg = config.market("dse")
        self.cfg["cache_dir"] = "data/cache"
        self.st = strat.load("sma_20_50")
        self.h = strat.code_hash("sma_20_50")

    def tearDown(self):
        config.ROOT = REAL_ROOT
        shutil.rmtree(self.tmp)


class DBBase(Base):
    """For tests that save or read data. They need the PostgreSQL test database."""

    def setUp(self):
        testdb.need()
        super().setUp()
        self.rec = testdb.fresh()
        self.addCleanup(self.rec.close)


def setUpModule():
    if testdb.WINDOWS and not testdb.URL:
        print(testdb.SKIPPED, file=sys.stderr)


class TestRules(Base):
    def test_circuit_breaker(self):
        p = FakeBD(self.cfg)
        self.assertTrue(p.locked({"high": 110, "low": 110, "close": 110}, 100, "up"))
        self.assertFalse(p.locked({"high": 111, "low": 105, "close": 110}, 100, "up"))
        self.assertTrue(p.locked({"high": 645, "low": 645, "close": 645}, 600, "up"))
        self.assertTrue(p.locked({"high": 90, "low": 90, "close": 90}, 100, "down"))

    def test_settlement_days(self):
        p = FakeBD(self.cfg)
        self.assertEqual(p.settle_days("2026-12-24"), 2)
        self.assertEqual(p.settle_days("2027-01-04"), 1)


class TestBacktestSaved(DBBase):
    def test_backtest_holds_two_days_and_skips_funds(self):
        p = FakeBD(self.cfg)
        s = backtest.run(self.cfg, p, self.st, self.h, self.rec)
        trades = pd.read_csv(os.path.join(self.tmp, "records", "dse", "backtest_trades.csv"))
        dates = list(pd.read_csv(os.path.join(self.tmp, "records", "dse", "backtest_equity.csv"))["date"])
        idx = {d: i for i, d in enumerate(dates)}
        self.assertGreater(len(trades), 0)
        self.assertGreaterEqual(min(idx[e] - idx[b] for b, e in zip(trades.entry, trades.exit)), 2)
        self.assertIn("passed", s)
        self.assertEqual(self.rec.latest_report("dse", "sma_20_50")["strategy_hash"], self.h)


class TestGate(DBBase):
    def test_live_refused_for_local_without_api(self):
        self.cfg["mode"] = "live"
        mode, fails = gate.resolve_mode(self.cfg, config.approvals("dse"), self.rec, "sma_20_50", self.h, FakeBD(self.cfg))
        self.assertEqual(mode, "paper")
        names = {f[0] for f in fails}
        self.assertTrue({"backtest passed", "paper run", "client approval", "legal opinion", "order route and keys"} <= names)

    def test_live_allowed_only_when_everything_passes(self):
        self.cfg["mode"] = "live"
        appr = {"client_approved": True, "paper_days_required": 3, "legal_ok": True}
        self.rec.set_capital_limit("dse", 5000)
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        mode, fails = gate.resolve_mode(self.cfg, appr, self.rec, "sma_20_50", self.h, FakeLive(self.cfg))
        self.assertEqual((mode, fails), ("live", []))
        mode, fails = gate.resolve_mode(self.cfg, dict(appr, legal_ok=False), self.rec, "sma_20_50", self.h, FakeLive(self.cfg))
        self.assertEqual(mode, "alert")

    def test_changed_strategy_cancels_report(self):
        self.rec.save_report("dse", "sma_20_50", "oldhash", True, {})
        checks = gate.live_checks(self.cfg, {}, self.rec, "sma_20_50", self.h, FakeBD(self.cfg))
        self.assertIn("changed", checks[0][2])
        self.assertFalse(checks[0][1])

    def test_failed_backtest_blocks(self):
        self.rec.save_report("dse", "sma_20_50", self.h, False, {})
        self.assertFalse(gate.live_checks(self.cfg, {}, self.rec, "sma_20_50", self.h, FakeBD(self.cfg))[0][1])

    def ready_for_alert(self, passed=True):
        self.rec.save_report("dse", "sma_20_50", self.h, passed, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 5000)
        return {"client_approved": True, "paper_days_required": 3}

    def mode_for(self, requested, appr, plugin=FakeBD):
        self.cfg["mode"] = requested
        mode, fails = gate.resolve_mode(self.cfg, appr, self.rec, "sma_20_50", self.h, plugin(self.cfg))
        return mode, [f[0] for f in fails]

    def test_alert_allowed_when_its_checks_pass(self):
        self.assertEqual(self.mode_for("alert", self.ready_for_alert()), ("alert", []))

    def test_alert_refused_after_failed_backtest(self):
        appr = self.ready_for_alert(passed=False)
        self.assertEqual(self.mode_for("alert", appr), ("paper", ["backtest passed"]))

    def test_alert_refused_without_backtest_paper_run_or_approval(self):
        self.assertEqual(self.mode_for("alert", {}), ("paper", ["backtest passed", "paper run", "client approval"]))

    def test_alert_refused_when_a_limit_is_missing(self):
        appr = self.ready_for_alert()
        self.cfg["kill_drawdown"] = 0
        self.assertEqual(self.mode_for("alert", appr), ("paper", ["limits armed"]))

    def test_refused_live_never_becomes_alert_after_failed_backtest(self):
        appr = dict(self.ready_for_alert(passed=False), legal_ok=True)
        self.assertEqual(self.mode_for("live", appr, FakeLive), ("paper", ["backtest passed"]))


class TestBook(Base):
    def test_kill_switch(self):
        b = Book(self.cfg, FakeBD(self.cfg), {"cash": 0.0, "peak": 100000.0, "positions": {"AAA": {"qty": 1000, "px": 100.0, "d": "2026-12-01", "k": 0}},
                                              "last_close": {"AAA": 100.0}, "equity": 100000.0, "k": 5})
        _, _, ev = b.step("2026-12-10", {"AAA": pd.Series({"open": 75, "high": 76, "low": 74, "close": 75})}, {}, ["AAA"], self.st)
        self.assertTrue(b.halted)
        self.assertEqual(b.pending, [{"sym": "AAA", "side": "SELL", "why": "kill switch"}])
        self.assertTrue(any(e.startswith("KILL") for e in ev))

    def test_daily_loss_limit_blocks_buys(self):
        b = Book(self.cfg, FakeBD(self.cfg), {"cash": 0.0, "peak": 100000.0, "positions": {"AAA": {"qty": 1000, "px": 100.0, "d": "2026-12-01", "k": 0}},
                                              "last_close": {"AAA": 100.0}, "equity": 100000.0, "k": 5})
        _, _, ev = b.step("2026-12-10", {"AAA": pd.Series({"open": 94, "high": 95, "low": 93, "close": 93})}, {}, ["AAA"], self.st)
        self.assertFalse(b.halted)
        self.assertTrue(any("Daily loss limit" in e for e in ev))


class TestOrderRecord(DBBase):
    def test_duplicate_order_blocked(self):
        f = {"date": "2026-12-10", "symbol": "AAA", "side": "BUY", "qty": 1, "price": 10.0, "reason": "x"}
        self.assertTrue(self.rec.add_order("dse", "paper", f))
        self.assertFalse(self.rec.add_order("dse", "paper", f))


class TestDaily(DBBase):
    def test_daily_paper_run(self):
        self.cfg["mode"] = "paper"
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w") as f:
            json.dump([f"S{i:02d}" for i in range(30)], f)
        p = FakeBD(self.cfg)
        t1 = daily.run(self.cfg, {}, p, self.st, self.h, self.rec, today="2026-12-17")
        self.assertIn("mode PAPER", t1)
        self.assertIsNone(daily.run(self.cfg, {}, p, self.st, self.h, self.rec, today="2026-12-17"))
        t2 = daily.run(self.cfg, {}, p, self.st, self.h, self.rec, today="2026-12-18")
        self.assertIn("2026-12-18", t2)
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 2)

    def test_off_does_nothing(self):
        self.cfg["mode"] = "off"
        self.assertIsNone(daily.run(self.cfg, {}, FakeBD(self.cfg), self.st, self.h, self.rec, today="2026-12-17"))


class AlwaysBuy:
    """Test double: a buy signal on every share that is not held."""

    def signal(self, df, i, holding):
        return None if holding else ("BUY", "test signal")


class TestCapitalLimit(Base):
    FEE = 0.004

    def book(self, limit, held=None, pending=(), equity=100000.0, cash=100000.0):
        positions = {s: {"qty": q, "px": px, "d": "2026-12-01", "k": 0} for s, (q, px) in (held or {}).items()}
        state = {"cash": cash, "peak": equity, "equity": equity, "k": 5, "positions": positions,
                 "pending": [dict(o) for o in pending], "last_close": {s: p["px"] for s, p in positions.items()}}
        return Book(self.cfg, FakeBD(self.cfg), state, limit=limit)

    def step(self, book, prices, d="2026-12-10"):
        """prices: {symbol: close} or {symbol: (open, close)}."""
        rows = {s: (v if isinstance(v, tuple) else (v, v)) for s, v in prices.items()}
        frames = {s: pd.DataFrame({"open": [o], "high": [max(o, c) + 1], "low": [min(o, c) - 1], "close": [c]}, index=[d])
                  for s, (o, c) in rows.items()}
        return book.step(d, {s: f.loc[d] for s, f in frames.items()}, frames, list(rows), AlwaysBuy())

    def cost(self, qty, price):
        return qty * price * (1 + self.FEE)

    def buys(self, book):
        return [o for o in book.pending if o["side"] == "BUY"]

    def test_limit_far_below_start_cash(self):
        b = self.book(5000)
        prices = {f"S{i:02d}": 10.0 for i in range(12)}
        self.step(b, prices)
        self.assertEqual(len(self.buys(b)), 10)
        self.assertTrue(all(o["amount"] <= 500 + 1e-6 for o in self.buys(b)))
        fills, _, _ = self.step(b, prices, "2026-12-11")
        costs = [self.cost(f["qty"], f["price"]) for f in fills]
        self.assertEqual(len(costs), 10)
        self.assertLessEqual(max(costs), 500)
        self.assertLessEqual(sum(costs), 5000)

    def test_shares_held_leave_little_room(self):
        held = {"AAA": (1, 4800 / (1 + self.FEE))}
        b = self.book(5000, held=held)
        prices = {"AAA": held["AAA"][1], "BBB": 10.0}
        self.step(b, prices)
        self.assertAlmostEqual(self.buys(b)[0]["amount"], 200)
        fills, _, _ = self.step(b, prices, "2026-12-11")
        self.assertEqual(len(fills), 1)
        self.assertLessEqual(self.cost(fills[0]["qty"], fills[0]["price"]), 200)

    def test_share_dearer_than_one_order_is_low_balance(self):
        b = self.book(5000)
        self.step(b, {"AAA": 600.0})
        self.assertEqual(b.pending, [])
        self.assertEqual(b.positions, {})
        self.assertEqual(b.cash, 100000.0)
        self.assertEqual(len(b.low_balance), 1)
        low = b.low_balance[0]
        self.assertEqual((low["sym"], low["why"]), ("AAA", "test signal"))
        self.assertAlmostEqual(low["cost"], 602.4)
        self.assertAlmostEqual(low["available"], 500)
        self.assertNotIn("low_balance", b.state())

    def test_room_for_one_of_several_signals(self):
        held = {"AAA": (1, 4500 / (1 + self.FEE))}
        b = self.book(5000, held=held)
        self.step(b, {"AAA": held["AAA"][1], "BBB": 450.0, "CCC": 450.0, "DDD": 450.0})
        self.assertEqual([o["sym"] for o in self.buys(b)], ["BBB"])
        self.assertEqual([(x["sym"], x["available"]) for x in b.low_balance], [("CCC", 0), ("DDD", 0)])

    def test_waiting_buys_never_add_up_to_more_than_the_cash(self):
        # Little cash, but the book value is high because a cheap holding has risen.
        b = self.book(5000, held={"AAA": (1000, 1.0)}, cash=700.0)
        _, _, events = self.step(b, {"AAA": 99.3, "BBB": 10.0, "CCC": 10.0, "DDD": 10.0})
        self.assertFalse(any("Daily loss limit" in e for e in events))
        self.assertAlmostEqual(sum(o["amount"] for o in self.buys(b)), 700)

    def test_limit_lowered_below_holdings(self):
        b = self.book(3000, held={"AAA": (100, 80.0)})
        fills, _, _ = self.step(b, {"AAA": 80.0, "BBB": 10.0})
        self.assertEqual(fills, [])
        self.assertEqual(b.pending, [])
        self.assertEqual(b.positions["AAA"]["qty"], 100)
        self.assertEqual([(x["sym"], x["available"]) for x in b.low_balance], [("BBB", 0)])

    def test_daily_loss_limit_gives_no_low_balance(self):
        b = self.book(5000, held={"AAA": (1000, 100.0)}, cash=0.0)
        _, _, events = self.step(b, {"AAA": 93.0, "BBB": 10.0})
        self.assertTrue(any("Daily loss limit" in e for e in events))
        self.assertEqual((self.buys(b), b.low_balance), ([], []))

    def test_kill_switch_gives_no_low_balance(self):
        b = self.book(5000, held={"AAA": (1000, 100.0)}, cash=0.0)
        self.step(b, {"AAA": 75.0, "BBB": 10.0})
        self.assertTrue(b.halted)
        self.assertEqual((self.buys(b), b.low_balance), ([], []))

    def test_max_positions_gives_no_low_balance(self):
        self.cfg["max_positions"] = 1
        b = self.book(5000, held={"AAA": (1, 100.0)})
        self.step(b, {"AAA": 100.0, "BBB": 9000.0})
        self.assertEqual((self.buys(b), b.low_balance), ([], []))

    def test_sale_before_the_buy_does_not_enlarge_it(self):
        pending = [{"sym": "AAA", "side": "SELL", "why": "test"}, {"sym": "BBB", "side": "BUY", "why": "test", "amount": 200.0}]
        b = self.book(5000, held={"AAA": (48, 100.0)}, pending=pending)
        fills, _, _ = self.step(b, {"AAA": 100.0, "BBB": 10.0})
        self.assertEqual([f["side"] for f in fills], ["SELL", "BUY"])
        self.assertLessEqual(self.cost(fills[1]["qty"], fills[1]["price"]), 200)

    def test_price_jump_at_the_open_is_named(self):
        b = self.book(5000, pending=[{"sym": "AAA", "side": "BUY", "why": "test", "amount": 500.0}])
        fills, _, events = self.step(b, {"AAA": (600.0, 600.0)})
        self.assertEqual(fills, [])
        self.assertIn("Skipped BUY AAA: price jumped above the order amount", events)

    def test_lowered_limit_is_named(self):
        pending = [{"sym": "BBB", "side": "BUY", "why": "test", "amount": 500.0}]
        b = self.book(1000, held={"AAA": (9, 100.0)}, pending=pending)
        fills, _, events = self.step(b, {"AAA": 100.0, "BBB": 400.0})
        self.assertEqual(fills, [])
        self.assertIn("Skipped BUY BBB: capital limit was lowered", events)
        self.assertEqual(b.positions["AAA"]["qty"], 9)

    def test_lowered_limit_makes_the_buy_smaller(self):
        pending = [{"sym": "BBB", "side": "BUY", "why": "test", "amount": 500.0}]
        b = self.book(1000, held={"AAA": (8, 100.0)}, pending=pending)
        fills, _, _ = self.step(b, {"AAA": 100.0, "BBB": 10.0})
        self.assertLessEqual(self.cost(fills[0]["qty"], fills[0]["price"]), 1000 - self.cost(8, 100.0))


class TestCapitalLimitDaily(DBBase):
    def setUp(self):
        super().setUp()
        self.cfg["news_unchecked"] = "buy"  # these tests have no news check; without it no alert buy passes
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w") as f:
            json.dump([f"S{i:02d}" for i in range(30)], f)

    def run_day(self, mode, appr, day, rec=None):
        self.cfg["mode"] = mode
        return daily.run(self.cfg, appr, FakeBD(self.cfg), self.st, self.h, rec or self.rec, today=day)

    def ready(self, limit):
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", limit)
        return {"client_approved": True, "paper_days_required": 3}

    def test_alert_shows_the_amount(self):
        text = self.run_day("alert", self.ready(5000), "2026-12-18")
        self.assertIn("mode ALERT", text)
        self.assertIn("BUY S11 (up to BDT 500.00): 20-day average crossed above 50-day", text)
        self.assertEqual(self.rec.get_state("dse", "real")["pending"][0]["amount"], 500)

    def test_alert_shows_low_balance(self):
        text = self.run_day("alert", self.ready(100), "2026-12-18")
        self.assertIn("Suggested, low balance:", text)
        self.assertIn("  S11: 20-day average crossed above 50-day · one share BDT ", text)
        self.assertIn(", available BDT 10.00", text)
        self.assertEqual(self.rec.get_state("dse", "real")["pending"], [])

    def test_paper_ignores_the_capital_limit(self):
        other = testdb.fresh("tradebot_other")
        self.addCleanup(other.close)
        plain = self.run_day("paper", {}, "2026-12-18")
        other.set_capital_limit("dse", 100)
        limited = self.run_day("paper", {}, "2026-12-18", other)
        self.assertEqual(plain, limited)
        self.assertEqual(self.rec.get_state("dse"), other.get_state("dse"))
        self.assertNotIn("low balance", plain)
        self.assertNotIn("amount", self.rec.get_state("dse")["pending"][0])

    def test_backtest_result_is_unchanged(self):
        s = backtest.run(self.cfg, FakeBD(self.cfg), self.st, self.h, self.rec)
        out = os.path.join(self.tmp, "records", "dse")
        curve = pd.read_csv(os.path.join(out, "backtest_equity.csv"))
        self.assertEqual(len(pd.read_csv(os.path.join(out, "backtest_trades.csv"))), 131)
        self.assertAlmostEqual(float(curve["equity"].iloc[-1]), 97347.68458189923, places=4)
        self.assertIn("passed", s)


class Script:
    """Test double for the strategy: buys what is not held and sells what is held, when switched on."""

    name = "sma_20_50"

    def __init__(self):
        self.buy, self.sell = True, False

    def prepare(self, df):
        return df.copy()

    def signal(self, df, i, holding):
        if holding:
            return ("SELL", "test sell") if self.sell else None
        return ("BUY", "test buy") if self.buy else None


class TestSeparateBooks(DBBase):
    def setUp(self):
        super().setUp()
        self.cfg["news_unchecked"] = "buy"  # these tests have no news check; without it no alert buy passes
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w") as f:
            json.dump([f"S{i:02d}" for i in range(30)], f)
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.script = Script()

    def appr(self, limit=1000, **more):
        self.rec.set_capital_limit("dse", limit)
        return dict({"client_approved": True, "paper_days_required": 3, "legal_ok": True}, **more)

    def run_day(self, mode, day, appr=None, plugin=FakeLive):
        """Returns (report, everything printed)."""
        self.cfg["mode"] = mode
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            report = daily.run(self.cfg, appr or self.appr(), plugin(self.cfg), self.script, self.h, self.rec, today=day)
        return report, out.getvalue()

    def real(self):
        return self.rec.get_state("dse", "real")

    def buy_in_alert(self):
        """Two orders of half the limit each, filled the next day."""
        self.cfg["slot"] = 0.5
        self.run_day("alert", "2026-12-14")
        self.script.buy = False  # no further signals, so exactly these two are held
        with testdb.connect(testdb.as_user("tradebot_server")) as server:  # the client reports both as bought
            server.execute("UPDATE tradebot.signals SET state = 'filled', filled_qty = suggested_qty, "
                           "filled_price = last_close WHERE state = 'waiting' AND NOT low_balance")
        self.run_day("alert", "2026-12-15")
        self.script.buy = True
        held = self.real()["positions"]
        self.assertEqual(len(held), 2)
        return held

    def put_real(self, positions):
        self.rec.put_state("dse", {"cash": 100.0, "funded": 1000.0, "positions": positions}, "real")

    HELD = {"S11": {"qty": 6, "px": 80.0, "d": "2026-12-01", "k": 0}, "S16": {"qty": 3, "px": 30.0, "d": "2026-12-01", "k": 0}}

    def assert_warning(self, printed):
        self.assertIn("NO sell signal", printed)
        self.assertIn("  S11: 6", printed)
        self.assertIn("  S16: 3", printed)

    def test_paper_holdings_never_appear_in_the_real_book(self):
        self.run_day("paper", "2026-12-14")
        self.run_day("paper", "2026-12-15")
        paper = self.rec.get_state("dse")
        self.assertTrue(paper["positions"])
        report, _ = self.run_day("alert", "2026-12-16", self.appr(5000))
        self.assertIn("Open positions:\n  none", report)
        self.assertEqual((self.real()["positions"], self.real()["cash"], self.real()["funded"]), ({}, 5000, 5000))
        self.assertEqual(self.rec.get_state("dse"), paper)

    def test_funded_goes_up_once_and_never_down(self):
        self.script.buy = False
        for day, limit, total in [("2026-12-14", 5000, 5000), ("2026-12-15", 3000, 5000),
                                  ("2026-12-16", 5000, 5000), ("2026-12-17", 8000, 8000)]:
            report, _ = self.run_day("alert", day, self.appr(limit))
            s = self.real()
            self.assertEqual((s["funded"], s["cash"], s["peak"], s["equity"]), (total,) * 4, day)
            self.assertIn("change +0.00%", report)

    def test_alert_shares_stay_in_live(self):
        held = self.buy_in_alert()
        report, printed = self.run_day("live", "2026-12-16")
        self.assertIn("mode LIVE", report)
        self.assertEqual(self.real()["positions"], held)
        # They count against the limit: new buys fit in what is left of it, far less than a full order of 500.
        left = 1000 - sum(p["qty"] * p["px"] for p in held.values()) * 1.004
        offered = sum(o["amount"] for o in self.real()["pending"] if o["side"] == "BUY")
        self.assertLess(left, 100)
        self.assertLessEqual(offered, left + 1e-6)
        self.assertIn("Suggested, low balance:", report)
        self.assertNotIn("NO sell signal", printed)
        self.script.buy, self.script.sell = False, True
        self.run_day("live", "2026-12-17")
        sells = {o["sym"] for o in self.real()["pending"] if o["side"] == "SELL"}
        self.assertLessEqual(set(held), sells)

    def test_live_falling_back_to_alert_keeps_the_shares(self):
        held = self.buy_in_alert()
        self.script.buy = False
        report, printed = self.run_day("live", "2026-12-16", self.appr(legal_ok=False))
        self.assertIn("mode ALERT", report)
        self.assertEqual(self.real()["positions"], held)
        self.assertNotIn("NO sell signal", printed)

    def test_warning_after_a_refused_check(self):
        self.put_real(self.HELD)
        report, printed = self.run_day("alert", "2026-12-16", self.appr(client_approved=False))
        self.assertIn("mode PAPER", report)
        self.assert_warning(printed)

    def test_warning_in_paper_also_when_the_day_was_already_processed(self):
        self.put_real(self.HELD)
        self.assert_warning(self.run_day("paper", "2026-12-16")[1])
        report, printed = self.run_day("paper", "2026-12-16")
        self.assertIsNone(report)
        self.assert_warning(printed)

    def test_off_prints_the_warning_and_does_nothing_else(self):
        self.put_real(self.HELD)
        before = self.real()
        report, printed = self.run_day("off", "2026-12-16")
        self.assertIsNone(report)
        self.assert_warning(printed)
        self.assertNotIn("Daily report", printed)
        self.assertEqual(self.real(), before)
        self.assertIsNone(self.rec.get_state("dse"))
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 3)

    def test_no_warning_when_the_real_book_is_empty(self):
        for empty in (False, True):
            if empty:
                self.put_real({})
            for mode, day in [("off", "2026-12-14"), ("paper", "2026-12-15")]:
                self.assertNotIn("NO sell signal", self.run_day(mode, day)[1])

    def test_alert_run_adds_no_paper_day(self):
        report, _ = self.run_day("alert", "2026-12-16")
        self.assertIn("mode ALERT", report)
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 3)
        self.run_day("paper", "2026-12-16")
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 4)

    def test_order_recorded_once_across_alert_and_live(self):
        f = {"date": "2026-12-10", "symbol": "AAA", "side": "BUY", "qty": 1, "price": 10.0, "reason": "x"}
        self.assertTrue(self.rec.add_order("dse", "paper", f))
        self.assertTrue(self.rec.add_order("dse", "alert", f))
        self.assertFalse(self.rec.add_order("dse", "live", f))
        self.assertEqual(sorted(o[5] for o in self.rec.orders("dse")), ["alert", "paper"])


class TrimmedBD(FakeLive):
    """Like the real sources: returns nothing before the requested start."""

    def load_history(self, start, end, symbols=None, use_cache=True):
        return {s: df[df["date"] >= start].reset_index(drop=True) for s, df in super().load_history(start, end, symbols).items()}


class HoleBD(FakeLive):
    """On the dates in `holes` only five shares have data, so the data check fails."""

    holes = ()

    def load_history(self, start, end, symbols=None, use_cache=True):
        data = super().load_history(start, end, symbols)
        keep = set(sorted(data)[:5])
        return {s: df if s in keep else df[~df["date"].isin(self.holes)].reset_index(drop=True) for s, df in data.items()}


class CrashBD(FakeLive):
    """All prices halve from 2026-12-15. Shares in `locked_first` are locked at the lower limit that day."""

    locked_first = ()

    def load_history(self, start, end, symbols=None, use_cache=True):
        data = super().load_history(start, end, symbols)
        for s, df in data.items():
            after = df["date"] >= "2026-12-15"
            for c in ["open", "high", "low", "close"]:
                df.loc[after, c] *= 0.5
                # no random locked days in the tested week
                df.loc[(df["date"] >= "2026-12-14") & (c == "high"), c] *= 1.001
            if s in self.locked_first:
                day = df["date"] == "2026-12-15"
                for c in ["open", "high", "low"]:
                    df.loc[day, c] = df.loc[day, "close"]
        return data


class DatedScript(Script):
    """Sells a held share on the dates given for it; buys on the dates in `buys`."""

    def __init__(self, sells=None, buys=()):
        self.sells, self.buys = sells or {}, buys

    def signal(self, df, i, holding):
        d, sym = df.index[i], df["sym"].iloc[i]
        if holding:
            return ("SELL", "test sell") if d in self.sells.get(sym, ()) else None
        return ("BUY", "test buy") if (sym, d) in self.buys else None

    def prepare(self, df):
        return df.assign(sym=df.attrs["sym"])


class TaggedBD(FakeLive):
    def load_history(self, start, end, symbols=None, use_cache=True):
        data = super().load_history(start, end, symbols)
        for s, df in data.items():
            df.attrs["sym"] = s
        return data


class TestMissedDays(DBBase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w") as f:
            json.dump([f"S{i:02d}" for i in range(30)], f)
        self.rec.save_report("dse", "sma_20_50", self.h, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", "oldhash", d, 100000)
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 1000)

    def run_day(self, day, mode="paper", plugin=FakeLive, script=None, rec=None):
        """Returns (report, everything printed)."""
        self.cfg["mode"] = mode
        appr = {"client_approved": True, "paper_days_required": 3, "legal_ok": True}
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            report = daily.run(self.cfg, appr, plugin(self.cfg), script or self.st, self.h, rec or self.rec, today=day)
        return report, out.getvalue()

    def orders(self, rec=None):
        return [o[:4] for o in (rec or self.rec).orders("dse")]

    def close_on(self, sym, day="2026-12-14", plugin=FakeLive):
        df = plugin(self.cfg).load_history("2024-01-01", day, symbols=[sym])[sym]
        return float(df["close"].iloc[-1])

    def seed(self, book, held, pending=(), last="2026-12-14", halted=False, cash=0.0):
        """A saved book holding `held` shares, each worth about 500 at the last close."""
        positions, last_close = {}, {}
        for s in held:
            last_close[s] = self.close_on(s)
            positions[s] = {"qty": max(1, int(500 / last_close[s])), "px": last_close[s], "d": "2026-12-01", "k": 0}
        value = cash + sum(p["qty"] * last_close[s] for s, p in positions.items())
        state = {"cash": cash, "peak": value, "equity": value, "halted": halted, "positions": positions,
                 "pending": list(pending), "last_close": last_close, "k": 5, "last_date": last}
        if book == "real":
            state["funded"] = 1000.0
        self.rec.put_state("dse", state, book)
        return state

    def sell(self, sym, why="test sell"):
        return {"sym": sym, "side": "SELL", "why": why}

    def test_catch_up_equals_daily_runs(self):
        other = testdb.fresh("tradebot_other")
        with contextlib.closing(other):
            other.save_report("dse", "sma_20_50", self.h, True, {})
            for first, last in [("2026-09-01", "2026-12-18"), ]:
                for d in pd.bdate_range(first, last).strftime("%Y-%m-%d"):
                    self.run_day(d)
                self.run_day(first, rec=other)
                self.run_day(last, rec=other)
            self.assertGreater(len(self.orders()), 10)
            self.assertEqual(other.get_state("dse"), self.rec.get_state("dse"))
            self.assertEqual(self.orders(other), self.orders())

    def test_three_missed_days_are_named_in_one_report(self):
        self.run_day("2026-12-14")
        report, _ = self.run_day("2026-12-18")
        self.assertEqual(report.count("Daily report"), 1)
        self.assertIn("Caught up 4 dates: 2026-12-15, 2026-12-16, 2026-12-17, 2026-12-18", report)

    def test_new_book_takes_the_newest_date_only(self):
        report, _ = self.run_day("2026-12-18")
        self.assertEqual(self.rec.get_state("dse")["k"], 0)
        self.assertNotIn("Caught up", report)

    def test_failed_middle_date_is_reported_and_skipped(self):
        self.run_day("2026-12-14", plugin=HoleBD)
        HoleBD.holes = ("2026-12-16",)
        self.addCleanup(setattr, HoleBD, "holes", ())
        report, _ = self.run_day("2026-12-18", plugin=HoleBD)
        self.assertIn("Data check FAILED for 2026-12-16: only 5/30 shares have data. Date skipped.", report)
        self.assertIn("Caught up 3 dates: 2026-12-15, 2026-12-17, 2026-12-18", report)
        self.assertEqual(self.rec.get_state("dse")["k"], 3)

    def test_failed_newest_date_is_tried_again(self):
        self.run_day("2026-12-14", plugin=HoleBD)
        HoleBD.holes = ("2026-12-18",)
        self.addCleanup(setattr, HoleBD, "holes", ())
        report, _ = self.run_day("2026-12-18", plugin=HoleBD)
        self.assertIn("Data check FAILED for 2026-12-18", report)
        self.assertEqual(self.rec.get_state("dse")["last_date"], "2026-12-17")
        HoleBD.holes = ()
        self.run_day("2026-12-18", plugin=HoleBD)
        self.assertEqual(self.rec.get_state("dse")["last_date"], "2026-12-18")

    def test_paper_day_line(self):
        report, _ = self.run_day("2026-12-17")
        self.assertIn("\nPaper day 4 of 3\n", report)
        report, _ = self.run_day("2026-12-19")  # Saturday: the newest prices are of Friday
        self.assertIn("\nNot counted as a paper day: prices are of 2026-12-18\n", report)
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 4)

    def test_caught_up_dates_are_not_paper_days(self):
        self.run_day("2026-12-14")
        self.run_day("2026-12-18")
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 5)

    def test_real_book_does_not_fill_an_order_never_received(self):
        self.seed("real", [], cash=1000.0)
        script = DatedScript(buys={("S00", "2026-12-15")})
        report, _ = self.run_day("2026-12-18", "alert", TaggedBD, script)
        self.assertEqual(self.rec.get_state("dse", "real")["positions"], {})
        self.assertEqual(self.orders(), [])
        self.assertIn("Not sent to you", report)
        self.assertIn("  2026-12-15 BUY S00: test buy", report)

    def test_missed_sells_say_whether_they_still_hold(self):
        self.seed("real", ["S00", "S01"])
        script = DatedScript(sells={"S00": ("2026-12-15", "2026-12-18"), "S01": ("2026-12-15",)})
        report, _ = self.run_day("2026-12-18", "alert", TaggedBD, script)
        self.assertIn("  2026-12-15 SELL S00: test sell · signalled again below", report)
        self.assertIn("  2026-12-15 SELL S01: test sell · its rule no longer holds", report)
        self.assertEqual(set(self.rec.get_state("dse", "real")["positions"]), {"S00", "S01"})
        self.assertEqual([o["sym"] for o in self.rec.get_state("dse", "real")["pending"]], ["S00"])

    def test_sell_received_before_the_pause_still_fills(self):
        self.seed("real", ["S00"], [self.sell("S00")])
        self.run_day("2026-12-17", "live", script=DatedScript(), plugin=TaggedBD)
        self.assertEqual(self.rec.get_state("dse", "real")["positions"], {})
        self.assertEqual([o[:3] for o in self.orders()], [("2026-12-15", "S00", "SELL")])

    def test_kill_switch_on_a_missed_day_waits_until_the_client_has_seen_it(self):
        before = self.seed("real", ["S00", "S01"])
        report, _ = self.run_day("2026-12-17", "live", CrashBD)
        s = self.rec.get_state("dse", "real")
        self.assertTrue(s["halted"])
        self.assertEqual(s["positions"], before["positions"])
        self.assertEqual(self.orders(), [])
        self.assertEqual(sorted(o["sym"] for o in s["pending"]), ["S00", "S01"])
        self.assertIn("  SELL S00: kill switch", report)
        self.assertIn("  SELL S01: kill switch", report)
        self.run_day("2026-12-18", "live", CrashBD)
        self.assertEqual(self.rec.get_state("dse", "real")["positions"], {})
        self.assertEqual([o[:2] for o in self.orders()], [("2026-12-18", "S00"), ("2026-12-18", "S01")])

    def test_received_sell_survives_a_kill_switch_on_a_missed_day(self):
        self.seed("real", ["S00", "S01"], [self.sell("S00")])
        CrashBD.locked_first = ("S00",)
        self.addCleanup(setattr, CrashBD, "locked_first", ())
        self.run_day("2026-12-17", "live", CrashBD)
        s = self.rec.get_state("dse", "real")
        self.assertEqual(set(s["positions"]), {"S01"})
        self.assertEqual([o[:3] for o in self.orders()], [("2026-12-16", "S00", "SELL")])
        self.assertEqual(s["pending"], [{"sym": "S01", "side": "SELL", "why": "kill switch"}])

    def test_long_gap_stops_the_real_book_and_names_its_shares(self):
        before = self.seed("real", ["S00"], last="2026-07-15")
        report, printed = self.run_day("2026-12-18", "alert", TrimmedBD)
        self.assertIsNone(report)
        self.assertIn("gap is too long", printed)
        self.assertIn(f"  S00: {before['positions']['S00']['qty']}", printed)
        self.assertIn("NO sell signal", printed)
        self.assertEqual(self.rec.get_state("dse", "real"), before)

    def quiet(self):
        """A strategy that gives no signals."""
        script = Script()
        script.buy = False
        return script

    def test_long_gap_with_an_empty_real_book_continues(self):
        self.seed("real", [], last="2026-07-15", cash=1000.0)
        report, _ = self.run_day("2026-12-18", "alert", TrimmedBD, self.quiet())
        self.assertIn("gap is too long", report)
        s = self.rec.get_state("dse", "real")
        self.assertEqual((s["last_date"], s["cash"], s["funded"], s["positions"]), ("2026-12-18", 1000.0, 1000.0, {}))

    def test_long_gap_names_each_buy_it_drops_from_the_real_book(self):
        buys = [{"sym": s, "side": "BUY", "why": "test buy", "amount": 100.0} for s in ("S00", "S01")]
        self.seed("real", [], buys, last="2026-07-15", cash=1000.0)
        report, _ = self.run_day("2026-12-18", "alert", TrimmedBD, self.quiet())
        for s in ("S00", "S01"):
            self.assertIn(f"  BUY {s}: sent before the pause. The bot does not count it as bought. "
                          "If you did buy it, tell the lead.", report)
        state = self.rec.get_state("dse", "real")
        self.assertEqual((state["pending"], state["positions"]), ([], {}))
        self.assertEqual(self.orders(), [])

    def test_long_gap_in_paper_keeps_sells_drops_buys_and_continues(self):
        buy = {"sym": "S01", "side": "BUY", "why": "test buy"}
        self.seed("paper", ["S00"], [self.sell("S00", "kill switch"), buy], last="2026-07-15", halted=True)
        state = self.rec.get_state("dse")
        state["positions"]["S00"]["k"] = state["k"]  # bought on the last processed date
        self.rec.put_state("dse", state)
        report, _ = self.run_day("2026-12-18", plugin=TrimmedBD)
        s = self.rec.get_state("dse")
        self.assertIn("gap is too long", report)
        self.assertEqual((s["positions"], s["pending"], s["last_date"]), ({}, [], "2026-12-18"))
        self.assertEqual([o[:3] for o in self.orders()], [("2026-12-18", "S00", "SELL")])
        self.assertGreater(s["cash"], 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
