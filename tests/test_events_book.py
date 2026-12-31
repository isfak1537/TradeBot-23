"""Bonus shares in the books, the daily run and the backtest (task L11)."""
import contextlib
import copy
import io
import json
import os
import random
import sys
import unittest

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdb  # noqa: E402
import test_core as tc  # noqa: E402
from core import backtest, config, daily, events, holdings, restart, strategy as strat  # noqa: E402
from core.book import Book, owned  # noqa: E402

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "dse_bonus_may_2025.csv")


def bonus(eid=1, ratio=0.125, first_day="2026-01-05", credit=None, sym="AAA", market="dse"):
    return {"id": eid, "market": market, "symbol": sym, "kind": "bonus", "ratio": ratio, "first_day": first_day,
            "credit_date": credit}


class Script:
    """A strategy that gives the signals written down for it: {(date, symbol index): "BUY" or "SELL"}."""
    name, practice = "script", False

    def __init__(self, signals=None):
        self.signals = signals or {}

    def signal(self, df, i, holding):
        side = self.signals.get(df.index[i])
        return (side, "test signal") if side else None


class TestExact(unittest.TestCase):
    def test_shares_are_worked_out_with_exact_decimals(self):
        self.assertEqual(events.shares(100, 0.29), 29)
        self.assertEqual(events.shares(1000, 0.125), 125)
        self.assertEqual(events.shares(1125, 0.15), 168)
        self.assertEqual(events.shares(7, 0.125), 0)

    def test_the_stored_ratio_is_the_exact_percent(self):
        for percent in (29, 7, 3.3, 12.5, 0.07, 57):
            ratio = events.check({"market": "dse", "symbol": "AAA", "kind": "bonus", "percent": percent,
                                  "first_day": "2026-01-05", "link": "https://example.com"})["ratio"]
            self.assertEqual(events.shares(10000, ratio), round(percent * 100), percent)

    def test_the_highest_arrival_counts(self):
        rows = [{"event_id": 1, "book": "real", "qty": 100}, {"event_id": 1, "book": "real", "qty": 100},
                {"event_id": 1, "book": "paper", "qty": 5}, {"event_id": 2, "book": "real", "qty": 7}]
        self.assertEqual(events.totals(rows, "real"), {1: 100, 2: 7})
        self.assertEqual(events.totals(rows, "paper"), {1: 5})

    def test_an_event_ahead_of_time_adjusts_nothing(self):
        df = pd.DataFrame({"date": ["2026-01-01", "2026-01-04"], "open": [225.0] * 2, "high": [225.0] * 2,
                           "low": [225.0] * 2, "close": [225.0] * 2, "volume": [100, 100]})
        self.assertIs(events.adjust(df, [bonus()], "AAA"), df)


class Case(tc.Base):
    def setUp(self):
        super().setUp()
        self.plugin = tc.FakeBD(self.cfg)

    def held(self, qty=1000, px=225.0, cash=10000.0, pending=()):
        value = cash + qty * px
        return {"cash": cash, "peak": value, "equity": value, "k": 5, "last_date": "2026-01-01",
                "positions": {"AAA": {"qty": qty, "px": px, "d": "2026-01-01", "k": 0}},
                "pending": [dict(o) for o in pending], "last_close": {"AAA": px}}

    def book(self, state, found=(), limit=None, confirm=False, arrivals=None, history=None):
        return Book(self.cfg, self.plugin, copy.deepcopy(state), limit=limit, confirm=confirm, events=list(found),
                    arrivals=arrivals, history=history)

    def step(self, book, d, close=200.0, signals=None, syms=("AAA",), quiet=False):
        frames = {s: pd.DataFrame({"open": [close], "high": [close], "low": [close], "close": [close]}, index=[d])
                  for s in syms}
        out = book.step(d, {s: f.loc[d] for s, f in frames.items()}, frames, list(syms), Script(signals), quiet=quiet)
        self.together(book)
        return out

    def together(self, book):
        """For each share, the shares on the way of its events are the shares on the way of its position."""
        for sym in set(book.positions) | {r["sym"] for r in book.bonus.values()}:
            records = [r for r in book.bonus.values() if r["sym"] == sym]
            self.assertTrue(all(0 <= r["in"] <= r["n"] for r in records), records)
            p = book.positions.get(sym, {})
            self.assertEqual(sum(r["n"] - r["in"] for r in records), p.get("coming", 0), (sym, records, p))
            self.assertGreaterEqual(p.get("qty", 0), 0, (sym, p))

    def shares_of(self, book, sym="AAA"):
        p = book.positions[sym]
        return p["qty"], p.get("coming", 0)


