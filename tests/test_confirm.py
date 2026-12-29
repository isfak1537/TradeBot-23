"""The client's answers change the holdings (task L8): the book alone, without a database."""
import random
import unittest

import pandas as pd

import test_core as tc
from core.book import Book

FEE = 0.004
SYMS = ["AAA", "BBB"]


def day(i):
    """Sunday to Thursday only, so a day is also the next trading day of the one before."""
    return pd.bdate_range("2026-09-06", periods=i + 1, freq="C", weekmask="Sun Mon Tue Wed Thu")[i].date().isoformat()


def bar(close):
    return pd.Series({"open": close, "high": close * 1.01, "low": close * 0.99, "close": close})


def answer(sym, side, i, qty, price, n=""):
    """A filled signal row, as the server leaves it. i is the number of its trade date."""
    return {"id": f"dse-{day(i)}-{sym}-{side}{n}", "symbol": sym, "side": side, "trade_date": day(i),
            "filled_qty": qty, "filled_price": price, "mode": "alert", "reason": "rule"}


def skipped(row):
    """The row after "I did not buy or sell", as the server leaves it."""
    return dict(row, state="skipped", filled_qty=0, filled_price=None)


class Quiet:
    def signal(self, df, i, holding):
        return None


class BookBase(tc.Base):
    def book(self, state=None, cash=100000.0):
        state = state or {"cash": cash, "peak": cash, "equity": cash, "funded": cash}
        return Book(self.cfg, tc.FakeBD(self.cfg), state, limit=1e9, confirm=True)

    def reload(self, book):
        """As between two daily runs: only the state is kept."""
        return Book(self.cfg, tc.FakeBD(self.cfg), book.state(), limit=1e9, confirm=True)

    def step(self, book, i, closes, rows=()):
        done = book.take(list(rows))
        book.step(day(i), {s: bar(c) for s, c in closes.items()}, {}, SYMS, Quiet())
        return done

    def play(self, prices, plan, cash=100000.0, before=None):
        """prices: one {symbol: close} per day. plan: {day number: [answer rows that are new or changed before that day]}."""
        book, rows = self.book(cash=cash), {}
        for i, closes in enumerate(prices):
            for row in plan.get(i, ()):
                rows[row["id"]] = row
            self.step(book, i, closes, rows.values())
            book = self.reload(book)
        return book

    def same_money(self, a, b):
        self.assertAlmostEqual(a.cash, b.cash, 6)
        self.assertAlmostEqual(a.funded, b.funded, 6)
        self.assertAlmostEqual(a.equity_prev, b.equity_prev, 6)
        self.assertEqual({s: p["qty"] for s, p in a.positions.items()}, {s: p["qty"] for s, p in b.positions.items()})
        for s, p in a.positions.items():
            self.assertAlmostEqual(p["px"], b.positions[s]["px"], 6)


FLAT = [{"AAA": 100.0, "BBB": 50.0}] * 6


