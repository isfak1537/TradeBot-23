"""Task L9, part A: crypto prices from Binance public data, fractions of a coin, and days counted in UTC.
All candles and prices here are invented; nothing uses the network."""
import contextlib
import io
import json
import os
import random
import re
import shutil
import tempfile
import threading
import unittest
import zlib
from datetime import date, datetime, timedelta, timezone

import httpx
import numpy as np
import pandas as pd

import test_core as tc
import test_signals as ts
import testdb
from core import backtest, broker, config, daily, gate, holdings, news, notify, quantity, records, signals, watchdog
from core import strategy as strat
from core.book import Book, buy_qty, price_text
from plugins import crypto

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FEE = 0.001
UTC = timezone.utc


def utc(day, clock="00:10"):
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=UTC)


def quiet(fn, *args, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        return fn(*args, **kw), out.getvalue()


def ms(day):
    return int(utc(day, "00:00").timestamp() * 1000)


def candle(day, price=100.0):
    """One daily candle as the klines endpoint gives it: twelve fields, numbers as text."""
    return [ms(day), str(price), str(price + 2), str(price - 2), str(price + 1), "500", ms(day) + 86_400_000 - 1,
            "50000", 10, "1", "1", "0"]


def days(first, n):
    return [(date.fromisoformat(first) + timedelta(days=i)).isoformat() for i in range(n)]


class Exchange:
    """Answers like the klines endpoint, from invented candles. status: {symbol: HTTP status of an error}."""

    def __init__(self, candles, status=None):
        self.candles, self.status, self.seen = candles, status or {}, []

    def __call__(self, request):
        self.seen.append(request)
        q = request.url.params
        if q["symbol"] in self.status:
            return httpx.Response(self.status[q["symbol"]], json={"msg": "invented"})
        rows = [c for c in self.candles.get(q["symbol"], [])
                if int(q["startTime"]) <= c[0] <= int(q["endTime"])]
        return httpx.Response(200, json=rows[:int(q["limit"])])


class TestPlugin(tc.Base):
    def plugin(self, exchange, now="2026-12-15"):
        p = crypto.PLUGIN(config.market("binance"))
        p.transport = httpx.MockTransport(exchange)
        p.clock = lambda: utc(now)
        return p

    def test_only_the_public_market_data_host_and_no_key(self):
        ex = Exchange({"BTCUSDT": [candle(d) for d in days("2026-12-10", 5)]})
        self.plugin(ex).load_history("2026-12-01", "2026-12-15", symbols=["BTCUSDT"])
        request, = ex.seen
        self.assertEqual((request.method, request.url.scheme, request.url.host, request.url.path),
                         ("GET", "https", "data-api.binance.vision", "/api/v3/klines"))
        self.assertEqual((request.url.params["interval"], request.url.params["limit"]), ("1d", "1000"))
        self.assertNotIn("x-mbx-apikey", request.headers)
        self.assertNotIn("authorization", request.headers)

    def test_a_candle_is_dated_in_utc_and_the_unfinished_one_is_dropped(self):
        ex = Exchange({"BTCUSDT": [candle(d, 100 + i) for i, d in enumerate(days("2026-12-13", 3))]})
        df = self.plugin(ex, now="2026-12-15").load_history("2026-12-13", "2026-12-15", symbols=["BTCUSDT"])["BTCUSDT"]
        self.assertEqual(list(df["date"]), ["2026-12-13", "2026-12-14"])
        self.assertEqual(df.iloc[0].to_dict(), {"date": "2026-12-13", "open": 100.0, "high": 102.0, "low": 98.0,
                                                "close": 101.0, "volume": 500})

    def test_a_candle_closing_this_very_moment_is_still_open(self):
        ex = Exchange({"BTCUSDT": [candle("2026-12-13"), candle("2026-12-14")]})
        p = self.plugin(ex)
        p.clock = lambda: datetime.fromtimestamp((ms("2026-12-15") - 1) / 1000, UTC)
        self.assertEqual(list(p.load_history("2026-12-13", "2026-12-15", symbols=["BTCUSDT"])["BTCUSDT"]["date"]),
                         ["2026-12-13"])

    def test_a_long_history_comes_in_pages(self):
        wanted = days("2024-01-01", 1500)
        ex = Exchange({"BTCUSDT": [candle(d) for d in wanted]})
        df = self.plugin(ex, now="2028-06-01").load_history("2024-01-01", "2028-05-31", symbols=["BTCUSDT"])["BTCUSDT"]
        self.assertEqual(list(df["date"]), wanted)
        self.assertEqual(len(ex.seen), 2)

    def test_one_bad_symbol_is_skipped(self):
        ex = Exchange({"ETHUSDT": [candle("2026-12-14")]}, status={"BTCUSDT": 400})
        data, out = quiet(self.plugin(ex).load_history, "2026-12-14", "2026-12-15", symbols=["BTCUSDT", "ETHUSDT"])
        self.assertEqual(list(data), ["ETHUSDT"])
        self.assertIn("BTCUSDT: failed", out)

    def test_a_refusal_of_the_whole_client_stops_the_load(self):
        for status in (403, 418, 429, 451):
            ex = Exchange({}, status={"BTCUSDT": status})
            with self.assertRaises(crypto.Refused) as stop:
                quiet(self.plugin(ex).load_history, "2026-12-14", "2026-12-15", symbols=["BTCUSDT", "ETHUSDT"])
            self.assertIn(str(status), str(stop.exception))
            self.assertEqual(len(ex.seen), 1, status)

    def test_no_alert_mode_no_broker_and_no_live(self):
        cfg = config.market("binance")
        p = crypto.PLUGIN(cfg)
        self.assertFalse(p.supports_alert)
        self.assertIsInstance(p.broker(), broker.NotConnected)
        self.assertFalse(p.live_ready()[0])

    def test_today_is_the_utc_day_and_the_day_before_counts(self):
        p = crypto.PLUGIN(config.market("binance"))
        dhaka_morning = datetime.fromisoformat("2026-12-15T05:00+06:00")  # still the 14th in UTC
        self.assertEqual(p.today(dhaka_morning), "2026-12-14")
        self.assertEqual(p.counted_day("2026-12-15"), "2026-12-14")


class TestNoBinanceAccount(unittest.TestCase):
    def test_no_account_address_order_path_or_key_anywhere_in_the_code(self):
        banned = re.compile(r"api\d?\.binance\.com|api-gcp|testnet\.binance|demo-api|/api/v3/(order|account|userDataStream)"
                            r"|/sapi/|X-MBX-APIKEY|BINANCE_\w*(KEY|SECRET)", re.IGNORECASE)
        found = []
        for folder, subfolders, files in os.walk(ROOT):
            subfolders[:] = [f for f in subfolders if f not in (".git", ".venv", "tests", "docs", "__pycache__")]
            for name in files:
                if name.endswith((".py", ".json", ".sql", ".example", ".txt")) or name == "crontab":
                    with open(os.path.join(folder, name), encoding="utf-8", errors="ignore") as f:
                        if banned.search(f.read()):
                            found.append(name)
        self.assertEqual(found, [])


class TestSettings(tc.Base):
    def test_binance_is_off_and_has_the_agreed_money_and_fee(self):
        cfg = config.market("binance")
        self.assertEqual({k: cfg[k] for k in ("mode", "currency", "start_cash", "fee", "slot", "max_positions",
                                              "kill_drawdown", "daily_loss_limit", "universe_size", "qty_decimals",
                                              "min_order")},
                         {"mode": "off", "currency": "USD", "start_cash": 10000, "fee": 0.001, "slot": 0.10,
                          "max_positions": 5, "kill_drawdown": 0.20, "daily_loss_limit": 0.05, "universe_size": 10,
                          "qty_decimals": 6, "min_order": 10})

    def test_the_candidate_coins(self):
        symbols = crypto.PLUGIN(config.market("binance")).symbols()
        self.assertEqual(len(symbols), 20)
        self.assertEqual(len(set(symbols)), 20)
        for s in symbols:
            self.assertRegex(s, r"^[A-Z]+USDT$")
            self.assertNotRegex(s, r"^(USDC|FDUSD|TUSD|DAI|USDP|BUSD|EUR)USDT$|(UP|DOWN|BULL|BEAR)USDT$")

    def test_crypto_news_sites(self):
        with open(os.path.join(ROOT, "config", "news.json"), encoding="utf-8") as f:
            domains = json.load(f)["allowed_domains"]
        self.assertEqual(domains["binance"], ["binance.com", "sec.gov", "cftc.gov", "coindesk.com", "theblock.co",
                                              "reuters.com", "apnews.com"])

    def test_the_crontab_runs_binance_every_day_in_dhaka_time(self):
        with open(os.path.join(ROOT, "deploy", "crontab"), encoding="utf-8") as f:
            lines = [l.split(None, 5) for l in f if "binance" in l and not l.startswith("#")]
        found = {re.search(r"run\.py (\w+) binance", l[5]).group(1): l[:5] for l in lines}
        self.assertEqual(found, {"daily": ["10", "6", "*", "*", "*"], "watchdog": ["40", "6", "*", "*", "*"]})


class TestQuantity(unittest.TestCase):
    def test_always_down(self):
        self.assertEqual(quantity.down(0.1234569, 6), 0.123456)
        self.assertEqual(quantity.down(2.9999999999999996, 6), 2.999999)
        self.assertEqual(quantity.down(5e-7, 6), 0)
        self.assertIs(type(quantity.down(2.0, 6)), int)

    def test_sums_are_exact(self):
        self.assertEqual(quantity.add(0.1, 0.2), 0.3)
        self.assertEqual(quantity.sub(0.3, 0.1), 0.2)
        total = 0
        for _ in range(1000):
            total = quantity.add(total, 0.000001)
        self.assertEqual(total, 0.001)
        for _ in range(1000):
            total = quantity.sub(total, 0.000001)
        self.assertEqual(total, 0)
        self.assertEqual((quantity.add(2, 3), type(quantity.add(2, 3))), (5, int))

    def test_text_never_uses_an_exponent(self):
        self.assertEqual([quantity.text(q) for q in (0.000001, 1234.567891, 7)], ["0.000001", "1234.567891", "7"])

    def test_numpy_numbers_in_every_function(self):
        # Prices come from pandas, so the cash of a book is a numpy number after a sale.
        for number in (np.float64, np.float32):
            self.assertEqual(quantity.add(number(0.5), 0.25), 0.75)
            self.assertEqual(quantity.add(0.25, number(0.5)), 0.75)
            self.assertEqual(quantity.sub(number(0.75), number(0.5)), 0.25)
            self.assertEqual(quantity.down(number(2.5), 6), 2.5)
            self.assertEqual(quantity.text(number(0.000001))[:8], "0.000001" if number is np.float64 else "0.000000")
        self.assertEqual(quantity.down(np.float64(0.1234569), 6), 0.123456)
        for found in (quantity.add(np.int64(2), np.int64(3)), quantity.sub(np.int64(8), 3), quantity.down(np.int64(5), 6)):
            self.assertEqual((found, type(found)), (5, int))
        self.assertEqual(quantity.text(np.int64(7)), "7")
        self.assertNotIn("e", quantity.text(np.float32(0.000001)))

    def test_cheap_coins_show_their_price(self):
        cfg = {"qty_decimals": 6}
        self.assertEqual([price_text(cfg, p) for p in (0.1234, 0.00001234, 0.1, 61234.5)],
                         ["0.1234", "0.00001234", "0.10", "61234.50"])
        self.assertEqual(price_text({}, 0.1234), "0.12")


class Coins(tc.Base):
    def setUp(self):
        super().setUp()
        self.cfg = config.market("binance")
        self.plugin = crypto.PLUGIN(self.cfg)

    def bars(self, price, sym="BTCUSDT"):
        return {sym: {"date": "x", "open": price, "high": price, "low": price, "close": price}}

    def step(self, book, d, price, strategy, sym="BTCUSDT"):
        frames = {sym: pd.DataFrame({"date": [d]}).set_index("date")}
        return book.step(d, self.bars(price, sym), frames, [sym], strategy)


class TestSimulatedFill(Coins):
    def test_a_fraction_is_bought_down_and_sold_to_exactly_nothing(self):
        book, script = Book(self.cfg, self.plugin), tc.Script()
        self.step(book, "2026-12-14", 61234.57, script)
        fills, _, events = self.step(book, "2026-12-15", 61234.57, script)
        qty = fills[0]["qty"]
        self.assertEqual(qty, quantity.down(1000 / (61234.57 * (1 + FEE)), 6))
        self.assertLessEqual(qty * 61234.57 * (1 + FEE), 1000)
        self.assertIn(f"Bought BTCUSDT: {quantity.text(qty)} @ 61234.57", events)
        script.buy, script.sell = False, True
        self.step(book, "2026-12-16", 61000.0, script)
        fills, trades, _ = self.step(book, "2026-12-17", 61000.0, script)
        self.assertEqual((fills[0]["qty"], book.positions), (qty, {}))
        self.assertEqual(len(trades), 1)

    def test_cash_never_goes_below_zero(self):
        rng = random.Random(1)
        cfg = dict(self.cfg, slot=1.0)  # every buy takes all the cash
        for _ in range(500):
            cash, price = rng.uniform(11, 1e6), rng.choice([rng.uniform(1e-5, 1), rng.uniform(1, 1e5)])
            book = Book(cfg, self.plugin, {"cash": cash, "equity": cash, "peak": cash})
            script = tc.Script()
            self.step(book, "2026-12-14", price, script)
            self.step(book, "2026-12-15", price, script)
            self.assertGreaterEqual(book.cash, 0, (cash, price))

    def test_a_buy_under_the_minimum_order_does_not_fill(self):
        book = Book(self.cfg, self.plugin, {"cash": 9.0, "equity": 1000.0, "peak": 1000.0})
        script = tc.Script()
        cfg = dict(self.cfg, kill_drawdown=1.0, daily_loss_limit=1.0)
        book.cfg = cfg
        self.step(book, "2026-12-14", 100.0, script)
        fills, _, _ = self.step(book, "2026-12-15", 100.0, script)
        self.assertEqual((fills, book.positions, book.cash), ([], {}, 9.0))


class TestLargeQuantities(unittest.TestCase):
    """A cheap coin and a large book give quantities so large that 0.000001 no longer changes the float."""

    def test_from_a_millionth_to_a_million_million(self):
        cfg = {"fee": FEE, "qty_decimals": 6, "min_order": 0}
        rng = random.Random(2)
        cases = []
        for power in range(-6, 13):
            for _ in range(300):
                wanted = 10.0 ** power * rng.uniform(1, 9.99 if power < 12 else 1)
                price = 10.0 ** rng.uniform(-7, 3)
                cases.append((wanted * price * (1 + FEE), price, wanted))
        found = []
        work = threading.Thread(target=lambda: found.extend(buy_qty(cfg, b, p) for b, p, _ in cases), daemon=True)
        work.start()
        work.join(30)
        self.assertFalse(work.is_alive(), f"buy_qty did not end, at case {len(found)}: {cases[len(found):][:1]}")
        for (budget, price, wanted), qty in zip(cases, found):
            self.assertLessEqual(qty * price * (1 + FEE), budget, (budget, price))
            self.assertGreaterEqual(qty, wanted * (1 - 1e-12) - 2e-6, (budget, price))


class TestLowBalance(Coins):
    def rows(self, book, orders, mode="paper", low=()):
        return signals.rows(self.cfg, book, mode, "2026-12-14", orders, list(low), utc("2026-12-15"))

    def book(self, cash, limit=None):
        state = {"cash": cash, "equity": 10000.0, "peak": 10000.0, "last_close": {"BTCUSDT": 61000.0}}
        return Book(self.cfg, self.plugin, state, limit=limit)

    def test_one_share_cost_is_the_minimum_order_with_the_fee(self):
        row, = self.rows(self.book(10000.0), [{"sym": "BTCUSDT", "side": "BUY", "why": "rule"}])
        self.assertEqual((row["one_share_cost"], row["low_balance"], row["available"]), (10.01, False, 1000.0))
        self.assertEqual(row["suggested_qty"], quantity.down(1000 / (61000 * (1 + FEE)), 6))
        self.assertEqual(row["trade_date"], "2026-12-15")

    def test_low_balance_means_the_minimum_order_is_not_covered(self):
        for cash, low in [(10.02, False), (10.0, True), (0.0, True)]:
            row, = self.rows(self.book(cash), [{"sym": "BTCUSDT", "side": "BUY", "why": "rule"}])
            self.assertEqual(row["low_balance"], low, cash)
            self.assertEqual(row["suggested_qty"] == 0, low, cash)

    def test_the_real_book_suggests_a_buy_it_cannot_cover(self):
        self.cfg = self.plugin.cfg = dict(self.cfg, slot=1.0, kill_drawdown=1.0, daily_loss_limit=1.0)  # one buy may take all the cash
        for cash, short in [(10.0, True), (10.02, False)]:
            book = self.book(cash, limit=10000.0)
            self.step(book, "2026-12-14", 61000.0, tc.Script())
            self.assertEqual(bool(book.low_balance), short, cash)
            self.assertEqual(bool(book.pending), not short, cash)


class TestAnswers(Coins):
    """The client's answers with fractions: corrections, take-backs and many small fills."""

    def book(self, cash=10000.0):
        state = {"cash": cash, "equity": cash, "peak": cash, "last_close": {"BTCUSDT": 100.0}, "last_date": "2026-12-14"}
        return Book(self.cfg, self.plugin, state, confirm=True)

    def row(self, signal_id, side, qty, price=100.0, state="filled"):
        return {"id": signal_id, "symbol": "BTCUSDT", "side": side, "trade_date": "2026-12-15", "state": state,
                "filled_qty": qty, "filled_price": price}

    def test_small_buys_and_one_sale_of_the_total_leave_nothing(self):
        book = self.book()
        book.take([self.row("a", "BUY", 0.1), self.row("b", "BUY", 0.2)])
        self.assertEqual(book.positions["BTCUSDT"]["qty"], 0.3)
        book.take([self.row("c", "SELL", 0.3)])
        self.assertEqual(book.positions, {})

    def test_many_small_fills_sold_in_small_parts(self):
        book = self.book()
        book.take([self.row(f"b{i:03d}", "BUY", (i + 1) / 1_000_000) for i in range(200)])
        self.assertEqual(book.positions["BTCUSDT"]["qty"], 0.0201)
        book.take([self.row(f"s{i:03d}", "SELL", (200 - i) / 1_000_000) for i in range(200)])
        self.assertEqual(book.positions, {})
        self.assertGreaterEqual(book.cash, 0)
        self.assertEqual(book.state()["applied"]["b002"], 0.000003)

    def test_a_correction_and_a_take_back(self):
        book = self.book()
        book.take([self.row("a", "BUY", 0.3), self.row("b", "BUY", 0.6)])
        book.take([self.row("a", "BUY", 0.1), self.row("b", "BUY", 0.6)])
        self.assertEqual(book.positions["BTCUSDT"]["qty"], 0.7)
        book.take([self.row("b", "BUY", 0, state="skipped")])
        self.assertEqual(book.positions["BTCUSDT"]["qty"], 0.1)
        book.take([self.row("a", "BUY", 0, state="skipped")])
        self.assertEqual((book.positions, book.cash), ({}, 10000.0))

    def test_more_decimals_are_cut_off_never_rounded_up(self):
        book = self.book()
        book.take([self.row("a", "BUY", 0.1234569)])
        self.assertEqual(book.positions["BTCUSDT"]["qty"], 0.123456)
        changed, refused, _ = book.take([self.row("a", "BUY", 0.1234569)])
        self.assertEqual((changed, refused), ([], []))
        book.take([self.row("s", "SELL", 0.1234567)])  # all of it, as the client's broker writes it
        self.assertEqual(book.positions, {})

    def test_less_than_the_smallest_step_is_refused(self):
        book = self.book()
        _, refused, _ = book.take([self.row("a", "BUY", 4e-7)])
        self.assertEqual((len(refused), book.positions), (1, {}))

    def test_a_refused_sale_writes_the_quantity_without_an_exponent(self):
        book = self.book()
        _, refused, _ = book.take([self.row("s", "SELL", 0.000001)])
        self.assertEqual([why for _, why in refused], ["sell of 0.000001 BTCUSDT, but the book holds 0"])

    def test_a_dear_buy_leaves_no_negative_cash(self):
        book = self.book(cash=5.0)
        book.take([self.row("a", "BUY", 0.333333, 30.07)])
        self.assertEqual(book.cash, 0)

    def test_whole_share_markets_still_refuse_a_fraction(self):
        cfg = config.market("dse")
        book = Book(cfg, None, confirm=True)
        _, refused, _ = book.take([self.row("a", "BUY", 1.5)])
        self.assertEqual([why for _, why in refused], ["1.5 is not a whole number of shares"])


def coin_frame(sym, end):
    rng = np.random.default_rng(zlib.crc32(sym.encode()))
    d = pd.date_range("2026-01-01", "2026-12-31")
    c = 100 * np.exp(np.cumsum(rng.normal(0, 0.01, len(d))))
    df = pd.DataFrame({"date": d.strftime("%Y-%m-%d"), "open": c, "high": c * 1.01, "low": c * 0.99, "close": c,
                       "volume": rng.integers(1000, 100000, len(d))})
    return df[df["date"] < end].reset_index(drop=True)  # the day of `end` is not finished


class FakeCoins(crypto.Crypto):
    def load_history(self, start, end, symbols=None, use_cache=True):
        return {s: coin_frame(s, end) for s in (symbols if symbols is not None else self.symbols())}


class TestDaily(tc.DBBase):
    def setUp(self):
        super().setUp()
        self.cfg = dict(config.market("binance"), mode="paper")
        self.plugin = FakeCoins(self.cfg)
        self.script = tc.Script()
        self.universe = self.plugin.symbols()[:10]
        os.makedirs(os.path.join(self.tmp, "records", "binance"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "binance", "universe.json"), "w", encoding="utf-8") as f:
            json.dump(self.universe, f)

    def run_day(self, today):
        text, _ = quiet(daily.run, self.cfg, {}, self.plugin, self.script, self.h, self.rec, today=today,
                        now=utc(today))
        return text

    def test_a_paper_day_with_fractions(self):
        first = self.run_day("2026-12-15")
        self.assertIn("Prices of 2026-12-14", first)
        self.assertIn("Paper day 1 of 20", first)
        rows = [r for r in self.rec.signals("binance") if r["state"] == "waiting"]
        self.assertEqual(len(rows), 5)
        self.assertEqual({(r["trade_date"], r["one_share_cost"], r["currency"]) for r in rows},
                         {("2026-12-15", 10.01, "USD")})
        second = self.run_day("2026-12-16")
        self.assertIn("Paper day 2 of 20", second)
        orders = self.rec.orders("binance")
        self.assertEqual(len(orders), 5)
        held = self.rec.get_state("binance")["positions"]
        for when, sym, side, qty, price, mode, _ in orders:
            self.assertEqual((when, side, mode, qty), ("2026-12-15", "BUY", "paper", held[sym]["qty"]))
            self.assertNotEqual(qty, int(qty))
            self.assertEqual(qty, quantity.down(qty, 6))
            self.assertIn(f"  {sym}: {quantity.text(qty)} @ ", second)
        filled = [r for r in self.rec.signals("binance") if r["state"] == "filled"]
        self.assertEqual({r["symbol"]: r["filled_qty"] for r in filled}, {s: p["qty"] for s, p in held.items()})
        self.assertGreaterEqual(self.rec.get_state("binance")["cash"], 0)

    def test_old_prices_do_not_count(self):
        self.plugin.load_history = lambda start, end, symbols=None, use_cache=True: {
            s: coin_frame(s, "2026-12-14") for s in symbols}
        self.assertIn("Not counted as a paper day: prices are of 2026-12-13", self.run_day("2026-12-15"))
        self.assertEqual(gate.paper_days(self.cfg, self.rec, self.h), 0)

    def test_a_rehearsal_with_a_fraction_answer(self):
        self.cfg["paper_confirm"] = True
        self.run_day("2026-12-15")
        row = sorted((r for r in self.rec.signals("binance") if r["state"] == "waiting"), key=lambda r: r["id"])[0]
        self.rec.set_signal(row["id"], "filled", 0.25, 100.0)
        self.assertEqual(holdings.view(self.cfg, self.rec)["positions"][row["symbol"]]["qty"], 0.25)
        report = self.run_day("2026-12-16")
        self.assertIn(f"BUY {row['symbol']}: 0.25 @ 100.00", report)
        self.assertEqual([o[3] for o in self.rec.orders("binance")], [0.25])

    def test_the_backtest_writes_the_universe_the_daily_run_needs(self):
        summary, _ = quiet(backtest.run, self.cfg, self.plugin, self.script, self.h, self.rec)
        self.assertEqual(len(summary["universe"]), 10)
        self.assertTrue(set(summary["universe"]) <= set(self.plugin.symbols()))

    def test_a_full_backtest_with_buys_and_sales(self):
        st = strat.load("sma_20_50")
        summary, _ = quiet(backtest.run, self.cfg, self.plugin, st, self.h, self.rec)
        self.assertGreater(summary["whole"]["trades"], 10)

    def test_a_sale_and_a_buy_fill_in_the_same_step(self):
        # No cash before the sale, and a slot (10% of 100,000) above the sale money: the buy is paid with all of it,
        # and that money comes from a pandas price.
        self.rec.put_state("binance", {
            "cash": 0.0, "equity": 100000.0, "peak": 100000.0, "k": 3, "last_date": "2026-12-13",
            "positions": {"BTCUSDT": {"qty": 5.0, "px": 100.0, "d": "2026-12-01", "k": 0}},
            "pending": [{"sym": "BTCUSDT", "side": "SELL", "why": "r"}, {"sym": "ETHUSDT", "side": "BUY", "why": "r"}],
            "last_close": {"BTCUSDT": 100.0}})
        self.script.buy = False
        report = self.run_day("2026-12-15")
        self.assertIn("Sold BTCUSDT: 5.0 @ ", report)
        self.assertIn("Bought ETHUSDT: ", report)
        self.assertEqual(list(self.rec.get_state("binance")["positions"]), ["ETHUSDT"])
        self.assertGreaterEqual(self.rec.get_state("binance")["cash"], 0)

    def test_alert_is_not_possible(self):
        self.rec.set_capital_limit("binance", 5000)
        cfg = dict(self.cfg, mode="alert")
        mode, fails = gate.resolve_mode(cfg, {}, self.rec, "sma_20_50", self.h, self.plugin)
        self.assertEqual((mode, fails), ("paper", [("alert mode", False, "this market has no alert mode")]))


class TestOrdersColumn(tc.Base):
    def fill(self, **more):
        return dict({"date": "2026-12-15", "symbol": "BTCUSDT", "side": "BUY", "qty": 0.000123, "price": 100.0,
                     "reason": "r"}, **more)

    def test_fractions_are_saved_and_whole_numbers_stay_whole(self):
        rec = testdb.fresh()
        self.addCleanup(rec.close)
        rec.add_order("binance", "paper", self.fill())
        rec.add_order("binance", "paper", self.fill(symbol="ETHUSDT", qty=7))
        rec.put_fill("one", "binance", "paper", self.fill(symbol="XRPUSDT", qty=1.5))
        found = {o[1]: o[3] for o in rec.orders("binance")}
        self.assertEqual(found, {"BTCUSDT": 0.000123, "ETHUSDT": 7, "XRPUSDT": 1.5})
        self.assertIs(type(found["ETHUSDT"]), int)

    def test_the_migration_keeps_the_rows_of_an_older_database(self):
        testdb.need()
        testdb.reset()
        old = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, old)
        for _, file in records.migration_files()[:3]:
            shutil.copy(file, old)
        owner = testdb.as_user("tradebot_owner")
        records.migrate(owner, directory=old)
        with testdb.connect(testdb.URL) as c:
            c.execute("INSERT INTO tradebot.orders (key, market, date, symbol, side, qty, price, mode, reason) VALUES "
                      "('k', 'dse', '2026-12-15', 'AAA', 'BUY', 10, 50, 'paper', 'r')")
        self.assertEqual(records.migrate(owner), [4, 5, 6, 7])
        rec = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(rec.close)
        self.assertEqual(rec.orders("dse"), [("2026-12-15", "AAA", "BUY", 10, 50.0, "paper", "r")])
        self.assertEqual(str(rec.db.execute("SELECT qty FROM orders").fetchone()[0]), "10")


