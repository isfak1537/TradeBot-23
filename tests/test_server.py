import contextlib
import io
import logging
import os
import sys
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import jwt
from argon2 import PasswordHasher
from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import make_hash  # noqa: E402
from server.app import create_app, create_app_from_env  # noqa: E402
from server.config import ConfigError, Settings, load_settings  # noqa: E402
from server.fake_store import FakeStore  # noqa: E402

DHAKA = timezone(timedelta(hours=6))
USER = "client"
PASSWORD = "example-only-password"  # invented, only for these tests
SECRET = "0123456789abcdefghijklmnopqrstuvwxyz-test-secret"  # invented, 32+ bytes
HASHER = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1)  # cheap settings: tests only
HASH = HASHER.hash(PASSWORD)

ORDER_KEYS = {
    "id", "market", "currency", "trade_date", "symbol", "side", "suggested_qty", "last_close",
    "low_balance", "available", "one_share_cost", "state", "filled_qty", "filled_price",
    "news_result", "needs_confirm",
}
DETAIL_KEYS = ORDER_KEYS | {"reason", "news_reason", "news_checked", "news", "claude_suggestion"}
ALL_STATES = {"waiting", "placed", "filled", "skipped", "rejected", "expired"}


class Clock:
    def __init__(self):
        self.t = datetime(2026, 12, 28, 15, 2, 0, tzinfo=DHAKA)

    def __call__(self):
        return self.t

    def advance(self, **kw):
        self.t += timedelta(**kw)


def good_env(**over):
    env = {
        "TRADEBOT_DATA": "fake",
        "APP_USERNAME": USER,
        "APP_PASSWORD_HASH": HASH,
        "APP_LOGIN_SECRET": SECRET,
    }
    env.update(over)
    return {k: v for k, v in env.items() if v is not None}


