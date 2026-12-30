"""The practice strategy of the rehearsal (task J1): when it runs, and that it never helps to reach alert or live."""
import contextlib
import io
import json
import os
import unittest
from unittest import mock

import pandas as pd

import test_core as tc
import test_signals as ts
import testdb
from core import backtest, config, daily, gate, strategy as strat
import run

PRACTICE = "PRACTICE STRATEGY"


def frame(*closes):
    return pd.DataFrame({"date": [f"2026-12-{n:02d}" for n in range(1, len(closes) + 1)], "close": list(closes)})


class TestTheRule(unittest.TestCase):
    def signal(self, closes, holding):
        s = strat.load("rehearsal")
        df = s.prepare(frame(*closes))
        got = s.signal(df, len(df) - 1, holding)
        return got and got[0]

    def test_buys_a_rise_of_more_than_one_percent_after_a_fall(self):
        self.assertEqual(self.signal([100, 99, 100.5], False), "BUY")

    def test_no_buy_without_the_fall_or_with_a_small_rise(self):
        self.assertIsNone(self.signal([100, 101, 103], False))
        self.assertIsNone(self.signal([100, 99, 99.9], False))  # up 0.9%
        self.assertIsNone(self.signal([100, 98], False))
        self.assertIsNone(self.signal([100], False))

    def test_sells_three_trading_days_after_the_last_buy_signal(self):
        closes = [100, 99, 101, 101, 101]  # the buy signal is the third day
        self.assertIsNone(self.signal(closes[:3], True))
        self.assertIsNone(self.signal(closes[:4], True))
        self.assertIsNone(self.signal(closes, True))
        self.assertEqual(self.signal(closes + [101], True), "SELL")
        self.assertEqual(self.signal(closes + [101, 101], True), "SELL")  # also after a missed day

    def test_a_new_buy_signal_keeps_the_share(self):
        self.assertIsNone(self.signal([100, 99, 101, 101, 100, 102, 102], True))

    def test_the_file_says_what_it_is_for(self):
        path = os.path.join(tc.REAL_ROOT, "strategies", "rehearsal.py")
        with open(path, encoding="utf-8") as f:
            text = f.read().lower()
        self.assertIn("practice", text)
        self.assertIn("not meant to earn money", text)
        self.assertTrue(strat.load("rehearsal").practice)
        self.assertFalse(strat.load("sma_20_50").practice)


class TestWhichStrategy(tc.Base):
    def name(self, **change):
        return strat.name_for(dict(self.cfg, **change))

    def test_only_paper_with_paper_confirm_uses_it(self):
        self.assertEqual(self.name(mode="paper", paper_confirm=True), "rehearsal")
        for mode, confirm in [("paper", False), ("off", True), ("alert", True), ("live", True), ("off", False),
                              ("alert", False), ("live", False)]:
            self.assertEqual(self.name(mode=mode, paper_confirm=confirm), "sma_20_50", (mode, confirm))

    def test_a_market_that_names_none_keeps_its_strategy(self):
        cfg = dict(self.cfg, mode="paper", paper_confirm=True)
        del cfg["rehearsal_strategy"]
        self.assertEqual(strat.name_for(cfg), "sma_20_50")

    def test_dse_and_cse_name_it_and_nothing_is_switched_on(self):
        for market in config.markets():
            cfg = config.market(market)
            self.assertEqual(cfg.get("rehearsal_strategy"), "rehearsal" if market in ("dse", "cse") else None, market)
            self.assertEqual((cfg["mode"], cfg["paper_confirm"], cfg["strategy"]), ("off", False, "sma_20_50"), market)

    def test_the_commands_load_it(self):
        file = os.path.join(self.tmp, "config", "markets.json")
        with open(file, encoding="utf-8") as f:
            markets = json.load(f)
        for confirm, name in [(True, "rehearsal"), (False, "sma_20_50")]:
            markets["dse"].update(mode="paper", paper_confirm=confirm, cache_dir="data/cache")
            with open(file, "w", encoding="utf-8") as f:
                json.dump(markets, f)
            _, _, loaded, h = run.setup("dse")
            self.assertEqual((loaded.name, h), (name, strat.code_hash(name)))