class TestAnswers(BookBase):
    def test_nothing_fills_by_itself(self):
        book = self.book()
        book.pending = [{"sym": "AAA", "side": "BUY", "why": "rule"}]
        self.step(book, 0, FLAT[0])
        self.assertEqual((book.positions, book.cash, book.pending), ({}, 100000.0, []))

    def test_a_filled_buy_and_the_same_answer_again(self):
        book = self.book()
        row = answer("AAA", "BUY", 1, 10, 100.0)
        self.step(book, 0, FLAT[0])
        self.step(book, 1, FLAT[1], [row])
        cash = 100000 - 10 * 100 * (1 + FEE)
        self.assertAlmostEqual(book.cash, cash)
        self.assertEqual((book.positions["AAA"]["qty"], book.positions["AAA"]["px"]), (10, 100.0))
        self.assertEqual(book.state()["applied"], {row["id"]: 10})
        changed, refused, _ = self.step(self.reload(book), 2, FLAT[2], [row])
        self.assertEqual((changed, refused), ([], []))

    def test_a_part_fill_then_the_total(self):
        row = answer("AAA", "BUY", 1, 4, 100.0)
        book = self.play(FLAT[:4], {1: [row], 3: [dict(row, filled_qty=10, filled_price=101.0)]})
        self.assertEqual((book.positions["AAA"]["qty"], book.state()["applied"][row["id"]]), (10, 10))
        self.assertAlmostEqual(book.cash, 100000 - 10 * 101 * (1 + FEE))

    def test_a_part_sell_keeps_the_rest_and_a_full_sell_ends_it(self):
        buy = answer("AAA", "BUY", 1, 10, 100.0)
        sell = answer("AAA", "SELL", 3, 4, 110.0)
        book = self.play(FLAT[:5], {1: [buy], 3: [sell]})
        self.assertEqual(book.positions["AAA"]["qty"], 6)
        self.assertAlmostEqual(book.cash, 100000 - 1004 + 440 * (1 - FEE))
        self.assertAlmostEqual(book.state()["taken"][sell["id"]]["ret"], 110 * (1 - FEE) / (100 * (1 + FEE)) - 1)
        book = self.play(FLAT[:5], {1: [buy], 3: [dict(sell, filled_qty=10)]})
        self.assertEqual(book.positions, {})

    def test_a_sell_above_the_shares_held_is_refused_and_reported_once(self):
        book = self.book()
        buy, sell = answer("AAA", "BUY", 1, 10, 100.0), answer("AAA", "SELL", 2, 11, 100.0)
        self.step(book, 0, FLAT[0])
        self.step(book, 1, FLAT[1], [buy])
        _, refused, _ = self.step(book, 2, FLAT[2], [buy, sell])
        self.assertEqual([r["id"] for r, _ in refused], [sell["id"]])
        self.assertEqual(book.positions["AAA"]["qty"], 10)
        _, refused, _ = self.step(self.reload(book), 3, FLAT[3], [buy, sell])
        self.assertEqual(refused, [])
        book = self.reload(book)
        self.step(book, 3, FLAT[3], [buy, dict(sell, filled_qty=10)])
        self.assertEqual(book.positions, {})

    def test_lowering_a_buy_below_what_was_sold_is_refused(self):
        buy, sell = answer("AAA", "BUY", 1, 10, 100.0), answer("AAA", "SELL", 3, 8, 100.0)
        book = self.play(FLAT[:4], {1: [buy], 3: [sell]})
        _, refused, _ = self.step(book, 4, FLAT[4], [dict(buy, filled_qty=5), sell])
        self.assertEqual([r["id"] for r, _ in refused], [buy["id"]])
        self.assertEqual((book.positions["AAA"]["qty"], book.state()["applied"][buy["id"]]), (2, 10))

    def test_a_quantity_or_price_of_zero_or_less_is_refused(self):
        for qty, price in [(0, 100.0), (-5, 100.0), (5, 0.0), (5, -1.0)]:
            book = self.book()
            _, refused, _ = self.step(book, 1, FLAT[1], [answer("AAA", "BUY", 1, qty, price)])
            self.assertEqual((len(refused), book.positions, book.cash), (1, {}, 100000.0), (qty, price))

    def test_a_fraction_of_a_share_is_refused(self):
        book = self.book()
        _, refused, _ = self.step(book, 1, FLAT[1], [answer("AAA", "BUY", 1, 1.5, 100.0)])
        self.assertEqual((len(refused), book.positions), (1, {}))

    def test_a_buy_above_the_cash_is_money_the_client_added(self):
        row = answer("AAA", "BUY", 1, 20, 100.0)
        book = self.play(FLAT[:2], {1: [row]}, cash=1000.0)
        added = 20 * 100 * (1 + FEE) - 1000
        self.assertEqual(book.cash, 0.0)
        self.assertAlmostEqual(book.funded, 1000 + added)
        self.assertAlmostEqual(book.peak, 1000 + added)
        self.assertAlmostEqual(book.equity_prev, 2000.0)
        self.assertAlmostEqual(book.state()["taken"][row["id"]]["added"], added)

    def test_a_lower_cost_takes_the_added_money_out_again(self):
        row = answer("AAA", "BUY", 1, 20, 100.0)
        book = self.play(FLAT[:4], {1: [row], 3: [dict(row, filled_qty=5)]}, cash=1000.0)
        self.same_money(book, self.play(FLAT[:4], {1: [dict(row, filled_qty=5)]}, cash=1000.0))
        self.assertEqual((book.funded, book.peak), (1000.0, 1000.0))

    def test_a_late_answer_moves_the_previous_value_but_never_lowers_the_peak(self):
        prices = [{"AAA": 100.0}, {"AAA": 100.0}, {"AAA": 80.0}, {"AAA": 80.0}]
        book = self.play(prices[:3], {})
        book.take([answer("AAA", "BUY", 1, 100, 100.0)])
        self.assertAlmostEqual(book.equity_prev, 100000 - 100 * 100 * (1 + FEE) + 100 * 80)
        self.assertEqual(book.peak, 100000.0)

    def test_a_larger_total_reported_later_does_not_lower_the_peak(self):
        prices = [{"AAA": 100.0}, {"AAA": 130.0}, {"AAA": 70.0}, {"AAA": 70.0}]
        row = answer("AAA", "BUY", 1, 100, 100.0)
        first = self.play(prices[:3], {1: [row]})
        later = self.play(prices, {1: [row], 3: [dict(row, filled_qty=110, filled_price=120.0)]})
        self.assertAlmostEqual(later.peak, first.peak, 6)  # exactly the earlier peak, not anything higher

    def test_an_answer_in_time_is_like_a_fill_at_the_open(self):
        row = answer("AAA", "BUY", 1, 10, 100.0)
        book = self.play(FLAT[:2], {1: [row]})
        self.assertEqual((book.positions["AAA"]["d"], book.positions["AAA"]["k"]), (day(1), 1))
        late = self.play(FLAT[:5], {4: [row]})
        self.assertEqual((late.positions["AAA"]["d"], late.positions["AAA"]["k"]), (day(1), 1))

    def test_a_sell_of_unsettled_shares_is_recorded_with_a_warning(self):
        buy, sell = answer("AAA", "BUY", 1, 10, 100.0), answer("AAA", "SELL", 2, 10, 100.0)
        book = self.play(FLAT[:2], {1: [buy]})
        _, refused, notes = self.step(book, 2, FLAT[2], [buy, sell])
        self.assertEqual((refused, book.positions), ([], {}))
        self.assertTrue(any("not settled" in n for n in notes), notes)

    def test_a_halted_book_shows_its_sells_every_day_until_sold(self):
        prices = [{"AAA": 100.0}, {"AAA": 100.0}, {"AAA": 60.0}, {"AAA": 60.0}, {"AAA": 60.0}]
        buy = answer("AAA", "BUY", 1, 500, 100.0)
        book = self.play(prices[:4], {1: [buy]})
        self.assertTrue(book.halted)
        self.assertEqual([o["sym"] for o in book.pending], ["AAA"])
        self.step(book, 4, prices[4], [buy, answer("AAA", "SELL", 4, 500, 60.0)])
        self.assertEqual((book.pending, book.positions, book.halted), ([], {}, True))

    def test_a_correction_does_not_end_a_halt(self):
        prices = [{"AAA": 100.0}, {"AAA": 100.0}, {"AAA": 60.0}]
        buy = answer("AAA", "BUY", 1, 500, 100.0)
        book = self.play(prices, {1: [buy]})
        self.step(book, 3, prices[2], [dict(buy, filled_qty=1)])
        self.assertTrue(book.halted)

    def test_a_placed_buy_keeps_its_share_place_and_money(self):
        frames = {s: pd.DataFrame({"close": [100.0]}, index=[day(0)]) for s in SYMS}

        class Always:
            def signal(self, df, i, holding):
                return ("SELL" if holding else "BUY", "rule")

        for reserved, max_positions, want in [({"AAA": 500.0}, 10, ["BBB"]), ({"CCC": 500.0}, 1, [])]:
            self.cfg["max_positions"] = max_positions
            book = self.book()
            book.reserved = reserved
            book.step(day(0), {s: bar(100.0) for s in SYMS}, frames, SYMS, Always())
            self.assertEqual([o["sym"] for o in book.pending], want)
        self.cfg["max_positions"] = 10
        book = self.book(cash=1000.0)
        book.reserved = {"CCC": 950.0}
        book.step(day(0), {s: bar(100.0) for s in SYMS}, frames, SYMS, Always())
        self.assertEqual((book.pending, [x["available"] for x in book.low_balance]), ([], [50.0, 50.0]))