class TestBook(Case):
    def test_before_the_first_day_nothing_changes(self):
        for confirm in (False, True):
            plain, with_event = self.book(self.held(), confirm=confirm), self.book(self.held(), [bonus()], confirm=confirm)
            for b in (plain, with_event):
                self.step(b, "2026-01-04", close=225.0)
            self.assertEqual(with_event.state(), plain.state())

    def test_applied_once_on_the_first_day(self):
        b = self.book(self.held(), [bonus()], limit=300000.0)
        money_in, value = b.money_in(), b.equity()
        _, _, lines = self.step(b, "2026-01-05")
        self.assertEqual(self.shares_of(b), (1000, 125))
        self.assertAlmostEqual(b.positions["AAA"]["px"], 200.0)
        self.assertAlmostEqual(b.money_in(), money_in)
        self.assertAlmostEqual(b.equity(), value)
        self.assertFalse(b.halted)
        self.assertTrue(any("125" in x and "AAA" in x for x in lines), lines)
        again = self.book(b.state(), [bonus()], limit=300000.0)
        self.step(again, "2026-01-06")
        self.assertEqual(self.shares_of(again), (1000, 125))
        self.assertAlmostEqual(again.money_in(), money_in)

    def test_the_price_limit_is_measured_from_the_new_price(self):
        sell = {"sym": "AAA", "side": "SELL", "why": "test"}
        b = self.book(self.held(pending=[sell]), [bonus()])
        fills, _, lines = self.step(b, "2026-01-05")  # one price all day, 11% under 225: not a locked price
        self.assertEqual([(f["qty"], f["price"]) for f in fills], [(1000, 200.0)], lines)
        self.assertEqual(self.shares_of(b), (0, 125))
        self.assertEqual(b.last_close["AAA"], 200.0)

    def test_a_day_without_a_price_changes_nothing(self):
        b = self.book(self.held(), [bonus()])
        value = b.equity()
        self.step(b, "2026-01-05", syms=())
        self.assertEqual(self.shares_of(b), (1000, 0))
        self.assertEqual((b.equity(), b.last_close["AAA"]), (value, 225.0))
        self.step(b, "2026-01-06")
        self.assertEqual(self.shares_of(b), (1000, 125))

    def test_shares_bought_on_the_first_day_get_nothing(self):
        state = self.held(cash=100000.0, pending=[{"sym": "BBB", "side": "BUY", "why": "test"}])
        b = self.book(state, [bonus(sym="BBB")])
        self.step(b, "2026-01-05", syms=("AAA", "BBB"))
        self.assertEqual(b.positions["BBB"].get("coming", 0), 0)

    def test_they_arrive_on_the_credit_date(self):
        b = self.book(self.held(), [bonus(credit="2026-01-07")])
        self.step(b, "2026-01-05")
        self.step(b, "2026-01-06")
        self.assertEqual(self.shares_of(b), (1000, 125))
        self.step(b, "2026-01-08")
        self.assertEqual(self.shares_of(b), (1125, 0))
        b = self.book(self.held(), [bonus()])
        for d in ("2026-01-05", "2026-03-01"):
            self.step(b, d)
        self.assertEqual(self.shares_of(b), (1000, 125))

    def two(self, credit):
        return [bonus(1, 0.125, "2026-01-05", credit), bonus(2, 0.15, "2026-01-07")]

    def test_two_bonuses_in_a_row(self):
        for credit, want in (("2026-01-06", (1125, 168)), (None, (1000, 293))):
            b = self.book(self.held(), self.two(credit))
            for d in ("2026-01-05", "2026-01-06", "2026-01-07"):
                self.step(b, d, close=200.0 if d < "2026-01-07" else 174.0)
            self.assertEqual(self.shares_of(b), want, credit)
            again = self.book(b.state(), self.two(credit))
            self.step(again, "2026-01-08", close=174.0)
            self.assertEqual(self.shares_of(again), want, credit)

    def test_a_sale_between_two_bonuses(self):
        sell = {"sym": "AAA", "side": "SELL", "why": "test"}
        for credit, sold, want in (("2026-01-05", 1125, None), (None, 1000, (0, 143))):  # 125 on the way, and 18 on them
            b = self.book(self.held(), self.two(credit))
            self.step(b, "2026-01-05", signals={"2026-01-05": "SELL"})
            fills, _, _ = self.step(b, "2026-01-06")
            self.assertEqual([f["qty"] for f in fills], [sold], credit)
            self.step(b, "2026-01-07", close=174.0)
            again = self.book(b.state(), self.two(credit))
            self.step(again, "2026-01-08", close=174.0)
            if want is None:
                self.assertNotIn("AAA", again.positions)
            else:
                self.assertEqual(self.shares_of(again), want)

    def test_a_run_missed_on_the_event_day(self):
        b = self.book(self.held(), self.two("2026-01-06"))
        self.step(b, "2026-01-08", close=174.0)  # both first days have passed
        self.assertEqual(self.shares_of(b), (1125, 168))
        self.assertFalse(b.halted)

    def test_shares_on_the_way_cannot_be_sold_but_take_a_place(self):
        sell = {"sym": "AAA", "side": "SELL", "why": "test"}
        b = self.book(self.held(pending=[sell]), [bonus()])
        self.step(b, "2026-01-05")
        self.cfg["max_positions"] = 1
        self.step(b, "2026-01-06", signals={"2026-01-06": "SELL"}, syms=("AAA", "BBB"))
        self.assertEqual(b.pending, [])
        self.assertEqual(b.kill_orders(), [])
        self.step(b, "2026-01-07", signals={"2026-01-07": "BUY"}, syms=("AAA", "BBB"))
        self.assertEqual(b.pending, [])

    def test_the_kill_switch_sells_arrived_shares_only_and_later_ones_too(self):
        b = self.book(self.held(), [bonus(credit="2026-01-07")])
        self.step(b, "2026-01-05", close=100.0)
        self.assertTrue(b.halted)
        self.assertEqual([o["sym"] for o in b.pending], ["AAA"])
        fills, _, _ = self.step(b, "2026-01-06", close=100.0)
        self.assertEqual([f["qty"] for f in fills], [1000])
        self.assertEqual(b.pending, [])
        self.step(b, "2026-01-07", close=100.0)
        self.assertEqual([o["sym"] for o in b.pending], ["AAA"])

    def test_a_cancelled_event_is_taken_out(self):
        b = self.book(self.held(), [bonus()])
        self.step(b, "2026-01-05")
        after = self.book(b.state(), [])
        self.step(after, "2026-01-06")
        self.assertEqual(self.shares_of(after), (1000, 0))
        self.assertAlmostEqual(after.positions["AAA"]["px"], 225.0)

    def test_a_buy_keeps_the_shares_on_the_way(self):
        buy = {"sym": "AAA", "side": "BUY", "why": "test"}
        state = {"cash": 300000.0, "peak": 300000.0, "equity": 300000.0, "k": 7, "last_date": "2026-01-06",
                 "positions": {}, "pending": [buy], "last_close": {"AAA": 200.0}}
        history = [("2026-01-01", "AAA", 1000), ("2026-01-05", "AAA", -1000)]
        b = self.book(state, [bonus()], history=history)
        fills, _, _ = self.step(b, "2026-01-07")
        bought = fills[0]["qty"]
        self.assertEqual(self.shares_of(b), (bought, 125))
        p = b.positions["AAA"]
        self.assertAlmostEqual(p["px"] * (bought + 125), 125 * 200.0 + bought * 200.0)  # the cost of all of them

    def test_an_event_entered_late(self):
        sell = {"sym": "AAA", "side": "SELL", "why": "test"}
        b = self.book(self.held(pending=[sell]))
        self.step(b, "2026-01-05", close=210.0)  # sold before the event was known (a fall inside the band)
        self.assertNotIn("AAA", b.positions)
        history = [("2026-01-01", "AAA", 1000), ("2026-01-05", "AAA", -1000)]
        late = self.book(b.state(), [bonus()], history=history)
        self.step(late, "2026-01-06")
        self.assertEqual(self.shares_of(late), (0, 125))
        self.assertAlmostEqual(late.positions["AAA"]["px"], 210.0)  # the last close, counted as money in, so no limit gets looser


