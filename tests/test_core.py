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
from core import backtest, config, daily, gate, strategy as strat  # noqa: E402
from core.book import Book  # noqa: E402
from core.records import Records  # noqa: E402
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
        self.rec = Records(os.path.join(self.tmp, "records", "t.db"))
        self.st = strat.load("sma_20_50")
        self.h = strat.code_hash("sma_20_50")

    def tearDown(self):
        self.rec.close()
        config.ROOT = REAL_ROOT
        shutil.rmtree(self.tmp)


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


class TestGate(Base):
    def test_live_refused_for_local_without_api(self):
        self.cfg["mode"] = "live"
        mode, fails = gate.resolve_mode(self.cfg, config.approvals("dse"), self.rec, "sma_20_50", self.h, FakeBD(self.cfg))
        self.assertEqual(mode, "paper")
        names = {f[0] for f in fails}
        self.assertTrue({"backtest passed", "paper run", "client approval", "legal opinion", "order route and keys"} <= names)

    def test_live_allowed_only_when_everything_passes(self):
        self.cfg["mode"] = "live"
        appr = {"client_approved": True, "max_capital": 5000, "paper_days_required": 3, "legal_ok": True}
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
        return {"client_approved": True, "max_capital": 5000, "paper_days_required": 3}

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

    def test_duplicate_order_blocked(self):
        f = {"date": "2026-12-10", "symbol": "AAA", "side": "BUY", "qty": 1, "price": 10.0, "reason": "x"}
        self.assertTrue(self.rec.add_order("dse", "paper", f))
        self.assertFalse(self.rec.add_order("dse", "paper", f))


class TestDaily(Base):
    def test_daily_paper_run(self):
        self.cfg["mode"] = "paper"
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w") as f:
            json.dump([f"S{i:02d}" for i in range(30)], f)
        p = FakeBD(self.cfg)
        os.environ.pop("TG_TOKEN", None)
        t1 = daily.run(self.cfg, {}, p, self.st, self.h, self.rec, today="2026-12-17")
        self.assertIn("mode PAPER", t1)
        self.assertIsNone(daily.run(self.cfg, {}, p, self.st, self.h, self.rec, today="2026-12-17"))
        t2 = daily.run(self.cfg, {}, p, self.st, self.h, self.rec, today="2026-12-18")
        self.assertIn("2026-12-18", t2)
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 2)

    def test_off_does_nothing(self):
        self.cfg["mode"] = "off"
        self.assertIsNone(daily.run(self.cfg, {}, FakeBD(self.cfg), self.st, self.h, self.rec, today="2026-12-17"))


if __name__ == "__main__":
    unittest.main(verbosity=2)