class TestFee(BookBase):
    """A changed fee in the config never moves money that is already in the book."""

    def test_an_earlier_answer_keeps_the_fee_it_was_taken_with(self):
        first, second = answer("AAA", "BUY", 1, 100, 100.0), answer("BBB", "BUY", 3, 10, 50.0)
        book = self.play(FLAT[:3], {1: [first]})
        self.cfg["fee"] = 0.002
        book = self.reload(book)
        self.step(book, 3, FLAT[3], [first, second])
        self.assertAlmostEqual(book.cash, 100000 - 10000 * 1.004 - 500 * 1.002)

    def test_a_later_correction_still_uses_the_first_fee(self):
        row = answer("AAA", "BUY", 1, 100, 100.0)
        book = self.play(FLAT[:3], {1: [row]})
        self.cfg["fee"] = 0.002
        book = self.reload(book)
        self.step(book, 3, FLAT[3], [dict(row, filled_qty=90)])
        self.assertAlmostEqual(book.cash, 100000 - 9000 * 1.004)

    def test_the_return_of_a_sale_uses_the_fee_of_each_side(self):
        buy, sell = answer("AAA", "BUY", 1, 10, 100.0), answer("AAA", "SELL", 3, 10, 110.0)
        book = self.play(FLAT[:3], {1: [buy]})
        self.cfg["fee"] = 0.002
        book = self.reload(book)
        self.step(book, 3, FLAT[3], [buy, sell])
        self.assertAlmostEqual(book.state()["taken"][sell["id"]]["ret"], 110 * 0.998 / (100 * 1.004) - 1)


