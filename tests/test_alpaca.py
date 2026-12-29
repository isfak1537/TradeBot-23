"""Task L9, part C: US shares on Alpaca paper. A fake Alpaca answers in the shapes of the official documentation;
every price and order here is invented. Nothing uses the network or a real key."""
import contextlib
import io
import json
import os
import re
import unittest
import zlib
from datetime import date, datetime, timedelta, timezone
from unittest import mock
from zoneinfo import ZoneInfo

import httpx
import numpy as np
import pandas as pd

import test_core as tc
from core import backtest, config, daily, executor, news, signals
from core import broker as br
from plugins import alpaca_check, alpaca_paper, global_stocks
import run

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NY = ZoneInfo("America/New_York")
UTC = timezone.utc
KEY, SECRET = "PKINVENTEDKEY123", "inventedSecret456"
KEYS = {"ALPACA_PAPER_KEY_ID": KEY, "ALPACA_PAPER_SECRET": SECRET}
HOLIDAYS, EARLY = {"2026-12-25", "2027-01-01", "2026-07-03"}, {"2026-12-24": "13:00"}


def ny(day, clock):
    return datetime.fromisoformat(f"{day}T{clock}").replace(tzinfo=NY)


def sessions(start, end):
    day, out = date.fromisoformat(start), []
    while day <= date.fromisoformat(end):
        d = day.isoformat()
        if day.weekday() < 5 and d not in HOLIDAYS:
            out.append({"date": d, "open": "09:30", "close": EARLY.get(d, "16:00"), "settlement_date": d})
        day += timedelta(days=1)
    return out


def prices(symbol):
    """Invented daily bars as pandas and numpy numbers, one row per weekday."""
    rng = np.random.default_rng(zlib.crc32(symbol.encode()))
    days = [s["date"] for s in sessions("2024-01-01", "2027-03-01")]
    close = 100 * np.exp(np.cumsum(rng.normal(0.0004, 0.018, len(days))))
    return pd.DataFrame({"date": days, "o": close.round(2), "h": (close * 1.01).round(2), "l": (close * 0.99).round(2),
                         "c": close.round(2), "v": rng.integers(100000, 900000, len(days))})