class TestConfirmed(Case):
    """paper_confirm and the real book: holdings come from the answers."""

    def row(self, key, side, qty, date="2026-01-01", price=225.0):
        return {"id": key, "symbol": "AAA", "side": side, "filled_qty": qty, "filled_price": price, "trade_date": date,
                "state": "filled", "reason": "test"}

    def bought(self, found, qty=1000, arrivals=None):
        state = {"cash": 300000.0, "peak": 300000.0, "equity": 300000.0, "k": 5, "last_date": "2025-12-31",
                 "positions": {}, "pending": [], "last_close": {}}
        b = self.book(state, found, confirm=True, arrivals=arrivals)
        b.take([self.row("b", "BUY", qty)])
        self.step(b, "2026-01-01", close=225.0)
        return b

    def again(self, b, found, arrivals=None):
        return self.book(b.state(), found, confirm=True, arrivals=arrivals)

    def test_applied_once_and_arrives_only_when_confirmed(self):
        found = [bonus(credit="2026-01-06")]
        b = self.bought(found)
        money_in, value = b.money_in(), b.equity()
        self.step(b, "2026-01-05")
        self.assertEqual(self.shares_of(b), (1000, 125))
        self.assertAlmostEqual(b.equity(), value)
        self.assertAlmostEqual(b.money_in(), money_in)
        b = self.again(b, found)
        self.step(b, "2026-01-07")  # past the credit date: still on the way
        self.assertEqual(self.shares_of(b), (1000, 125))
        for _ in range(2):  # the same report twice
            b = self.again(b, found, arrivals={1: 125})
            self.assertEqual(self.shares_of(b), (1125, 0))
        self.assertEqual(self.shares_of(self.again(b, found, arrivals={1: 500})), (1125, 0))

    def test_arrived_shares_can_be_reported_sold(self):
        found = [bonus()]
        b = self.bought(found)
        self.step(b, "2026-01-05")
        _, refused, _ = b.take([self.row("s", "SELL", 1125, "2026-01-06", 200.0)])
        self.assertEqual(len(refused), 1)
        b = self.again(b, found, arrivals={1: 125})
        changed, _, _ = b.take([self.row("s", "SELL", 1125, "2026-01-06", 200.0)])
        self.assertEqual(changed, ["s"])
        self.assertNotIn("AAA", b.positions)

    def test_a_corrected_answer_changes_the_bonus(self):
        found = [bonus()]
        b = self.bought(found)
        self.step(b, "2026-01-05")
        b.take([self.row("b", "BUY", 800)])
        self.assertEqual(self.shares_of(b), (800, 100))
        b.take([self.row("b", "BUY", 800)])
        self.assertEqual(self.shares_of(b), (800, 100))
        b.take([self.row("s", "SELL", 400, "2026-01-02")])  # a late answer for a day before the event
        self.assertEqual(self.shares_of(b), (400, 50))

    def test_a_sale_on_the_first_day_keeps_the_bonus(self):
        found = [bonus()]
        b = self.bought(found)
        b.take([self.row("s", "SELL", 1000, "2026-01-05", 200.0)])
        self.step(b, "2026-01-05")
        self.assertEqual(self.shares_of(b), (0, 125))
        self.assertAlmostEqual(b.positions["AAA"]["px"], 225.0 * 1000 / 1125)

    def test_the_return_of_that_sale_is_measured_from_the_lower_cost(self):
        found = [bonus()]
        b = self.bought(found)
        b.take([self.row("s", "SELL", 1000, "2026-01-05", 200.0)])  # the answer comes in before the date is valued
        self.assertLess(b.taken["s"]["ret"], -0.1)
        self.step(b, "2026-01-05")
        self.assertAlmostEqual(b.taken["s"]["ret"], -self.cfg["fee"] * 2, places=3)
        self.assertEqual(b.corrected, ["s"])

    def test_a_cancelled_event_stays_once_its_shares_are_sold(self):
        b = self.bought([bonus()], arrivals={1: 125})
        self.step(b, "2026-01-05")
        b = self.again(b, [bonus()], {1: 125})
        b.take([self.row("s", "SELL", 1125, "2026-01-06", 200.0)])
        cash = b.cash
        b = self.again(b, [])
        self.assertEqual((b.cash, b.positions), (cash, {}))

    def test_two_bonuses_with_the_first_arrived_or_not(self):
        found = [bonus(1, 0.125, "2026-01-05"), bonus(2, 0.15, "2026-01-07")]
        for arrivals, want in (({1: 125}, (1125, 168)), (None, (1000, 293))):
            b = self.bought(found, arrivals=arrivals)
            self.step(b, "2026-01-05")
            b = self.again(b, found, arrivals)
            self.step(b, "2026-01-07", close=174.0)
            self.assertEqual(self.shares_of(b), want, arrivals)
            b.take([self.row("s", "SELL", 1000, "2026-01-06", 200.0)])  # a sale between the two, told late
            self.assertEqual(self.shares_of(b), (125, 18) if arrivals else (0, 143), arrivals)

    def test_two_sales_around_the_first_day_in_either_order(self):
        after = self.row("after", "SELL", 562, "2026-01-06", 200.0)
        before = self.row("before", "SELL", 500, "2026-01-02")
        got = []
        for order in ((before, after), (after, before)):
            b = self.bought([bonus()], arrivals={1: 125})
            self.step(b, "2026-01-05")
            b = self.again(b, [bonus()], {1: 125})
            for row in order:
                _, refused, _ = b.take([row])
                self.assertEqual(refused, [], row["id"])
            self.together(b)
            got.append((b.cash, b.positions, {k: round(v["ret"], 9) for k, v in b.taken.items() if v["side"] == "SELL"}))
        self.assertEqual(got[0], got[1])
        self.assertEqual(got[0][1], {})

    def test_a_late_sale_before_the_first_day_is_measured_from_the_old_cost(self):
        b = self.bought([bonus()])
        self.step(b, "2026-01-05")
        b.take([self.row("s", "SELL", 500, "2026-01-02")])  # at the price it was bought for
        self.assertAlmostEqual(b.taken["s"]["ret"], -self.cfg["fee"] * 2, places=3)
        self.assertEqual(self.shares_of(b), (500, 62))
        self.assertAlmostEqual(owned(b.positions["AAA"]) * b.positions["AAA"]["px"], 112500.0)

    def two_sold(self, arrivals, sold):
        found = [bonus(1, 0.125, "2026-01-05"), bonus(2, 0.15, "2026-01-07")]
        b = self.bought(found, arrivals=arrivals)
        self.step(b, "2026-01-05")
        b = self.again(b, found, arrivals)
        self.step(b, "2026-01-07")
        _, refused, _ = b.take([self.row("s", "SELL", sold, "2026-01-08", 174.0)])
        self.assertEqual(refused, [])
        return found, b

    def test_cancelling_the_first_of_two_events_after_shares_were_sold_stops_no_run(self):
        for arrivals, sold in (({1: 125, 2: 168}, 1293), ({2: 168}, 1168)):
            found, b = self.two_sold(arrivals, sold)
            cash, positions = b.cash, copy.deepcopy(b.positions)
            after = self.again(b, found[1:], arrivals)  # the reload must not raise
            self.step(after, "2026-01-08")
            self.assertEqual((after.cash, after.positions), (cash, positions), arrivals)  # the shares were used: it stays
            self.together(after)

    def test_a_smaller_entitlement_takes_from_its_own_event_only(self):
        found = [bonus(1, 1.0, "2026-01-05"), bonus(2, 0.125, "2026-01-07")]
        arrivals = {1: 257, 2: 70}
        b = self.bought(found, qty=282, arrivals=arrivals)
        self.step(b, "2026-01-05")
        b = self.again(b, found, arrivals)
        self.step(b, "2026-01-07")
        self.assertEqual(self.shares_of(b), (609, 25))
        b.take([self.row("s", "SELL", 282, "2026-01-06", 200.0)])
        self.together(b)
        self.assertEqual(self.shares_of(b), (292, 25))

    def test_a_sale_before_the_first_day_cannot_take_bonus_shares(self):
        found = [bonus()]
        b = self.bought(found, arrivals={1: 125})
        self.step(b, "2026-01-05")
        b = self.again(b, found, {1: 125})
        cash = b.cash
        _, refused, _ = b.take([self.row("s", "SELL", 1125, "2026-01-02")])
        self.assertEqual(len(refused), 1)
        self.assertEqual((b.cash, self.shares_of(b)), (cash, (1125, 0)))
        changed, _, _ = b.take([self.row("s", "SELL", 1000, "2026-01-02")])
        self.assertEqual(changed, ["s"])
        self.together(b)
        self.assertNotIn("AAA", b.positions)

    def test_a_cancelled_event_is_taken_out(self):
        b = self.bought([bonus()])
        self.step(b, "2026-01-05")
        b = self.again(b, [])
        self.assertEqual(self.shares_of(b), (1000, 0))
        self.assertAlmostEqual(b.positions["AAA"]["px"], 225.0)


