"""P5 tests: the server with the real database (TRADEBOT_DATA=real).

Part 1 here: settings, and logged-out tokens that survive a server restart. Every database call is made as the
database user tradebot_server, as in real use. All data is invented.
"""
import os
import sys
import unittest

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_core as tc  # noqa: E402
import testdb  # noqa: E402
from tests.test_server import Clock, PASSWORD, USER, good_env  # noqa: E402
from server import app as server_app  # noqa: E402
from server.config import ConfigError, load_settings  # noqa: E402
from server.fake_store import FakeStore  # noqa: E402

SERVER_URL = "postgresql://tradebot_server@localhost:5432/tradebot_test"


class TestRealSettings(unittest.TestCase):
    def real(self, **over):
        return good_env(TRADEBOT_DATA="real", API_DATABASE_URL=SERVER_URL, **over)

    def test_real_mode_needs_the_database_url(self):
        with self.assertRaises(ConfigError) as e:
            load_settings(good_env(TRADEBOT_DATA="real"))
        self.assertIn("API_DATABASE_URL", str(e.exception))

    def test_real_mode_loads_with_the_server_user(self):
        s = load_settings(self.real())
        self.assertEqual(s.data_mode, "real")
        self.assertEqual(s.database_url, SERVER_URL)

    def test_other_database_users_are_refused_and_the_url_is_not_shown(self):
        for user in ("tradebot_bot", "tradebot_owner", "postgres"):
            url = f"postgresql://{user}:topsecret@localhost:5432/tradebot"
            with self.assertRaises(ConfigError) as e:
                load_settings(good_env(TRADEBOT_DATA="real", API_DATABASE_URL=url))
            self.assertIn("tradebot_server", str(e.exception))
            self.assertNotIn("topsecret", str(e.exception))

    def test_a_url_with_no_user_is_refused(self):
        with self.assertRaises(ConfigError):
            load_settings(good_env(TRADEBOT_DATA="real", API_DATABASE_URL="postgresql://localhost:5432/tradebot"))

    def test_a_url_that_is_not_a_url_is_refused_without_showing_it(self):
        with self.assertRaises(ConfigError) as e:
            load_settings(good_env(TRADEBOT_DATA="real", API_DATABASE_URL="user=tradebot_server password=topsecret ((("))
        self.assertNotIn("topsecret", str(e.exception))

    def test_fake_mode_needs_no_database_url(self):
        self.assertIsNone(load_settings(good_env()).database_url)