class FakeAlpaca:
    """The endpoints the bot uses, over httpx.MockTransport."""

    def __init__(self):
        self.seen, self.orders, self.posts, self.positions = [], {}, [], {}
        self.account = {"cash": "100000", "non_marginable_buying_power": "100000", "buying_power": "200000"}
        self.settings = {"no_shorting": False, "max_margin_multiplier": "4"}
        self.fail = {}      # (method, path) -> [status, ...] answered first
        self.frames = {}
        self.refuse_post = None
        self.ignore_end = False  # send bars after `end`, as a day that is still running
        self.frozen = False  # a PATCH is answered 200 and changes nothing
        self.transport = httpx.MockTransport(self.handle)

    def bars(self, symbol):
        if symbol not in self.frames:
            self.frames[symbol] = prices(symbol)
        return self.frames[symbol]

    def reply(self, status, body=None):
        return httpx.Response(status, json=body) if body is not None else httpx.Response(status)

    def handle(self, request):
        self.seen.append(request)
        path, method, q = request.url.path, request.method, request.url.params
        if self.fail.get((method, path)):
            return self.reply(self.fail[method, path].pop(0), {"message": "SECRET BODY " + SECRET})
        if request.url.host == "data.alpaca.markets":
            return self.data(q)
        if path == "/v2/calendar":
            return self.reply(200, sessions(q["start"], q["end"]))
        if path == "/v2/account":
            return self.reply(200, self.account)
        if path == "/v2/account/configurations":
            if method == "PATCH" and not self.frozen:
                self.settings.update(json.loads(request.content))
            return self.reply(200, self.settings)
        if path == "/v2/positions":
            return self.reply(200, [{"symbol": s, "qty": str(abs(n)), "side": "long" if n > 0 else "short"}
                                    for s, n in self.positions.items() if n])
        if path == "/v2/orders:by_client_order_id":
            order = self.orders.get(q["client_order_id"])
            return self.reply(200, order) if order else self.reply(404, {"message": "order not found"})
        if path == "/v2/orders" and method == "POST":
            body = json.loads(request.content)
            self.posts.append(body)
            if self.refuse_post:
                return self.reply(self.refuse_post, {"message": "SECRET BODY " + SECRET})
            if body["client_order_id"] in self.orders:
                return self.reply(422, {"message": "client_order_id must be unique"})
            order = dict(body, id=f"alpaca-{len(self.orders) + 1}", status="accepted", filled_qty="0", filled_avg_price=None)
            self.orders[body["client_order_id"]] = order
            return self.reply(200, order)
        if path.startswith("/v2/orders/") and method == "DELETE":
            order = next((o for o in self.orders.values() if o["id"] == path.rsplit("/", 1)[1]), None)
            if order is None:
                return self.reply(404, {})
            if order["status"] in ("filled", "canceled", "expired", "rejected"):
                return self.reply(422, {})
            order["status"] = "canceled"
            return self.reply(204)
        return self.reply(404, {})

    def data(self, q):
        rows = []
        for symbol in q["symbols"].split(","):
            df = self.bars(symbol)
            end = "9999-12-31" if self.ignore_end else q["end"][:10]
            df = df[(df["date"] >= q["start"][:10]) & (df["date"] <= end)]
            for r in df.itertuples():
                stamp = ny(r.date, "00:00").astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
                rows.append((symbol, {"t": stamp, "o": float(r.o), "h": float(r.h), "l": float(r.l), "c": float(r.c),
                                      "v": int(r.v)}))
        start = int(q.get("page_token") or 0)
        size = min(int(q["limit"]), 7000)
        page = {}
        for symbol, bar in rows[start:start + size]:
            page.setdefault(symbol, []).append(bar)
        return self.reply(200, {"bars": page, "next_page_token": str(start + size) if start + size < len(rows) else None})

    def fill(self, client_order_id, total, price, status=None):
        o = self.orders[client_order_id]
        before = int(o["filled_qty"])
        sign = 1 if o["side"] == "buy" else -1
        self.positions[o["symbol"]] = self.positions.get(o["symbol"], 0) + sign * (total - before)
        o.update(filled_qty=str(total), filled_avg_price=str(price),
                 status=status or ("filled" if total >= int(o["qty"]) else "partially_filled"))


def broker(fake, sleeps=None):
    return alpaca_paper.AlpacaPaper(KEY, SECRET, transport=fake.transport,
                                    sleep=(sleeps.append if sleeps is not None else lambda s: None))


class TestAddress(unittest.TestCase):
    def test_no_other_trading_address_is_accepted(self):
        self.assertEqual(alpaca_paper.TRADING, "https://paper-api.alpaca.markets")
        for url in ("https://api.alpaca.markets", "http://paper-api.alpaca.markets", "https://paper-api.alpaca.markets.evil.com",
                    "https://broker-api.alpaca.markets", "https://data.alpaca.markets", ""):
            with self.assertRaises(ValueError, msg=url):
                alpaca_paper.AlpacaPaper(KEY, SECRET, url=url)

    def test_the_code_names_no_other_alpaca_address(self):
        found = set()
        for folder in ("core", "plugins"):
            for name in os.listdir(os.path.join(ROOT, folder)):
                if name.endswith(".py"):
                    with open(os.path.join(ROOT, folder, name), encoding="utf-8") as f:
                        found |= set(re.findall(r"https?://[\w.-]*alpaca\.markets", f.read()))
        self.assertEqual(found - {"https://docs.alpaca.markets"},
                         {"https://paper-api.alpaca.markets", "https://data.alpaca.markets"})