class TestTakingBackAFill(BookBase):
    """The measure is a book that never had the answer."""

    def pair(self, prices, row, when, others=None, cash=100000.0, taken_at=1):
        others = others or {}
        plan = {k: list(v) for k, v in others.items()}
        plan.setdefault(taken_at, []).append(row)
        plan.setdefault(when, []).append(skipped(row))
        return self.play(prices, plan, cash=cash), self.play(prices, others, cash=cash)

    def same(self, a, b):
        self.same_money(a, b)
        self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_it_leaves_the_book_as_if_the_answer_was_never_given(self):
        for seed in range(60):
            rng = random.Random(seed)
            prices = walk(rng, 12)
            row = answer("AAA", "BUY", 1, rng.randint(50, 900), prices[1]["AAA"])
            others = {2: [answer("BBB", "BUY", 2, rng.randint(50, 900), prices[2]["BBB"])]}
            for when in (3, 10):
                for cash in (100000.0, 5000.0):  # with 5000 both buys are money the client added
                    with self.subTest(seed=seed, when=when, cash=cash):
                        a, b = self.pair(prices, row, when, others, cash)
                        self.same(a, b)
                        self.assertNotIn(row["id"], a.state()["applied"])

    def test_nothing_of_a_larger_total_stays(self):
        prices = [{"AAA": c} for c in (100, 100, 150, 150, 90, 90)]
        row = answer("AAA", "BUY", 1, 10, 100.0)
        a = self.play(prices, {1: [row], 3: [dict(row, filled_qty=100, filled_price=160.0)], 5: [skipped(row)]})
        self.same(a, self.play(prices, {}))

    def test_nothing_of_it_stays_in_the_kept_peak_of_another_answer(self):
        """A's shares were in the book when B's larger total kept the peak."""
        prices = [{"AAA": a, "BBB": b} for a, b in ((100, 50), (100, 50), (200, 50), (200, 50), (100, 50), (100, 50))]
        a_row, b_row = answer("AAA", "BUY", 1, 500, 100.0), answer("BBB", "BUY", 1, 10, 50.0)
        larger = dict(b_row, filled_qty=20, filled_price=80.0)
        got = self.play(prices, {1: [a_row, b_row], 3: [larger], 5: [skipped(a_row)]})
        self.same(got, self.play(prices, {1: [b_row], 3: [larger]}))

    def test_an_earlier_larger_total_does_not_come_back_with_a_later_filled(self):
        prices = [{"AAA": c} for c in (100, 100, 150, 150, 150, 150, 150)]
        row = answer("AAA", "BUY", 1, 100, 100.0)
        a = self.play(prices, {1: [row], 3: [dict(row, filled_qty=110, filled_price=160.0)], 4: [skipped(row)],
                               6: [dict(row, filled_qty=5)]})
        b = self.play(prices, {6: [dict(row, filled_qty=5)]})
        self.same(a, b)

    def test_a_wrong_sale_taken_back_gives_the_shares_back(self):
        buy, sell = answer("AAA", "BUY", 1, 10, 100.0), answer("AAA", "SELL", 3, 10, 110.0)
        a = self.play(FLAT[:5], {1: [buy], 3: [sell], 4: [skipped(sell)]})
        self.same(a, self.play(FLAT[:5], {1: [buy]}))

    def test_a_buy_whose_shares_were_sold_stays_and_is_reported_once(self):
        buy, sell = answer("AAA", "BUY", 1, 10, 100.0), answer("AAA", "SELL", 3, 4, 100.0)
        book = self.play(FLAT[:4], {1: [buy], 3: [sell]})
        cash = book.cash
        _, refused, _ = self.step(book, 4, FLAT[4], [skipped(buy), sell])
        self.assertEqual([r["id"] for r, _ in refused], [buy["id"]])
        self.assertEqual((book.cash, book.positions["AAA"]["qty"]), (cash, 6))
        book = self.reload(book)
        _, refused, _ = self.step(book, 5, FLAT[5], [skipped(buy), sell])
        self.assertEqual(refused, [])
        book = self.reload(book)
        _, refused, _ = self.step(book, 5, FLAT[5], [skipped(buy), skipped(sell)])  # both taken back
        self.assertEqual((refused, book.positions, book.cash), ([], {}, 100000.0))

    def test_a_later_filled_counts_again(self):
        row = answer("AAA", "BUY", 1, 10, 100.0)
        book = self.play(FLAT[:5], {1: [row], 2: [skipped(row)], 4: [row]})
        self.assertEqual(book.positions["AAA"]["qty"], 10)
        self.assertAlmostEqual(book.cash, 100000 - 1004)

    def test_a_refused_fill_that_is_taken_back_is_forgotten(self):
        sell = answer("AAA", "SELL", 1, 10, 100.0)
        book = self.play(FLAT[:3], {1: [sell], 2: [skipped(sell)]})
        self.assertEqual((book.state()["refused"], [e for e in book.log if "take" in e]), ({}, []))

    def test_a_skip_that_was_never_filled_changes_nothing(self):
        row = answer("AAA", "BUY", 1, 10, 100.0)
        self.same(self.play(FLAT[:3], {1: [skipped(row)]}), self.play(FLAT[:3], {}))