class Base(ts.SignalsBase):
    def setUp(self):
        super().setUp()
        self.practice = strat.load("rehearsal")
        self.practice_hash = strat.code_hash("rehearsal")

    def run_with(self, day, strategy, h, confirm, mode="paper"):
        self.cfg.update(mode=mode, paper_confirm=confirm)
        with contextlib.redirect_stdout(io.StringIO()):
            return daily.run(self.cfg, self.appr, tc.FakeLive(self.cfg), strategy, h, self.rec, today=day, now=ts.at(day))


class TestDailyRun(Base):
    def test_the_report_says_practice_at_the_top_and_no_day_counts(self):
        report = self.run_with("2026-12-14", self.practice, self.practice_hash, True)
        self.assertTrue(report.startswith(PRACTICE), report)
        self.assertIn("Not counted as a paper day", report)
        self.assertEqual(self.rec.paper_day_count("dse", self.practice_hash), 0)
        saved = [m["body"] for m in self.rec.messages("dse") if m["kind"] == "report"]
        self.assertTrue(saved[-1].startswith(PRACTICE))

    def test_also_a_run_with_no_data_says_practice(self):
        self.cfg.update(mode="paper", paper_confirm=True)
        plugin = tc.FakeLive(self.cfg)
        plugin.load_history = lambda *a, **kw: {}
        with contextlib.redirect_stdout(io.StringIO()):
            daily.run(self.cfg, self.appr, plugin, self.practice, self.practice_hash, self.rec, today="2026-12-14")
        saved = [m["body"] for m in self.rec.messages("dse") if m["kind"] == "report"]
        self.assertTrue(saved[-1].startswith(PRACTICE))

    def test_named_as_the_strategy_its_days_still_do_not_count(self):
        report = self.run_with("2026-12-14", self.practice, self.practice_hash, False)
        self.assertTrue(report.startswith(PRACTICE))
        self.assertIn("Not counted as a paper day: practice strategy", report)
        self.assertEqual(self.rec.paper_day_count("dse", self.practice_hash), 0)

    def test_the_normal_strategy_says_nothing_about_practice(self):
        report = self.run_with("2026-12-14", self.st, self.h, False)
        self.assertNotIn(PRACTICE, report)
        self.assertIn("Paper day", report)

    def test_switching_paper_confirm_off_starts_a_new_book_with_the_normal_strategy(self):
        self.run_with("2026-12-14", self.practice, self.practice_hash, True)
        report = self.run_with("2026-12-15", self.st, self.h, False)
        self.assertIn("A new paper book was started", report)
        self.assertNotIn(PRACTICE, report)
        self.assertEqual(self.rec.get_state("dse")["since"], "2026-12-15")


class TestNeverAlertOrLive(Base):
    def test_a_backtest_of_it_never_passes(self):
        self.cfg["history_start"] = "2024-12-22"
        good = {"trades": 100, "win%": 90.0, "pf": 9.0, "profit%": 1000.0, "maxdd%": -1.0}
        with mock.patch.object(backtest, "seg_stats", return_value=good), contextlib.redirect_stdout(io.StringIO()) as out:
            s = backtest.run(self.cfg, tc.FakeBD(self.cfg), self.practice, self.practice_hash, self.rec)
            backtest.print_report(s)
        self.assertFalse(s["passed"])
        self.assertIn("Practice strategy", s["note"])
        self.assertIn("RESULT: FAIL", out.getvalue())
        self.assertFalse(self.rec.latest_report("dse", "rehearsal")["passed"])

    def test_the_gate_refuses_even_a_saved_pass_and_saved_days(self):
        self.rec.save_report("dse", "rehearsal", self.practice_hash, True, {})
        for d in ["2026-12-01", "2026-12-02", "2026-12-03"]:
            self.rec.add_paper_day("dse", self.practice_hash, d, 100000)
        for mode in ("alert", "live"):
            self.cfg["mode"] = mode
            got, fails = gate.resolve_mode(self.cfg, self.appr, self.rec, "rehearsal", self.practice_hash,
                                           tc.FakeLive(self.cfg))
            self.assertEqual(got, "paper", mode)
            self.assertLessEqual({"backtest passed", "paper run"}, {f[0] for f in fails})

    def test_a_strategy_that_is_not_practice_is_checked_as_before(self):
        self.assertFalse(strat.is_practice("sma_20_50"))
        self.assertTrue(strat.is_practice("rehearsal"))
        self.assertFalse(strat.is_practice("no_such_strategy"))


if __name__ == "__main__":
    unittest.main()