class TestAdapter(unittest.TestCase):
    def setUp(self):
        self.fake = FakeAlpaca()
        self.broker = broker(self.fake)

    def place(self, key="id-1", qty=5, price=101.0, side="BUY"):
        return self.broker.place_order(key, "AAPL", side, qty, price)

    def test_keys_go_in_the_two_headers_and_nowhere_else(self):
        self.place()
        for r in self.fake.seen:
            self.assertEqual((r.headers["APCA-API-KEY-ID"], r.headers["APCA-API-SECRET-KEY"]), (KEY, SECRET))
            self.assertNotIn(SECRET, str(r.url))
        self.assertTrue(self.broker.is_paper)

    def test_an_order_is_a_day_limit_order_with_our_id(self):
        status = self.place(price=101.5)
        self.assertEqual(self.fake.posts, [{"symbol": "AAPL", "qty": "5", "side": "buy", "type": "limit",
                                            "time_in_force": "day", "limit_price": "101.50", "client_order_id": "id-1"}])
        self.assertEqual((status.client_order_id, status.symbol, status.side, status.qty, status.state, status.filled_qty,
                          status.avg_price), ("id-1", "AAPL", "BUY", 5, "open", 0, None))
        self.place("id-2", price=0.505)
        self.assertEqual(self.fake.posts[-1]["limit_price"], "0.5050")

    def test_before_the_first_order_shorting_and_margin_are_switched_off(self):
        self.place()
        self.assertEqual(self.fake.settings, {"no_shorting": True, "max_margin_multiplier": "1"})
        order = [(r.method, r.url.path) for r in self.fake.seen]
        self.assertLess(order.index(("PATCH", "/v2/account/configurations")), order.index(("POST", "/v2/orders")))

    def test_nothing_is_sent_when_they_cannot_be_switched_off(self):
        self.fake.fail[("PATCH", "/v2/account/configurations")] = [403]
        with self.assertRaises(br.BrokerError):
            self.place()
        self.assertEqual(self.fake.posts, [])

    def test_nothing_is_sent_when_the_change_does_not_stick(self):
        self.fake.frozen = True
        with self.assertRaises(br.BrokerError):
            self.place()
        self.assertEqual(self.fake.posts, [])

    def test_a_repeated_id_is_looked_up_and_not_sent_again(self):
        self.place()
        self.fake.fill("id-1", 5, 100.0)
        self.assertEqual(self.place().state, "filled")
        self.assertEqual(len(self.fake.posts), 1)

    def test_only_whole_shares(self):
        for qty in (0, 0.5, 2.5):
            with self.assertRaises(br.BrokerError):
                self.place(qty=qty)
        self.assertEqual(self.fake.posts, [])

    def test_a_refused_order_that_does_not_exist_is_rejected(self):
        for code in (403, 422):
            self.fake.refuse_post = code
            self.assertEqual(self.place(f"id-{code}").state, "rejected")

    def test_any_other_failed_send_is_not_known(self):
        self.fake.refuse_post = 500
        with self.assertRaises(br.BrokerError) as error:
            self.place()
        self.assertIn("500", str(error.exception))
        self.assertNotIn("SECRET", str(error.exception))

    def test_an_unknown_id_is_none_only_on_404(self):
        self.assertIsNone(self.broker.order_status("nobody"))
        for code in (400, 401, 403, 500):
            self.fake.fail[("GET", "/v2/orders:by_client_order_id")] = [code]
            with self.assertRaises(br.BrokerError) as error:
                self.broker.order_status("nobody")
            self.assertNotIn(SECRET, str(error.exception))

    def test_no_line_is_an_error_without_details(self):
        def down(request):
            raise httpx.ConnectError(f"cannot reach {SECRET}")
        b = alpaca_paper.AlpacaPaper(KEY, SECRET, transport=httpx.MockTransport(down))
        with self.assertRaises(br.BrokerError) as error:
            b.cash()
        self.assertEqual(str(error.exception), "Alpaca cannot be reached (ConnectError)")

    def test_every_state_of_alpaca(self):
        self.place()
        order = self.fake.orders["id-1"]
        expect = {"new": "open", "accepted": "open", "pending_new": "open", "accepted_for_bidding": "open",
                  "done_for_day": "open", "pending_cancel": "open", "pending_replace": "open", "stopped": "open",
                  "suspended": "open", "held": "open", "pending_review": "open", "calculated": "open",
                  "filled": "filled", "canceled": "cancelled", "expired": "expired", "rejected": "rejected"}
        for theirs, ours in expect.items():
            order.update(status=theirs, filled_qty="5" if theirs == "filled" else "0",
                         filled_avg_price="100" if theirs == "filled" else None)
            self.assertEqual(self.broker.order_status("id-1").state, ours, theirs)
        order.update(status="done_for_day", filled_qty="2", filled_avg_price="100.25")
        status = self.broker.order_status("id-1")
        self.assertEqual((status.state, status.filled_qty, status.avg_price), ("partially_filled", 2, 100.25))
        order.update(status="calculated", filled_qty="5")
        self.assertEqual(self.broker.order_status("id-1").state, "filled")
        for word in ("replaced", "something_new"):
            order["status"] = word
            with self.assertRaises(br.BrokerError):
                self.broker.order_status("id-1")

    def test_the_status_is_read_after_every_cancel(self):
        self.place()
        self.assertEqual(self.broker.cancel_order("id-1").state, "cancelled")
        self.assertEqual(self.fake.seen[-1].url.path, "/v2/orders:by_client_order_id")
        self.place("id-2")
        self.fake.fill("id-2", 5, 100.0)
        self.assertEqual(self.broker.cancel_order("id-2").state, "filled")
        self.place("id-3")
        self.fake.fail[("DELETE", "/v2/orders/alpaca-3")] = [422]  # not cancelable just now
        self.assertEqual(self.broker.cancel_order("id-3").state, "open")
        self.fake.fail[("DELETE", "/v2/orders/alpaca-3")] = [500]
        with self.assertRaises(br.BrokerError):
            self.broker.cancel_order("id-3")
        self.assertIsNone(self.broker.cancel_order("nobody"))

    def test_positions_and_cash_without_borrowed_money(self):
        self.fake.positions = {"AAPL": 3, "MSFT": -2}
        self.assertEqual(self.broker.positions(), {"AAPL": 3, "MSFT": -2})
        for cash, safe, expect in [("500", "900", 500.0), ("900", "500", 500.0), ("-10", "500", -10.0)]:
            self.fake.account.update(cash=cash, non_marginable_buying_power=safe)
            self.assertEqual(self.broker.cash(), expect)

    def test_too_many_requests_wait_and_try_again(self):
        sleeps = []
        b = broker(self.fake, sleeps)
        self.fake.fail[("GET", "/v2/account")] = [429, 429]
        self.assertEqual(b.cash(), 100000)
        self.assertEqual(sleeps, [1, 2])
        self.fake.fail[("GET", "/v2/account")] = [429] * 10
        with self.assertRaises(br.BrokerError):
            b.cash()