def walk(rng, days, symbols=SYMS):
    price = {s: 100.0 for s in symbols}
    out = []
    for _ in range(days):
        price = {s: round(p * (1 + rng.uniform(-0.08, 0.085)), 2) for s, p in price.items()}
        out.append(price)
    return out


class TestPeakAfterACorrection(BookBase):
    """The measure is a second book that got the right answer from the start."""

    def both(self, prices, right, wrong, when, taken_at=1, extra=None):
        """right: the right answer row. wrong: the values typed first, then one per later correction.
        when: the day number of each correction. extra: {day: [other correct answers]}."""
        extra = extra or {}
        first = {k: list(v) for k, v in extra.items()}
        first.setdefault(taken_at, []).append(dict(right, **wrong[0]))
        for n, i in enumerate(when):
            first.setdefault(i, []).append(dict(right, **wrong[n + 1]) if n + 1 < len(wrong) else right)
        second = {k: list(v) for k, v in extra.items()}
        second.setdefault(taken_at, []).append(right)
        return self.play(prices, first), self.play(prices, second)

    def cases(self, typed):
        """Random prices; the correction one day or many days later; also while the book is below its peak."""
        below = 0
        for seed in range(60):
            rng = random.Random(seed)
            prices = walk(rng, 12)
            right = answer("AAA", "BUY", 1, rng.randint(50, 400), prices[1]["AAA"])
            for when in (2, 10):
                a, b = self.both(prices, right, [typed(rng, right)], [when])
                below += b.equity_prev < b.peak
                yield seed, when, a, b
        self.assertGreater(below, 20)

    def test_a_wrong_price(self):
        def typed(rng, row):
            return {"filled_price": round(row["filled_price"] * rng.choice([0.1, 0.5, 2, 10]), 2)}

        for seed, when, a, b in self.cases(typed):
            with self.subTest(seed=seed, when=when):
                self.same_money(a, b)
                self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_a_wrong_quantity(self):
        def typed(rng, row):
            return {"filled_qty": max(1, int(row["filled_qty"] * rng.choice([0.1, 0.5, 2, 10])))}

        for seed, when, a, b in self.cases(typed):
            with self.subTest(seed=seed, when=when):
                self.same_money(a, b)
                self.assertGreaterEqual(a.peak, b.peak - 1e-6)

    def test_a_quantity_typed_too_large_leaves_nothing_behind(self):
        for seed, when, a, b in self.cases(lambda rng, row: {"filled_qty": row["filled_qty"] * 10}):
            with self.subTest(seed=seed, when=when):
                self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_a_total_taken_back_leaves_no_trace(self):
        """10, then 100 (kept as it could be a later part), then 10 again: the peak of the 100 goes too."""
        prices = [{"AAA": c} for c in (100, 100, 60, 60, 60, 60)]
        row = answer("AAA", "BUY", 1, 10, 100.0)
        a = self.play(prices, {1: [row], 3: [dict(row, filled_qty=100)], 5: [row]})
        b = self.play(prices, {1: [row]})
        self.same_money(a, b)
        self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_a_smaller_total_after_a_larger_one_drops_the_kept_peak(self):
        prices = [{"AAA": c} for c in (100, 100, 150, 150, 150, 150)]
        row = answer("AAA", "BUY", 1, 100, 100.0)
        a = self.play(prices, {1: [row], 3: [dict(row, filled_qty=110, filled_price=160.0)], 5: [dict(row, filled_qty=50)]})
        b = self.play(prices, {1: [dict(row, filled_qty=50)]})
        self.same_money(a, b)
        self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_a_correction_after_a_resume_keeps_the_peak_of_the_resume(self):
        prices = [{"AAA": 100.0}, {"AAA": 100.0}, {"AAA": 60.0}, {"AAA": 60.0}]
        row = answer("AAA", "BUY", 1, 500, 100.0)
        book = self.play(prices[:3], {1: [row]})
        self.assertTrue(book.halted)
        book.restart_peak()
        restarted = book.peak
        self.step(book, 3, prices[3], [dict(row, filled_price=100.5)])
        self.assertAlmostEqual(book.peak, restarted - 500 * 0.5 * (1 + FEE), 6)

    def test_two_corrections_in_a_row(self):
        for seed in range(60):
            rng = random.Random(seed)
            prices = walk(rng, 10)
            right = answer("AAA", "BUY", 1, 100, prices[1]["AAA"])
            for kind, wrong in [("price", [{"filled_price": 10.0}, {"filled_price": 900.0}]),
                                ("quantity", [{"filled_qty": 1000}, {"filled_qty": 10}])]:
                with self.subTest(seed=seed, kind=kind):
                    a, b = self.both(prices, right, wrong, [3, 6])
                    self.same_money(a, b)
                    self.assertGreaterEqual(a.peak, b.peak - 1e-6)
                    if kind == "price":
                        self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_a_real_new_high_between_the_mistake_and_the_correction(self):
        prices = [{"AAA": c, "BBB": 50.0} for c in (100, 100, 100, 160, 120, 110)]
        right = answer("AAA", "BUY", 1, 100, 100.0)
        for wrong in ({"filled_price": 10.0}, {"filled_qty": 10}, {"filled_qty": 900}):
            with self.subTest(**wrong):
                a, b = self.both(prices, right, [wrong], [5])
                self.assertAlmostEqual(b.peak, 100000 - 100 * 100 * (1 + FEE) + 16000)
                self.assertGreaterEqual(a.peak, b.peak - 1e-6)
                if "filled_price" in wrong:
                    self.assertAlmostEqual(a.peak, b.peak, 6)

    def test_later_answers_are_counted_again_after_a_correction(self):
        """The wrong price left too much cash, so a later buy needed no added money. In the right book it does."""
        prices = [{"AAA": 100.0, "BBB": 50.0}] * 6
        right = answer("AAA", "BUY", 1, 100, 100.0)
        extra = {2: [answer("BBB", "BUY", 2, 200, 50.0)]}
        a, b = self.both(prices, right, [{"filled_price": 10.0}], [4], extra=extra)
        self.same_money(a, b)
        self.assertAlmostEqual(a.peak, b.peak, 6)


if __name__ == "__main__":
    unittest.main()