class TestLoggedOutTokensSurviveARestart(tc.DBBase):
    def setUp(self):
        super().setUp()  # a fresh migrated test database
        self.clock = Clock()
        self.settings = load_settings(good_env(TRADEBOT_DATA="real", API_DATABASE_URL=testdb.as_user("tradebot_server")))

    def build(self):
        app = server_app.create_app_from_env(
            {"TRADEBOT_DATA": "real", "APP_USERNAME": USER, "APP_PASSWORD_HASH": self.settings.password_hash,
             "APP_LOGIN_SECRET": self.settings.login_secret, "API_DATABASE_URL": testdb.as_user("tradebot_server")},
            now=self.clock)
        return TestClient(app)

    def login(self, client):
        r = client.post("/v1/login", json={"username": USER, "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def test_a_token_logged_out_before_a_restart_stays_refused_after_it(self):
        first = self.build()
        hdr = self.login(first)
        other = self.login(first)  # another phone
        self.assertEqual(first.post("/v1/logout", headers=hdr).status_code, 200)
        self.assertEqual(first.get("/v1/home", headers=hdr).status_code, 401)
        second = self.build()  # a new server process: nothing is left in memory
        self.assertEqual(second.get("/v1/home", headers=hdr).status_code, 401)
        self.assertEqual(second.get("/v1/home", headers=other).status_code, 200)

    def test_only_a_hash_is_stored_never_the_token(self):
        client = self.build()
        hdr = self.login(client)
        client.post("/v1/logout", headers=hdr)
        token = hdr["Authorization"].split(" ")[1]
        with testdb.connect(testdb.as_user("tradebot_owner")) as c:
            c.execute("SET search_path TO tradebot")
            rows = c.execute("SELECT token_hash FROM revoked_tokens").fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(len(rows[0][0]), 64)
        self.assertNotIn(token, rows[0][0])


# ---- Part 2: what only the real database can show

import io  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
import threading  # noqa: E402
from concurrent.futures import ThreadPoolExecutor  # noqa: E402
from pathlib import Path  # noqa: E402

from core import daily  # noqa: E402
from tests.test_real_parity import RealMixin, seed  # noqa: E402
from server import real_store  # noqa: E402

A = "dse-2026-12-29-DEMOA-BUY"
C_SELL = "dse-2026-12-29-DEMOC-SELL"
BTC = "binance-2026-12-29-BTC-BUY"


class RealCase(RealMixin, unittest.TestCase):
    def auth(self):
        r = self.client.post("/v1/login", json={"username": USER, "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        return {"Authorization": f"Bearer {r.json()['token']}"}

    def get(self, path, **kw):
        return self.client.get(path, headers=self.hdr, **kw)

    def post(self, path, body=None):
        return self.client.post(path, json=body, headers=self.hdr)

    def table(self, query, params=()):
        with testdb.connect(testdb.as_user("tradebot_owner")) as c:
            c.execute("SET search_path TO tradebot")
            return c.execute(query, params).fetchall()


class TestStaysInStep(unittest.TestCase):
    def test_the_check_ids_match_the_bot(self):
        self.assertEqual(real_store.CHECK_IDS, tuple(daily.CHECK_IDS.values()))

    def test_there_is_no_sql_in_the_server(self):
        for path in Path(real_store.__file__).parent.glob("*.py"):
            text = path.read_text(encoding="utf-8")
            self.assertIsNone(re.search(r"\b(SELECT|INSERT INTO|UPDATE \w+ SET|DELETE FROM)\b", text), path.name)


class TestAnswersInTheDatabase(RealCase):
    def test_a_skip_and_a_fill_are_written_as_answers(self):
        self.assertEqual(self.post(f"/v1/orders/{A}/confirm", {"state": "filled", "qty": 30, "price": 331.5}).status_code, 200)
        rows = self.table("SELECT answer, qty, price FROM confirmations WHERE signal_id=%s", (A,))
        self.assertEqual([(r[0], float(r[1]), float(r[2])) for r in rows], [("filled", 30.0, 331.5)])

    def test_a_skip_after_a_fill_clears_the_fill(self):
        self.post(f"/v1/orders/{A}/confirm", {"state": "filled", "qty": 30, "price": 331.5})
        r = self.post(f"/v1/orders/{A}/skip", {"reason": "not bought"})
        self.assertEqual((r.json()["state"], r.json()["filled_qty"], r.json()["filled_price"]), ("skipped", 0, None))

    def test_two_answers_at_the_same_moment_leave_one_clean_state(self):
        gate = threading.Barrier(8)

        def answer(i):
            gate.wait()
            body = {"state": "filled", "qty": 10 + i, "price": 330.0}
            return self.post(f"/v1/orders/{A}/confirm", body).status_code

        with ThreadPoolExecutor(8) as pool:
            codes = list(pool.map(answer, range(8)))
        self.assertEqual(codes, [200] * 8)
        state, qty = self.table("SELECT state, filled_qty FROM signals WHERE id=%s", (A,))[0]
        self.assertEqual(state, "filled")
        last = self.table("SELECT qty FROM confirmations WHERE signal_id=%s ORDER BY id DESC LIMIT 1", (A,))[0][0]
        self.assertEqual(qty, last)  # the row and the newest answer say the same thing

    def test_a_stop_and_an_answer_at_the_same_moment_never_leave_an_answered_expired_order(self):
        gate = threading.Barrier(2)

        def stop():
            gate.wait()
            return self.post("/v1/stop", {"market": "dse"}).status_code

        def answer():
            gate.wait()
            return self.post(f"/v1/orders/{A}/confirm", {"state": "placed"}).status_code

        with ThreadPoolExecutor(2) as pool:
            a, b = pool.submit(stop), pool.submit(answer)
            self.assertIn(a.result(), (200,))
            self.assertIn(b.result(), (200, 409))  # an answer that comes after the stop finds an expired order and is refused
        state = self.table("SELECT state FROM signals WHERE id=%s", (A,))[0][0]
        answers = self.table("SELECT answer FROM confirmations WHERE signal_id=%s", (A,))
        self.assertIn(state, ("expired", "placed"))
        self.assertEqual(state == "placed", len(answers) == 1)

    def test_a_sell_above_the_holdings_is_refused_and_leaves_no_trace(self):
        r = self.post(f"/v1/orders/{C_SELL}/confirm", {"state": "filled", "qty": 16, "price": 120.0})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (409, "not_allowed"))
        self.assertEqual(self.table("SELECT count(*) FROM confirmations WHERE signal_id=%s", (C_SELL,))[0][0], 0)
        self.assertEqual(self.post(f"/v1/orders/{C_SELL}/confirm", {"state": "filled", "qty": 15, "price": 120.0}).status_code, 200)

    def test_a_sell_can_be_corrected_to_a_different_quantity_up_to_what_was_held(self):
        self.post(f"/v1/orders/{C_SELL}/confirm", {"state": "filled", "qty": 10, "price": 120.0})
        self.assertEqual(self.post(f"/v1/orders/{C_SELL}/confirm", {"state": "filled", "qty": 15, "price": 120.0}).status_code, 200)
        self.assertEqual(self.post(f"/v1/orders/{C_SELL}/confirm", {"state": "filled", "qty": 16, "price": 120.0}).status_code, 409)

    def test_shares_are_whole_and_a_coin_may_have_six_decimals(self):
        self.rec.add_signal({"id": BTC, "market": "binance", "currency": "USD", "mode": "paper", "signal_date": "2026-12-29",
                             "trade_date": "2026-12-29", "symbol": "BTC", "side": "BUY", "suggested_qty": 0.015,
                             "last_close": 90000.0, "low_balance": False, "available": 2000.0, "one_share_cost": 90360.0,
                             "state": "waiting", "news_result": "buy", "needs_confirm": True, "reason": "test",
                             "news_reason": None, "news_checked": True})
        ok = self.post(f"/v1/orders/{BTC}/confirm", {"state": "filled", "qty": 0.015001, "price": 90000.0})
        self.assertEqual((ok.status_code, ok.json()["filled_qty"]), (200, 0.015001))
        too_fine = self.post(f"/v1/orders/{BTC}/confirm", {"state": "filled", "qty": 0.0150001, "price": 90000.0})
        self.assertEqual(too_fine.status_code, 422)
        self.assertEqual(self.post(f"/v1/orders/{A}/confirm", {"state": "filled", "qty": 30.5, "price": 330.0}).status_code, 422)


class TestStopAndResumeInTheDatabase(RealCase):
    def test_the_undo_window_brings_back_only_what_the_stop_expired(self):
        self.post(f"/v1/orders/dse-2026-12-29-DEMOB-BUY/skip", {})
        self.post("/v1/stop", {"market": "dse"})
        states = {o["id"]: o["state"] for o in self.get("/v1/orders", params={"market": "dse"}).json()["orders"]}
        self.assertEqual(states[A], "expired")
        self.assertEqual(self.post("/v1/resume", {"market": "dse"}).status_code, 200)
        states = {o["id"]: o["state"] for o in self.get("/v1/orders", params={"market": "dse"}).json()["orders"]}
        self.assertEqual((states[A], states["dse-2026-12-29-DEMOB-BUY"]), ("waiting", "skipped"))

    def test_stop_all_stops_every_market_of_the_config(self):
        r = self.post("/v1/stop", {"market": "all"})
        self.assertEqual((r.status_code, r.json()["stopped"]), (200, True))
        flags = dict(self.table("SELECT market, stopped FROM flags"))
        self.assertEqual(set(flags), {"dse", "cse", "binance", "us"})
        self.assertTrue(all(flags.values()))

    def test_stop_sells_nothing(self):
        def held():  # a stop expires the waiting sell order, so sell_signal may change; the shares must not
            return [{k: v for k, v in p.items() if k != "sell_signal"} for p in self.get("/v1/positions").json()["positions"]]

        before = held()
        self.assertTrue(before)
        self.post("/v1/stop", {"market": "all"})
        self.assertEqual(held(), before)


class TestHaltedInTheDatabase(RealCase):
    halted = ("us",)

    def test_resume_from_halted_needs_the_password(self):
        home = next(m for m in self.get("/v1/home").json()["markets"] if m["market"] == "us")
        self.assertTrue(home["halted"])
        self.assertEqual(self.post("/v1/resume", {"market": "us"}).status_code, 422)
        self.assertEqual(self.post("/v1/resume", {"market": "us", "password": "wrong-password-123"}).status_code, 401)
        r = self.post("/v1/resume", {"market": "us", "password": PASSWORD})
        self.assertEqual((r.status_code, r.json()), (200, {"market": "us", "stopped": False, "halted": False}))
        home = next(m for m in self.get("/v1/home").json()["markets"] if m["market"] == "us")
        self.assertFalse(home["halted"])


class TestReadsFromTheDatabase(RealCase):
    def test_a_market_the_bot_never_ran_is_not_on_the_home_screen(self):
        names = [m["market"] for m in self.get("/v1/home").json()["markets"]]
        self.assertEqual(sorted(names), ["dse", "us"])  # cse and binance have no safety row

    def test_last_run_comes_only_from_a_daily_run(self):
        run = self.rec.start_run("news", "dse")
        self.rec.finish_run(run, False, "news failed")
        home = next(m for m in self.get("/v1/home").json()["markets"] if m["market"] == "dse")
        self.assertTrue(home["last_run"]["ok"])

    def test_a_run_that_failed_is_shown_as_failed_with_its_message(self):
        run = self.rec.start_run("daily", "dse")
        self.rec.finish_run(run, False, "no prices today")
        home = next(m for m in self.get("/v1/home").json()["markets"] if m["market"] == "dse")
        self.assertEqual((home["last_run"]["ok"], home["last_run"]["message"]), (False, "no prices today"))

    def test_the_client_limit_is_kept_as_client(self):
        r = self.post("/v1/capital-limit", {"market": "dse", "max_capital": 7000, "password": PASSWORD})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(self.table("SELECT set_by, max_capital FROM capital_limits WHERE market='dse' ORDER BY id DESC LIMIT 1")[0][0], "client")

    def test_a_cancelled_answer_is_not_a_trade(self):
        fill = {"date": "2026-12-20", "symbol": "DEMOX", "side": "SELL", "qty": 5, "price": 110.0, "reason": "t", "ret": 0.05}
        self.rec.put_fill("sig-1", "dse", "paper", {"date": "2026-12-19", "symbol": "DEMOX", "side": "BUY", "qty": 5, "price": 100.0, "reason": "t"})
        self.rec.put_fill("sig-2", "dse", "paper", fill)
        trades = self.get("/v1/results", params={"market": "dse"}).json()
        self.assertEqual((trades["trades"], trades["wins"]), (1, 1))
        self.rec.void_fill("sig-2")
        trades = self.get("/v1/results", params={"market": "dse"}).json()
        self.assertEqual((trades["trades"], trades["wins"]), (0, 0))

    def test_the_curve_and_the_drawdown_start_at_since_too(self):
        # An old book (before a paper_confirm switch) rose to 130000 and fell to 90000. The new book starts on 12-15.
        for day, value in (("2026-12-08", 100000.0), ("2026-12-10", 130000.0), ("2026-12-12", 90000.0)):
            self.rec.put_equity("dse", "paper", "paper", day, value, 50000.0, 100000.0)
        before = self.get("/v1/results", params={"market": "dse"}).json()
        self.assertEqual(before["curve"][0]["date"], "2026-12-08")  # no since yet: everything counts
        self.rec.put_state("dse", dict(self.rec.get_state("dse"), since="2026-12-15"))
        r = self.get("/v1/results", params={"market": "dse"}).json()
        self.assertEqual([p["date"] for p in r["curve"]], ["2026-12-27", "2026-12-28"])
        self.assertEqual(r["max_drawdown_pct"], 0.0)  # the old fall is not this book's
        self.assertEqual((r["start_value"], r["value"]), (100000.0, 100450.0))

    def test_trades_and_wins_come_from_the_return_of_each_sale(self):
        def sale(sig, qty, price, ret, day):
            self.rec.put_fill(sig, "dse", "paper", {"date": day, "symbol": "DEMOX", "side": "SELL", "qty": qty,
                                                    "price": price, "reason": "t", "ret": ret})
        self.rec.put_fill("b1", "dse", "paper", {"date": "2026-12-19", "symbol": "DEMOX", "side": "BUY", "qty": 5,
                                                 "price": 100.0, "reason": "t"})
        sale("s1", 1, 90.0, 0.05, "2026-12-20")   # the price looks like a loss, the bot's own return says win
        sale("s2", 1, 120.0, 0.02, "2026-12-21")
        sale("s3", 1, 80.0, 0.01, "2026-12-22")    # again the return, not the price, decides
        sale("s4", 1, 130.0, -0.01, "2026-12-23")  # a high price, but a loss after fees
        r = self.get("/v1/results", params={"market": "dse"}).json()
        self.assertEqual((r["trades"], r["wins"]), (4, 3))

    def test_a_real_book_sale_is_not_counted_in_the_paper_results(self):
        self.rec.put_fill("r1", "dse", "alert", {"date": "2026-12-20", "symbol": "DEMOX", "side": "SELL", "qty": 2,
                                                 "price": 120.0, "reason": "t", "ret": 0.1})
        self.assertEqual(self.get("/v1/results", params={"market": "dse"}).json()["trades"], 0)

    def test_a_device_id_with_a_nul_byte_gives_422_and_saves_nothing(self):
        r = self.post("/v1/devices", {"installation_id": "abc\u0000def", "platform": "android"})
        self.assertEqual((r.status_code, r.json()["error"]["code"]), (422, "invalid"))
        self.assertEqual(self.table("SELECT count(*) FROM devices")[0][0], 0)
        self.assertEqual(self.post("/v1/devices", {"installation_id": "abc-def", "platform": "android"}).status_code, 200)

    def test_paper_results_start_from_the_date_the_paper_book_started(self):
        old = {"date": "2026-11-01", "symbol": "DEMOX", "side": "SELL", "qty": 5, "price": 110.0, "reason": "t", "ret": 0.1}
        self.rec.put_fill("sig-old", "dse", "paper", old)
        state = self.rec.get_state("dse")
        self.rec.put_state("dse", dict(state, since="2026-12-01"))
        self.assertEqual(self.get("/v1/results", params={"market": "dse"}).json()["trades"], 0)


class TestWhenTheDatabaseFails(RealCase):
    def test_a_database_that_cannot_be_reached_gives_a_plain_500_without_secrets(self):
        bad = good_env(TRADEBOT_DATA="real", API_DATABASE_URL="postgresql://tradebot_server:topsecret@127.0.0.1:1/tradebot_test")
        app = server_app.create_app_from_env(bad, now=self.clock)
        client = TestClient(app, raise_server_exceptions=False)
        token = client.post("/v1/login", json={"username": USER, "password": PASSWORD})
        hdr = {"Authorization": f"Bearer {token.json()['token']}"} if token.status_code == 200 else {}
        r = client.get("/v1/home", headers=hdr)
        self.assertEqual(r.status_code, 500, r.text)
        self.assertEqual(r.json()["error"]["code"], "server_error")
        self.assertNotIn("topsecret", r.text)
        self.assertNotIn("127.0.0.1", r.text)

    def test_hostile_input_changes_nothing(self):
        for order_id in ("x' OR '1'='1", "../../etc/passwd", "a" * 5000, "%00"):
            r = self.post(f"/v1/orders/{order_id}/skip", {})
            self.assertIn(r.status_code, (404, 422), order_id[:20])
        for symbol in ("'; DROP TABLE news; --", "a" * 300):
            self.assertIn(self.get("/v1/news", params={"symbol": symbol}).status_code, (200, 422))
        self.assertGreater(self.table("SELECT count(*) FROM news")[0][0], 0)
        self.assertEqual(self.table("SELECT count(*) FROM confirmations")[0][0], 0)


if __name__ == "__main__":
    unittest.main()