class US(tc.Base):
    def setUp(self):
        super().setUp()
        self.cfg = config.market("us")
        self.fake = FakeAlpaca()
        self.plugin = self.make("2026-12-15", "17:30")

    def make(self, day, clock):
        plugin = global_stocks.PLUGIN(self.cfg)
        plugin.transport, plugin.clock, plugin.sleep = self.fake.transport, lambda: ny(day, clock), lambda s: None
        return plugin

    def setUpKeys(self):
        patcher = mock.patch.dict(os.environ, KEYS)
        patcher.start()
        self.addCleanup(patcher.stop)


class TestPlugin(US):
    def setUp(self):
        super().setUp()
        self.setUpKeys()

    def test_the_market_as_the_lead_set_it(self):
        cfg = self.cfg
        self.assertEqual((cfg["mode"], cfg["currency"], cfg["start_cash"], cfg["fee"], cfg["slot"], cfg["max_positions"]),
                         ("off", "USD", 100000, 0.001, 0.1, 10))
        self.assertEqual((cfg["daily_loss_limit"], cfg["kill_drawdown"], cfg["universe_size"], cfg["zone"]),
                         (0.05, 0.2, 30, "America/New_York"))
        self.assertNotIn("qty_decimals", cfg)
        self.assertEqual(len(cfg["symbols"]), len(set(cfg["symbols"])))
        self.assertTrue(55 <= len(cfg["symbols"]) <= 65)
        self.assertFalse({"SPY", "QQQ", "IWM", "DIA", "TQQQ", "SQQQ", "VOO", "SOXL"} & set(cfg["symbols"]))
        self.assertEqual((self.plugin.has_broker, self.plugin.supports_alert, self.plugin.live_ready()[0],
                          self.plugin.settle_days("2026-12-14")), (True, False, False, 1))

    def test_the_calendar_is_read_as_new_york_time(self):
        for day, offset in [("2026-07-15", -4), ("2026-12-15", -5)]:
            opens, closes = self.plugin.session(day)
            self.assertEqual((opens.hour, opens.minute, closes.hour, opens.utcoffset()), (9, 30, 16, timedelta(hours=offset)))
        self.assertEqual(self.plugin.session("2026-12-24")[1].hour, 13)
        for day in ("2026-12-25", "2026-12-26"):
            self.assertIsNone(self.plugin.session(day))
        self.assertEqual(self.fake.seen[0].url.host, "paper-api.alpaca.markets")

    def test_the_last_finished_day_is_known_15_minutes_after_the_close(self):
        for now, expect in [(ny("2026-12-15", "16:14"), "2026-12-14"), (ny("2026-12-15", "16:15"), "2026-12-15"),
                            (ny("2026-07-15", "16:15"), "2026-07-15"), (ny("2026-12-24", "13:15"), "2026-12-24"),
                            (ny("2026-12-28", "08:00"), "2026-12-24")]:
            self.assertEqual(self.plugin.today(now), expect, now)

    def test_the_trade_date_skips_weekends_and_holidays(self):
        self.assertEqual(self.plugin.trade_date("2026-12-24", ny("2026-12-24", "17:30")), "2026-12-28")
        self.assertEqual(self.plugin.trade_date("2026-07-02"), "2026-07-06")

    def test_prices_of_all_exchanges_adjusted_and_only_finished_days(self):
        data = self.make("2026-12-15", "15:00").load_history("2026-12-01", "2026-12-15", symbols=["AAPL", "MSFT"])
        self.assertEqual(sorted(data), ["AAPL", "MSFT"])
        self.assertEqual(data["AAPL"]["date"].iloc[-1], "2026-12-14")  # the 15th has not closed
        self.assertEqual(list(data["AAPL"].columns), ["date", "open", "high", "low", "close", "volume"])
        q = next(r for r in self.fake.seen if r.url.host == "data.alpaca.markets").url
        self.assertEqual((q.path, q.params["feed"], q.params["adjustment"], q.params["timeframe"]),
                         ("/v2/stocks/bars", "sip", "split,dividend", "1Day"))
        end = datetime.fromisoformat(q.params["end"].replace("Z", "+00:00"))
        self.assertLessEqual(end, ny("2026-12-15", "15:00") - timedelta(minutes=15))

    def test_a_bar_of_an_unfinished_day_is_dropped_even_when_it_is_sent(self):
        self.fake.ignore_end = True
        data = self.make("2026-12-15", "15:00").load_history("2026-12-01", "2026-12-15", symbols=["AAPL"])
        self.assertEqual(data["AAPL"]["date"].iloc[-1], "2026-12-14")

    def test_all_pages_are_read(self):
        data = self.plugin.load_history("2024-01-01", "2026-12-15", symbols=self.cfg["symbols"][:20])
        pages = [r for r in self.fake.seen if r.url.host == "data.alpaca.markets"]
        self.assertGreater(len(pages), 1)
        self.assertEqual({len(df) for df in data.values()}, {len(sessions("2024-01-01", "2026-12-15"))})

    def test_refused_prices_stop_with_no_other_feed(self):
        self.fake.fail[("GET", "/v2/stocks/bars")] = [403]
        with self.assertRaises(SystemExit) as stop:
            self.plugin.load_history("2026-12-01", "2026-12-15", symbols=["AAPL"])
        self.assertIn("tell the lead", str(stop.exception))
        self.assertNotIn(SECRET, str(stop.exception))
        self.assertEqual([r.url.params["feed"] for r in self.fake.seen if r.url.host == "data.alpaca.markets"], ["sip"])
        with open(os.path.join(ROOT, "plugins", "global_stocks.py"), encoding="utf-8") as f:
            self.assertNotIn('"iex"', f.read())

    def test_a_full_backtest_on_pandas_numbers(self):
        self.assertIsInstance(prices("AAPL")["c"].iloc[0], np.floating)
        plugin = self.make("2026-12-28", "17:30")
        records = mock.Mock()
        with contextlib.redirect_stdout(io.StringIO()):
            result = backtest.run(self.cfg, plugin, self.st, self.h, records)
            backtest.print_report(result)
        self.assertEqual(len(result["universe"]), 30)
        self.assertGreater(result["whole"]["trades"], 50)
        self.assertIn("looks better than it should", result["note"])