class TestRandom(Case):
    """Many random books with a fixed seed. All shares owned must match a separate count made from the fills, and the
    records of the events must match the positions."""
    DAYS = [f"2026-02-{n:02d}" for n in range(1, 15)]
    SYMS = ("AAA", "BBB")

    def events_of(self, rng):
        out = []
        for sym in self.SYMS:
            for first_day in sorted(rng.sample(self.DAYS[2:12], 2)):
                credit = rng.choice([None, rng.choice([d for d in self.DAYS if d >= first_day])])
                out.append(bonus(len(out) + 1, rng.choice([0.03, 0.125, 0.29, 1.0]), first_day, credit, sym))
        return out

    def count(self, moves, found, sym):
        """Bought less sold, plus each bonus on all shares owned before its first day."""
        granted = []  # (first day, shares)
        for e in sorted((e for e in found if e["symbol"] == sym), key=lambda e: e["first_day"]):
            before = sum(q for d, s, q in moves if s == sym and d < e["first_day"])
            before += sum(n for f, n in granted if f < e["first_day"])
            granted.append((e["first_day"], events.shares(max(before, 0), e["ratio"])))
        return sum(q for d, s, q in moves if s == sym) + sum(n for _, n in granted)

    def check(self, book, moves, found, d, seed):
        self.together(book)
        for sym in self.SYMS:
            have = owned(book.positions[sym]) if sym in book.positions else 0
            want = self.count(moves, [e for e in found if e["first_day"] <= d], sym)
            self.assertEqual(have, want, (seed, d, sym, moves, found, book.bonus))

    def day(self, book, d, signals=None):
        frames = {s: pd.DataFrame({"open": [100.0], "high": [101.0], "low": [99.0], "close": [100.0]}, index=[d])
                  for s in self.SYMS}
        return book.step(d, {s: f.loc[d] for s, f in frames.items()}, frames, list(self.SYMS), Script(signals))

    def start(self):
        return {"cash": 10 ** 7, "peak": 10 ** 7, "equity": 10 ** 7, "k": 0, "last_date": "", "positions": {},
                "pending": [], "last_close": {}}

    def test_paper_books(self):
        for seed in range(300):
            rng = random.Random(seed)
            found = self.events_of(rng)
            # an event may be entered late; per share they are entered in the order of their first days
            entered = {}
            for sym in self.SYMS:
                mine = [e for e in found if e["symbol"] == sym]
                days = sorted(rng.sample(range(len(self.DAYS)), 2))
                entered.update({e["id"]: day for e, day in zip(mine, days)})
            state, moves = self.start(), []
            for i, d in enumerate(self.DAYS):
                known = [e for e in found if entered[e["id"]] <= i]
                book = self.book(state, known, history=list(moves))
                fills, _, _ = self.day(book, d, {d: rng.choice(["BUY", "SELL", None])})
                moves += [(f["date"], f["symbol"], f["qty"] if f["side"] == "BUY" else -f["qty"]) for f in fills]
                self.check(book, moves, known, d, seed)
                state = book.state()

    def test_confirmed_books(self):
        for seed in range(300):
            rng = random.Random(seed)
            found = self.events_of(rng)
            entered = {e["id"]: rng.randrange(len(self.DAYS)) for e in found}
            state, rows, arrivals, reached = self.start(), {}, {}, []
            for i, d in enumerate(self.DAYS):
                known = [e for e in found if entered[e["id"]] <= i]
                for e in known:
                    if rng.random() < 0.3:
                        arrivals[e["id"]] = arrivals.get(e["id"], 0) + rng.randrange(1, 200)
                book = self.book(state, known, confirm=True, arrivals=arrivals)
                for _ in range(rng.randrange(3)):
                    if rows and rng.random() < 0.3:  # a corrected answer
                        key = rng.choice(sorted(rows))
                        row = dict(rows[key], filled_qty=rng.randrange(1, 400))
                    else:  # a new answer, sometimes a late one
                        key = f"r{len(rows)}"
                        row = {"id": key, "symbol": rng.choice(self.SYMS), "side": rng.choice(["BUY", "BUY", "SELL"]),
                               "filled_qty": rng.randrange(1, 400), "filled_price": 100.0, "state": "filled",
                               "trade_date": rng.choice(self.DAYS[:i + 1]), "reason": "test"}
                    rows[key] = row
                    book.take([row])
                    self.together(book)
                self.day(book, d)
                moves = [(t["date"], t["sym"], t["qty"] if t["side"] == "BUY" else -t["qty"]) for t in book.taken.values()]
                reached = [e for e in known if e["first_day"] <= d]
                self.check(book, moves, reached, d, seed)
                state = book.state()


    def history(self, rng, found, arrivals):
        """A true history in date order: buys, then sales of what can be sold that day."""
        rows, moves, held, granted = [], [], {s: 0 for s in self.SYMS}, {}
        for d in self.DAYS:
            for e in found:
                if e["first_day"] == d:
                    s = e["symbol"]
                    before = sum(q for day, x, q in moves if x == s and day < d)
                    before += sum(n for x, f, n in granted.values() if x == s and f < d)
                    n = events.shares(max(before, 0), e["ratio"])
                    granted[e["id"]] = (s, d, n)
                    held[s] += min(n, arrivals.get(e["id"], 0))
            for side in ("BUY", "BUY", "SELL", "SELL"):
                sym = rng.choice(self.SYMS)
                if rng.random() < 0.6 or (side == "SELL" and not held[sym]):
                    continue
                qty = rng.randrange(1, 400) if side == "BUY" else rng.choice([held[sym], rng.randrange(1, held[sym] + 1)])
                held[sym] += qty if side == "BUY" else -qty
                moves.append((d, sym, qty if side == "BUY" else -qty))
                rows.append({"id": f"r{len(rows):03d}", "symbol": sym, "side": side, "filled_qty": qty,
                             "filled_price": float(rng.randrange(80, 121)), "state": "filled", "trade_date": d,
                             "reason": "test"})
        return rows

    def shuffled(self, rng, rows):
        """Any order in which no sale comes before a buy dated up to its day: nobody sells what they have not bought."""
        left, out = list(rows), []
        while left:
            ready = [r for r in left if r["side"] == "BUY"
                     or not any(b["side"] == "BUY" and b["trade_date"] <= r["trade_date"] for b in left)]
            out.append(rng.choice(ready))
            left.remove(out[-1])
        return out

    def reported(self, found, arrivals, rows, early):
        """The book after these answers, one by one; `early` of them arrive before the events are reached."""
        book = self.book(self.start(), found, confirm=True, arrivals=arrivals)
        for row in rows[:early]:
            book.take([row])
        for d in self.DAYS:
            self.day(book, d)
        for row in rows[early:]:
            book.take([row])
        _, refused, _ = book.take(rows)  # every run offers all of them again
        self.together(book)
        return book, sorted(book.refused)

    def test_the_order_of_true_answers_changes_nothing(self):
        for seed in range(300):
            rng = random.Random(seed)
            found = self.events_of(rng)
            arrivals = {e["id"]: rng.choice([0, 30, 10 ** 6]) for e in found}
            rows = self.history(rng, found, arrivals)
            results = []
            for order, early in ((rows, 0), (self.shuffled(rng, rows), 0), (self.shuffled(rng, rows), len(rows) // 2)):
                book, refused = self.reported(found, arrivals, order, early)
                self.assertEqual(refused, [], (seed, early, [r["id"] for r in order]))
                results.append((round(book.cash, 4), {s: (p["qty"], p.get("coming", 0), round(p["px"], 6)) for s, p in book.positions.items()},
                                {k: round(v["ret"], 9) for k, v in book.taken.items() if v["side"] == "SELL"}))
            self.assertEqual(results[0], results[1], seed)
            self.assertEqual(results[0], results[2], seed)


class Flat(tc.FakeBD):
    """AAA at 225 until the first day, 2026-01-05, then 200."""

    def load_history(self, start, end, symbols=None, use_cache=True):
        d = pd.bdate_range("2025-07-01", end)
        dates = d.strftime("%Y-%m-%d")
        close = [225.0 if x < "2026-01-05" else 200.0 for x in dates]
        return {"AAA": pd.DataFrame({"date": dates, "open": close, "high": close, "low": close, "close": close,
                                     "volume": 1000})}


class Falls(Script):
    """Sells on a fall of more than 5% in a day, as the prices it is shown say."""

    def prepare(self, df):
        return df.copy()

    def signal(self, df, i, holding):
        if holding and i and df["close"].iat[i] < df["close"].iat[i - 1] * 0.95:
            return ("SELL", "fell")
        return None


class TestDaily(tc.DBBase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, "records", "dse"))
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            json.dump(["AAA"], f)
        self.cfg["mode"] = "paper"

    def seed(self, book="paper", **more):
        value = 10000.0 + 1000 * 225.0
        self.rec.put_state("dse", {"cash": 10000.0, "peak": value, "equity": value, "k": 5, "last_date": "2026-01-01",
                                   "positions": {"AAA": {"qty": 1000, "px": 225.0, "d": "2025-12-01", "k": 0}},
                                   "pending": [], "last_close": {"AAA": 225.0}, **more}, book)

    def add(self, credit=None, first_day="2026-01-05"):
        event = events.check({"market": "dse", "symbol": "AAA", "kind": "bonus", "percent": 12.5,
                              "first_day": first_day, "link": "https://example.com"})
        return self.rec.add_event(dict(event, credit_date=credit))

    def run_day(self, day, appr=None):
        with contextlib.redirect_stdout(io.StringIO()):
            return daily.run(self.cfg, appr or {}, Flat(self.cfg), Falls(), self.h, self.rec, today=day)

    def position(self, book="paper"):
        p = self.rec.get_state("dse", book)["positions"]["AAA"]
        return p["qty"], p.get("coming", 0)

    def test_an_event_ahead_of_time_changes_no_report_signal_or_book(self):
        def once():
            self.seed()
            report = self.run_day("2026-01-02")
            return report, self.rec.get_state("dse"), self.rec.signals("dse")

        plain = once()
        self.rec = testdb.fresh()
        self.addCleanup(self.rec.close)
        self.add(first_day="2026-01-05")
        got = once()
        self.assertEqual(got[0], plain[0])
        self.assertEqual(got[1], plain[1])
        self.assertEqual([{k: v for k, v in r.items() if k != "created"} for r in got[2]],
                         [{k: v for k, v in r.items() if k != "created"} for r in plain[2]])

    def test_paper_no_false_sell_and_the_shares_are_shown(self):
        self.seed()
        self.add(credit="2026-01-07")
        report = self.run_day("2026-01-05")
        self.assertEqual(self.position(), (1000, 125))
        self.assertEqual(self.position("nonews"), (1000, 125))
        self.assertIn("125 on the way", report)
        self.assertIn("(now 200.00)", report)
        self.assertNotIn("SELL", report)
        self.assertNotIn("KILL", report)
        self.assertIsNone(self.run_day("2026-01-05"))  # the same day again
        self.assertEqual(self.position(), (1000, 125))
        self.run_day("2026-01-07")
        self.assertEqual(self.position(), (1125, 0))

    def test_entered_after_the_share_was_sold(self):
        self.rec.add_order("dse", "paper", {"date": "2025-12-01", "symbol": "AAA", "side": "BUY", "qty": 1000,
                                            "price": 225.0, "reason": "test"})
        self.seed()
        self.run_day("2026-01-05")  # the fall looks like a sell
        self.run_day("2026-01-06")
        self.assertNotIn("AAA", self.rec.get_state("dse")["positions"])
        self.add()
        self.run_day("2026-01-07")
        self.assertEqual(self.position(), (0, 125))

    def test_without_the_event_the_same_fall_is_a_sell(self):
        self.seed()
        self.assertIn("SELL AAA", self.run_day("2026-01-05"))

    def test_the_client_gets_real_prices_only(self):
        class Always(Falls):
            def signal(self, df, i, holding):
                return ("SELL", "test") if holding else None

        self.seed(last_date="2026-01-02")
        self.add()
        with contextlib.redirect_stdout(io.StringIO()):
            daily.run(self.cfg, {}, Flat(self.cfg), Always(), self.h, self.rec, today="2026-01-05")
        row = self.rec.signals("dse")[0]
        self.assertEqual((row["side"], row["suggested_qty"], row["last_close"]), ("SELL", 1000, 200))
        self.assertEqual(self.rec.get_state("dse")["last_close"]["AAA"], 200.0)

    def test_paper_confirm_arrives_by_confirmation(self):
        self.cfg["paper_confirm"] = True
        self.seed(confirm=True)
        number = self.add(credit="2026-01-05")
        report = self.run_day("2026-01-05")
        self.assertEqual(self.position(), (1000, 125), report)
        self.rec.add_arrival(number, "real", 125)  # the other book's arrival does not count here
        self.run_day("2026-01-06")
        self.assertEqual(self.position(), (1000, 125))
        self.rec.add_arrival(number, "paper", 125)
        self.run_day("2026-01-07")
        self.assertEqual(self.position(), (1125, 0))

    def test_the_real_book_and_the_holdings_the_server_reads(self):
        self.cfg["mode"] = "alert"
        appr = {"client_approved": True, "paper_days_required": 3, "legal_ok": True}
        self.rec.save_report("dse", "script", self.h, True, {})
        for d in ["2025-12-01", "2025-12-02", "2025-12-03"]:
            self.rec.add_paper_day("dse", self.h, d, 100000)
        self.rec.set_capital_limit("dse", 500000)
        self.seed("real", confirm=True, funded=235000.0, limit_funded=500000.0)
        number = self.add(credit="2026-01-05")
        report = self.run_day("2026-01-05", appr)
        self.assertEqual(self.position("real"), (1000, 125), report)
        server = testdb.as_user("tradebot_server")
        from core.records import Records
        rec = Records(server)
        self.addCleanup(rec.close)
        rec.add_arrival(number, "real", 125)
        view = holdings.view(self.cfg, rec, "real")  # before the next run
        self.assertEqual(view["positions"]["AAA"]["qty"], 1125)
        self.run_day("2026-01-06", appr)
        self.assertEqual(self.position("real"), (1125, 0))

    def test_restart_keeps_the_shares_on_the_way(self):
        self.seed("real", confirm=True, funded=235000.0)
        self.add()
        data = {s: df[df["date"] >= "2025-12-01"] for s, df in Flat(self.cfg).load_history("", "2026-08-03").items()}
        seen = []
        restart.restart(self.cfg, Flat(self.cfg), self.rec, data, [("AAA", 1000, 200.0)],
                        lambda text: seen.append(text) or True)
        self.assertEqual(self.position("real"), (1000, 125))
        self.assertIn("125 on the way", seen[0])


class TestMay2025(tc.Base):
    """Real DSE rows of BRACBANK and CITYBANK, with the two bonuses of May 2025."""

    def simulate(self, found):
        rows = pd.read_csv(DATA)
        data = {s: df.drop(columns="symbol").reset_index(drop=True) for s, df in rows.groupby("symbol")}
        dates = sorted(rows["date"].unique())
        with contextlib.redirect_stdout(io.StringIO()):
            trades, _ = backtest.simulate(self.cfg, tc.FakeBD(self.cfg), strat.load("sma_20_50"), data, list(data), dates, found)
        return [(t.symbol, t.entry, t.exit, round(t.ret * 100, 1)) for t in trades.itertuples() if "2025-05" in t.exit]

    def test_the_fall_of_the_first_day_is_not_a_loss(self):
        found = [dict(e, id=n) for n, e in enumerate(events.load(), 1) if e["first_day"] < "2025-07"]
        raw, adjusted = self.simulate([]), self.simulate(found)
        self.assertEqual(raw, [("CITYBANK", "2025-05-19", "2025-05-24", -13.7), ("BRACBANK", "2025-05-22", "2025-05-27", -13.7)])
        self.assertEqual(adjusted, [("CITYBANK", "2025-05-19", "2025-05-24", -3.0), ("BRACBANK", "2025-05-22", "2025-05-28", -5.0)])


if __name__ == "__main__":
    unittest.main()