class AppCase(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.settings = load_settings(good_env())
        self.app = create_app(self.settings, FakeStore(self.clock), now=self.clock)
        self.client = TestClient(self.app)

    def login(self, password=PASSWORD, username=USER):
        return self.client.post("/v1/login", json={"username": username, "password": password})

    def token(self):
        r = self.login()
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["token"]

    def auth(self):
        return {"Authorization": f"Bearer {self.token()}"}

    def assert_error(self, r, status, code):
        self.assertEqual(r.status_code, status, r.text)
        body = r.json()
        self.assertEqual(set(body), {"error"})
        self.assertEqual(set(body["error"]), {"code", "message"})
        self.assertEqual(body["error"]["code"], code)
        self.assertTrue(body["error"]["message"])


class TestConfig(unittest.TestCase):
    def test_good_settings(self):
        s = load_settings(good_env())
        self.assertIsInstance(s, Settings)
        self.assertEqual(s.username, USER)

    def test_each_missing_name_is_refused(self):
        for name in ("TRADEBOT_DATA", "APP_USERNAME", "APP_PASSWORD_HASH", "APP_LOGIN_SECRET"):
            with self.subTest(name=name):
                with self.assertRaises(ConfigError) as cm:
                    load_settings(good_env(**{name: None}))
                self.assertIn(name, str(cm.exception))

    def test_empty_values_are_refused(self):
        for name in ("APP_USERNAME", "APP_PASSWORD_HASH", "APP_LOGIN_SECRET"):
            with self.subTest(name=name):
                with self.assertRaises(ConfigError):
                    load_settings(good_env(**{name: "   "}))

    def test_data_mode_must_be_fake_in_p1(self):
        with self.assertRaises(ConfigError) as cm:
            load_settings(good_env(TRADEBOT_DATA="real"))
        self.assertIn("P5", str(cm.exception))
        with self.assertRaises(ConfigError):
            load_settings(good_env(TRADEBOT_DATA="whatever"))

    def test_weak_secret_is_refused(self):
        for weak in ("short", "a" * 40, "ab" * 20):
            with self.subTest(secret=weak):
                with self.assertRaises(ConfigError):
                    load_settings(good_env(APP_LOGIN_SECRET=weak))

    def test_plain_password_instead_of_hash_is_refused(self):
        with self.assertRaises(ConfigError):
            load_settings(good_env(APP_PASSWORD_HASH=PASSWORD))

    def test_error_messages_never_show_values(self):
        with self.assertRaises(ConfigError) as cm:
            load_settings(good_env(APP_LOGIN_SECRET="weak-secret-value"))
        self.assertNotIn("weak-secret-value", str(cm.exception))

    def test_from_env_refuses_to_start(self):
        with self.assertRaises(SystemExit) as cm:
            create_app_from_env({})
        self.assertIn("TRADEBOT_DATA", str(cm.exception))

    def test_from_env_builds_app(self):
        app = create_app_from_env(good_env())
        self.assertEqual(TestClient(app).get("/health").status_code, 200)


class TestMakeHash(unittest.TestCase):
    def test_hash_is_argon2id_and_verifies(self):
        h = make_hash.hash_password("a-long-enough-password")
        self.assertTrue(h.startswith("$argon2id$"))
        self.assertTrue(PasswordHasher().verify(h, "a-long-enough-password"))

    def test_short_password_is_refused(self):
        with self.assertRaises(ValueError):
            make_hash.hash_password("short")

    def test_command_prints_only_the_hash(self):
        out = io.StringIO()
        with mock.patch("getpass.getpass", return_value="a-long-enough-password"), contextlib.redirect_stdout(out):
            make_hash.main()
        text = out.getvalue()
        self.assertNotIn("a-long-enough-password", text)
        self.assertTrue(text.strip().startswith("$argon2id$"))

    def test_command_stops_when_the_two_entries_differ(self):
        with mock.patch("getpass.getpass", side_effect=["a-long-enough-password", "another-long-password"]):
            with self.assertRaises(SystemExit):
                make_hash.main()


class TestHealth(AppCase):
    def test_health_needs_no_login_and_returns_no_private_data(self):
        r = self.client.get("/health")
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(set(body), {"ok", "time"})
        self.assertIs(body["ok"], True)
        self.assertTrue(body["time"].endswith("+06:00"))


class TestLogin(AppCase):
    def test_login_returns_token_valid_for_eight_hours(self):
        r = self.login()
        self.assertEqual(r.status_code, 200)
        body = r.json()
        self.assertEqual(set(body), {"token", "expires_at"})
        self.assertEqual(datetime.fromisoformat(body["expires_at"]), self.clock.t + timedelta(hours=8))
        self.assertTrue(body["expires_at"].endswith("+06:00"))

    def test_wrong_password_and_wrong_username_look_the_same(self):
        a = self.login(password="wrong-password-123")
        b = self.login(username="someone-else")
        self.assert_error(a, 401, "unauthorized")
        self.assert_error(b, 401, "unauthorized")
        self.assertEqual(a.json(), b.json())

    def test_missing_or_bad_fields_give_422(self):
        for body in ({}, {"username": USER}, {"password": PASSWORD}, {"username": 1, "password": 2}, {"username": USER, "password": "x" * 1000}):
            with self.subTest(body=body):
                self.assert_error(self.client.post("/v1/login", json=body), 422, "invalid")

    def test_not_json_gives_422(self):
        r = self.client.post("/v1/login", content=b"not json", headers={"Content-Type": "application/json"})
        self.assert_error(r, 422, "invalid")

    def test_five_failures_in_fifteen_minutes_give_429_even_for_the_right_password(self):
        for _ in range(5):
            self.assert_error(self.login(password="wrong-password-123"), 401, "unauthorized")
        self.assert_error(self.login(), 429, "too_many_attempts")
        self.assert_error(self.login(password="wrong-password-123"), 429, "too_many_attempts")

    def test_four_failures_do_not_lock(self):
        for _ in range(4):
            self.login(password="wrong-password-123")
        self.assertEqual(self.login().status_code, 200)

    def test_lock_ends_after_fifteen_minutes(self):
        for _ in range(5):
            self.login(password="wrong-password-123")
        self.assert_error(self.login(), 429, "too_many_attempts")
        self.clock.advance(minutes=15, seconds=1)
        self.assertEqual(self.login().status_code, 200)

    def test_old_failures_do_not_count(self):
        for _ in range(4):
            self.login(password="wrong-password-123")
        self.clock.advance(minutes=16)
        self.assert_error(self.login(password="wrong-password-123"), 401, "unauthorized")
        self.assertEqual(self.login().status_code, 200)


PROTECTED = [
    ("GET", "/v1/home"),
    ("GET", "/v1/orders"),
    ("GET", "/v1/orders/dse-2026-12-29-DEMOA-BUY"),
]


class TestAuth(AppCase):
    def test_every_protected_path_needs_a_token(self):
        for method, path in PROTECTED:
            with self.subTest(path=path):
                self.assert_error(self.client.request(method, path), 401, "unauthorized")

    def test_bad_headers_are_refused(self):
        for header in ("Bearer", "Bearer ", "Basic abc", "abc", "Bearer not.a.token", "bearer-x y z"):
            with self.subTest(header=header):
                r = self.client.get("/v1/home", headers={"Authorization": header})
                self.assert_error(r, 401, "unauthorized")

    def test_valid_token_works_on_every_protected_path(self):
        h = self.auth()
        for method, path in PROTECTED:
            with self.subTest(path=path):
                self.assertEqual(self.client.request(method, path, headers=h).status_code, 200)

    def test_expired_token_is_refused(self):
        h = self.auth()
        self.clock.advance(hours=8, seconds=1)
        self.assert_error(self.client.get("/v1/home", headers=h), 401, "unauthorized")

    def test_token_just_before_expiry_still_works(self):
        h = self.auth()
        self.clock.advance(hours=7, minutes=59)
        self.assertEqual(self.client.get("/v1/home", headers=h).status_code, 200)

    def test_token_signed_with_another_secret_is_refused(self):
        now = int(self.clock.t.timestamp())
        forged = jwt.encode({"sub": USER, "iat": now, "exp": now + 3600}, "x" * 40 + "yz0123456789", algorithm="HS256")
        r = self.client.get("/v1/home", headers={"Authorization": f"Bearer {forged}"})
        self.assert_error(r, 401, "unauthorized")

    def test_token_with_no_expiry_is_refused(self):
        forged = jwt.encode({"sub": USER}, SECRET, algorithm="HS256")
        r = self.client.get("/v1/home", headers={"Authorization": f"Bearer {forged}"})
        self.assert_error(r, 401, "unauthorized")

    def test_token_with_alg_none_is_refused(self):
        now = int(self.clock.t.timestamp())
        forged = jwt.encode({"sub": USER, "iat": now, "exp": now + 3600}, None, algorithm="none")
        r = self.client.get("/v1/home", headers={"Authorization": f"Bearer {forged}"})
        self.assert_error(r, 401, "unauthorized")


class TestHome(AppCase):
    def test_home_shape(self):
        r = self.client.get("/v1/home", headers=self.auth())
        self.assertEqual(r.status_code, 200)
        markets = r.json()["markets"]
        self.assertGreaterEqual(len(markets), 1)
        for m in markets:
            self.assertEqual(
                set(m),
                {"market", "currency", "mode", "stopped", "halted", "prices_date", "value", "cash",
                 "change_pct", "orders_waiting", "last_run"},
            )
            self.assertEqual(set(m["last_run"]), {"ok", "finished_at", "message"})
            self.assertIn(m["market"], {"dse", "cse", "binance", "us"})
            self.assertIn(m["mode"], {"off", "paper", "alert", "live"})

    def test_every_fake_market_is_paper(self):
        markets = self.client.get("/v1/home", headers=self.auth()).json()["markets"]
        self.assertTrue(all(m["mode"] == "paper" for m in markets))

    def test_orders_waiting_does_not_count_low_balance_orders(self):
        h = self.auth()
        markets = {m["market"]: m for m in self.client.get("/v1/home", headers=h).json()["markets"]}
        for name, m in markets.items():
            orders = self.client.get("/v1/orders", params={"market": name, "state": "waiting"}, headers=h).json()["orders"]
            expected = len([o for o in orders if not o["low_balance"]])
            self.assertEqual(m["orders_waiting"], expected, name)
        dse_all = self.client.get("/v1/orders", params={"market": "dse", "state": "waiting"}, headers=h).json()["orders"]
        self.assertTrue(any(o["low_balance"] for o in dse_all), "fake data must hold a low balance order")


class TestOrders(AppCase):
    def orders(self, **params):
        r = self.client.get("/v1/orders", params=params, headers=self.auth())
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["orders"]

    def test_list_shape_and_every_field(self):
        orders = self.orders()
        self.assertGreater(len(orders), 5)
        for o in orders:
            self.assertEqual(set(o), ORDER_KEYS, o["id"])

    def test_every_order_state_is_present(self):
        self.assertEqual({o["state"] for o in self.orders()}, ALL_STATES)

    def test_ids_follow_the_contract(self):
        for o in self.orders():
            self.assertEqual(o["id"], f"{o['market']}-{o['trade_date']}-{o['symbol']}-{o['side']}")

    def test_low_balance_rules(self):
        low = [o for o in self.orders() if o["low_balance"]]
        self.assertTrue(low)
        for o in low:
            self.assertEqual(o["side"], "BUY")
            self.assertEqual(o["suggested_qty"], 0)
            self.assertLess(o["available"], o["one_share_cost"])

    def test_normal_buy_can_afford_one_share(self):
        buys = [o for o in self.orders() if o["side"] == "BUY" and not o["low_balance"]]
        self.assertTrue(buys)
        for o in buys:
            self.assertGreaterEqual(o["available"], o["one_share_cost"])
            self.assertGreater(o["suggested_qty"], 0)

    def test_sell_has_no_available_and_no_one_share_cost_and_is_never_low_balance(self):
        sells = [o for o in self.orders() if o["side"] == "SELL"]
        self.assertTrue(sells)
        for o in sells:
            self.assertIsNone(o["available"])
            self.assertIsNone(o["one_share_cost"])
            self.assertFalse(o["low_balance"])

    def test_only_filled_orders_carry_a_filled_quantity_and_price(self):
        for o in self.orders():
            if o["state"] == "filled":
                self.assertGreater(o["filled_qty"], 0)
                self.assertGreater(o["filled_price"], 0)
            else:
                self.assertEqual(o["filled_qty"], 0)
                self.assertIsNone(o["filled_price"])

    def test_news_result_values_and_a_block_order_exists(self):
        results = {o["news_result"] for o in self.orders()}
        self.assertTrue(results <= {"buy", "warn", "block", "sell"})
        self.assertIn("block", results)
        for o in self.orders():
            if o["side"] == "SELL":
                self.assertEqual(o["news_result"], "sell")

    def test_some_order_is_sent_by_the_bot_and_needs_no_confirm(self):
        flags = {o["needs_confirm"] for o in self.orders()}
        self.assertEqual(flags, {True, False})

    def test_paper_markets_use_fake_currency_names(self):
        self.assertTrue({o["currency"] for o in self.orders()} <= {"BDT", "USD"})

    def test_filter_by_market(self):
        orders = self.orders(market="us")
        self.assertTrue(orders)
        self.assertTrue(all(o["market"] == "us" for o in orders))

    def test_filter_by_state(self):
        for state in ALL_STATES:
            with self.subTest(state=state):
                orders = self.orders(state=state)
                self.assertTrue(orders)
                self.assertTrue(all(o["state"] == state for o in orders))

    def test_filter_by_date_means_trade_date(self):
        orders = self.orders(date="2026-12-29")
        self.assertTrue(orders)
        self.assertTrue(all(o["trade_date"] == "2026-12-29" for o in orders))
        self.assertLess(len(orders), len(self.orders()))

    def test_filters_combine(self):
        orders = self.orders(market="dse", state="waiting", date="2026-12-29")
        self.assertTrue(orders)
        self.assertTrue(all(o["market"] == "dse" and o["state"] == "waiting" and o["trade_date"] == "2026-12-29" for o in orders))

    def test_filter_with_no_match_gives_an_empty_list(self):
        self.assertEqual(self.orders(date="2020-01-01"), [])

    def test_bad_filter_values_give_422(self):
        h = self.auth()
        for params in ({"market": "nyse"}, {"state": "done"}, {"date": "29-12-2026"}, {"date": "tomorrow"}):
            with self.subTest(params=params):
                self.assert_error(self.client.get("/v1/orders", params=params, headers=h), 422, "invalid")


class TestOrderDetail(AppCase):
    def detail(self, order_id):
        return self.client.get(f"/v1/orders/{order_id}", headers=self.auth())

    def test_detail_has_every_list_field_plus_reason_and_news(self):
        r = self.detail("dse-2026-12-29-DEMOA-BUY")
        self.assertEqual(r.status_code, 200)
        o = r.json()
        self.assertEqual(set(o), DETAIL_KEYS)
        self.assertTrue(o["reason"])
        self.assertIsInstance(o["news_checked"], bool)
        for n in o["news"]:
            self.assertEqual(set(n), {"headline", "event", "direction", "url", "published"})
            self.assertTrue(n["url"].startswith("https://"))
            self.assertIn(n["direction"], {"good", "bad", "neutral"})
        s = o["claude_suggestion"]
        self.assertEqual(set(s), {"stance", "text", "urls"})
        self.assertIn(s["stance"], {"caution", "neutral", "favourable"})

    def test_detail_matches_the_list_entry(self):
        h = self.auth()
        for o in self.client.get("/v1/orders", headers=h).json()["orders"]:
            d = self.client.get(f"/v1/orders/{o['id']}", headers=h)
            self.assertEqual(d.status_code, 200, o["id"])
            body = d.json()
            self.assertEqual(set(body), DETAIL_KEYS)
            self.assertEqual({k: body[k] for k in ORDER_KEYS}, o)

    def test_claude_suggestion_can_be_null(self):
        h = self.auth()
        bodies = [self.client.get(f"/v1/orders/{o['id']}", headers=h).json()
                  for o in self.client.get("/v1/orders", headers=h).json()["orders"]]
        self.assertTrue(any(b["claude_suggestion"] is None for b in bodies))
        self.assertTrue(any(b["claude_suggestion"] is not None for b in bodies))

    def test_unknown_order_is_404(self):
        self.assert_error(self.detail("dse-2026-12-29-NOPE-BUY"), 404, "not_found")

    def test_odd_ids_are_404_not_a_crash(self):
        for odd in ("x", "..%2F..%2Fetc", "a" * 500, "%00"):
            with self.subTest(odd=odd):
                self.assertEqual(self.detail(odd).status_code, 404)


class TestErrorsAndRoutes(AppCase):
    def test_unknown_path_uses_the_error_shape(self):
        self.assert_error(self.client.get("/nothing-here"), 404, "not_found")

    def test_wrong_method_uses_the_error_shape(self):
        r = self.client.post("/health")
        self.assertEqual(r.status_code, 405)
        self.assertEqual(set(r.json()), {"error"})

    def test_paths_for_later_tasks_do_not_exist_yet(self):
        h = self.auth()
        for method, path in (("POST", "/v1/stop"), ("POST", "/v1/resume"), ("GET", "/v1/safety"), ("POST", "/v1/capital-limit")):
            with self.subTest(path=path):
                self.assertIn(self.client.request(method, path, headers=h).status_code, (404, 405))


class ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class TestNoSecretsInLogs(AppCase):
    def test_password_and_token_never_reach_the_logs(self):
        handler = ListHandler()
        root = logging.getLogger()
        old = root.level
        root.setLevel(logging.DEBUG)
        root.addHandler(handler)
        try:
            self.login(password="wrong-password-123")
            token = self.token()
            self.client.get("/v1/home", headers={"Authorization": f"Bearer {token}"})
            self.client.get("/v1/orders/does-not-exist", headers={"Authorization": f"Bearer {token}"})
        finally:
            root.removeHandler(handler)
            root.setLevel(old)
        text = "\n".join(handler.lines)
        for secret in (PASSWORD, "wrong-password-123", token, SECRET, HASH):
            self.assertNotIn(secret, text)


if __name__ == "__main__":
    unittest.main()