class TestNoKey(US):
    def test_without_a_key_it_is_not_connected_and_calls_nobody(self):
        for env in ({}, {"ALPACA_PAPER_KEY_ID": KEY}, {"ALPACA_PAPER_SECRET": SECRET}):
            with mock.patch.dict(os.environ, env, clear=True):
                self.assertIsInstance(self.plugin.broker(), br.NotConnected)
                with self.assertRaises(SystemExit) as stop:
                    self.plugin.load_history("2026-12-01", "2026-12-15")
                self.assertIn("not connected", str(stop.exception))
        self.assertEqual(self.fake.seen, [])

    def test_the_names_are_in_env_example_and_empty(self):
        with open(os.path.join(ROOT, ".env.example"), encoding="utf-8") as f:
            lines = f.read().split()
        self.assertIn("ALPACA_PAPER_KEY_ID=", lines)
        self.assertIn("ALPACA_PAPER_SECRET=", lines)


class Daily(tc.DBBase):
    """The whole way: the real plug-in and adapter against the fake Alpaca."""

    def setUp(self):
        super().setUp()
        patcher = mock.patch.dict(os.environ, KEYS)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.cfg = dict(config.market("us"), mode="paper")
        self.fake = FakeAlpaca()
        self.script = tc.Script()
        os.makedirs(os.path.join(self.tmp, "records", "us"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "us", "universe.json"), "w", encoding="utf-8") as f:
            json.dump(self.cfg["symbols"][:8], f)

    def plugin(self, day, clock):
        p = global_stocks.PLUGIN(self.cfg)
        p.transport, p.clock, p.sleep = self.fake.transport, lambda: ny(day, clock), lambda s: None
        return p

    def daily(self, day, clock="17:30"):
        with contextlib.redirect_stdout(io.StringIO()):
            return daily.run(self.cfg, {}, self.plugin(day, clock), self.script, self.h, self.rec, now=ny(day, clock),
                             sleep=lambda s: None)

    def execute(self, day, clock="09:35"):
        p = self.plugin(day, clock)
        with contextlib.redirect_stdout(io.StringIO()):
            return "\n".join(executor.run(self.cfg, {}, p, self.script, self.h, self.rec, p.broker(), now=ny(day, clock),
                                          sleep=lambda s: None))

    def ids(self):
        return sorted(self.fake.orders)