class TestWatchdogDay(tc.DBBase):
    def run_row(self, when):
        with testdb.connect(testdb.URL) as c:
            c.execute("INSERT INTO tradebot.runs (command, market, started, finished, ok) VALUES ('daily','binance',%s,%s,true)",
                      (when, when))

    def watch(self, when):
        quiet(watchdog.check, dict(config.market("binance"), mode="paper"), self.rec, when)
        return len([m for m in self.rec.messages("binance") if m["kind"] == "run_failed"])

    def test_the_run_of_the_utc_day_counts(self):
        self.run_row(datetime.fromisoformat("2026-12-19T06:10+06:00"))  # 00:10 UTC on Saturday
        self.assertEqual(self.watch(datetime.fromisoformat("2026-12-19T06:40+06:00")), 0)
        self.assertEqual(self.watch(datetime.fromisoformat("2026-12-20T05:50+06:00")), 0)  # still the 19th in UTC
        self.assertEqual(self.watch(datetime.fromisoformat("2026-12-20T06:40+06:00")), 1)

    def test_a_run_of_the_utc_day_before_does_not_count(self):
        self.run_row(datetime.fromisoformat("2026-12-19T05:50+06:00"))  # Friday in UTC, Saturday in Dhaka
        self.assertEqual(self.watch(datetime.fromisoformat("2026-12-19T06:40+06:00")), 1)


if __name__ == "__main__":
    unittest.main()