class TestDaily(Daily):
    def test_a_winter_and_a_summer_day(self):
        for day, then in [("2026-07-15", "2026-07-16"), ("2026-12-15", "2026-12-16")]:
            report = self.daily(day)
            self.assertIn(f"Prices of {day}", report)
            self.assertIn("Alpaca paper pays no dividends and charges no regulatory fees", report)
            self.assertEqual({r["trade_date"] for r in self.rec.signals("us") if r["state"] == "waiting"}, {then})

    def test_a_run_that_passes_the_open_gives_the_next_session(self):
        clock = {"now": ny("2026-12-15", "09:25")}

        class Moving(datetime):
            @classmethod
            def now(cls, tz=None):
                return clock["now"].astimezone(tz)

        real = daily.look

        def slow(*args):
            clock["now"] = ny("2026-12-15", "09:34")
            return real(*args)

        plugin = self.plugin("2026-12-15", "09:25")
        with mock.patch.object(daily, "datetime", Moving), mock.patch.object(daily, "look", slow), \
                contextlib.redirect_stdout(io.StringIO()):
            daily.run(self.cfg, {}, plugin, self.script, self.h, self.rec, sleep=lambda s: None)
        self.assertEqual({r["trade_date"] for r in self.rec.signals("us") if r["state"] == "waiting"}, {"2026-12-16"})

    def test_a_part_fill_a_rejected_order_and_a_repeated_order(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        first = self.ids()
        self.assertEqual(len(first), 8)
        self.execute("2026-12-15", "09:40")  # the same orders again
        self.assertEqual(len(self.fake.posts), 8)
        part, rejected = first[0], first[1]
        self.fake.fill(part, 3, float(self.fake.orders[part]["limit_price"]), status="expired")
        self.fake.orders[rejected]["status"] = "rejected"
        for key in first[2:]:
            self.fake.orders[key]["status"] = "expired"
        self.script.buy = False
        report = self.daily("2026-12-15")
        rows = {r["id"]: r for r in self.rec.signals("us")}
        self.assertEqual((rows[part]["state"], rows[part]["filled_qty"], rows[rejected]["state"]), ("filled", 3, "rejected"))
        held = self.rec.get_state("us")["positions"]
        self.assertEqual({s: p["qty"] for s, p in held.items()}, {rows[part]["symbol"]: 3})
        self.assertIn("Paper day", report)

    def test_the_book_never_spends_more_than_it_has(self):
        self.cfg.update(slot=0.6, max_positions=8)
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        cost = sum(int(p["qty"]) * float(p["limit_price"]) * 1.001 for p in self.fake.posts)
        self.assertLessEqual(cost, 100000)

    def test_no_key_says_not_connected_and_does_nothing(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertIsNone(self.daily("2026-12-14"))
            self.execute("2026-12-15")
        self.assertEqual((self.fake.seen, self.rec.signals("us")), ([], []))
        self.assertEqual([m["kind"] for m in self.rec.messages("us")], ["warning"])

    def test_news_of_a_market_without_a_broker_connection_needs_no_calendar(self):
        with mock.patch.dict(os.environ, {}, clear=True), contextlib.redirect_stdout(io.StringIO()):
            news.recheck(self.cfg, {}, self.plugin("2026-12-15", "09:00"), self.script, self.h, self.rec, None,
                         now=ny("2026-12-15", "09:00"))
        self.assertEqual(self.fake.seen, [])


class TestBrokerCheck(US):
    def setUp(self):
        super().setUp()
        self.setUpKeys()
        self.plugin = self.make("2026-12-15", "12:00")

    def check(self, answer):
        asked, out = [], io.StringIO()

        def ask(prompt):
            asked.append((prompt, len(self.fake.posts)))
            return answer
        with contextlib.redirect_stdout(out):
            alpaca_check.run(self.plugin, ask)
        text = out.getvalue()
        for secret in (KEY, SECRET, "APCA-", "SECRET BODY"):
            self.assertNotIn(secret, text)
        return asked, text

    def test_without_yes_no_order_is_placed(self):
        asked, text = self.check("y")
        self.assertEqual(asked[0][1], 0)  # asked before any order
        self.assertEqual(self.fake.posts, [])
        self.assertIn("No test order was placed", text)

    def test_it_places_one_share_far_below_the_market_repeats_the_id_and_cancels(self):
        asked, text = self.check("yes")
        self.assertIn("yes", asked[0][0])
        first = self.fake.posts[0]
        close = prices("AAPL").set_index("date")["c"]["2026-12-14"]
        self.assertEqual((first["symbol"], first["qty"], first["side"]), ("AAPL", "1", "buy"))
        self.assertLessEqual(float(first["limit_price"]), close * 0.51)
        self.assertEqual([p["client_order_id"] for p in self.fake.posts], [first["client_order_id"]] * 3)
        self.assertEqual({o["status"] for o in self.fake.orders.values()}, {"canceled"})
        for words in ("repeat while open: HTTP 422", "repeat after the cancel: HTTP 422", "unknown id: HTTP 404",
                      "historical prices of all exchanges: HTTP 200"):
            self.assertIn(words, text)

    def test_the_order_is_cancelled_also_when_a_step_fails(self):
        real = alpaca_paper.AlpacaPaper.order_status
        with mock.patch.object(alpaca_paper.AlpacaPaper, "order_status", side_effect=br.BrokerError("no line")):
            self.check("yes")
        self.assertIs(alpaca_paper.AlpacaPaper.order_status, real)
        self.assertEqual({o["status"] for o in self.fake.orders.values()}, {"canceled"})

    def test_a_second_order_made_by_a_repeat_is_cancelled_too(self):
        post = self.fake.handle

        def accepts_twice(request):
            if request.method == "POST" and self.fake.posts:
                body = json.loads(request.content)
                self.fake.posts.append(body)
                order = dict(body, id="alpaca-twice", status="accepted", filled_qty="0", filled_avg_price=None)
                self.fake.orders["second"] = order
                return httpx.Response(200, json=order)
            return post(request)
        self.plugin.transport = httpx.MockTransport(accepts_twice)
        _, text = self.check("yes")
        self.assertEqual({o["status"] for o in self.fake.orders.values()}, {"canceled"})
        self.assertIn("ACCEPTED", text)

    def test_refused_prices_place_nothing(self):
        self.fake.fail[("GET", "/v2/stocks/bars")] = [403]
        asked, text = self.check("yes")
        self.assertEqual((asked, self.fake.posts), ([], []))
        self.assertIn("tell the lead", text)

    def test_without_a_key_it_says_not_connected(self):
        with mock.patch.dict(os.environ, {}, clear=True):
            asked, text = self.check("yes")
        self.assertEqual((asked, self.fake.seen), ([], []))
        self.assertIn("not connected", text)

    def test_run_py_knows_the_command(self):
        args = mock.Mock(command="broker-check", market="us")
        with mock.patch.object(alpaca_check, "run") as check, mock.patch.object(global_stocks, "PLUGIN", return_value=self.plugin):
            run.broker_check(args.market)
        check.assert_called_once()
        with self.assertRaises(SystemExit):
            run.broker_check("dse")


class TestCrontab(unittest.TestCase):
    def test_the_lines_of_us_in_dhaka_time(self):
        with open(os.path.join(ROOT, "deploy", "crontab"), encoding="utf-8") as f:
            text = f.read()
        for schedule, command in [("30 3 * * 2-6", "daily us"), ("0 4 * * 2-6", "watchdog us"), ("0 19 * * 1-5", "news us")]:
            line = next(l for l in text.splitlines() if f"run.py {command} " in l)
            self.assertEqual(" ".join(line.split()[:5]), schedule, command)
        dhaka = ZoneInfo("Asia/Dhaka")
        for day in ("2026-07-15", "2026-12-15"):
            ran = datetime.fromisoformat(f"{date.fromisoformat(day) + timedelta(days=1)}T03:30").replace(tzinfo=dhaka)
            self.assertGreaterEqual(ran, ny(day, "16:15"))  # the day is finished
            self.assertEqual(ran.astimezone(NY).date().isoformat(), day)


if __name__ == "__main__":
    unittest.main()
