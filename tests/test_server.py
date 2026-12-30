import contextlib
import io
import logging
import os
import sys
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from unittest import mock

import jwt
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from server import auth, make_hash  # noqa: E402
from server.app import create_app, create_app_from_env  # noqa: E402
from server.config import ConfigError, Settings, load_settings  # noqa: E402
from server import fake_store  # noqa: E402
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

    def test_data_mode_must_be_fake_or_real(self):
        with self.assertRaises(ConfigError) as cm:
            load_settings(good_env(TRADEBOT_DATA="real"))  # real needs the database address (tests/test_real_store.py)
        self.assertIn("API_DATABASE_URL", str(cm.exception))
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

    def test_password_longer_than_login_accepts_is_refused(self):
        """Login refuses a password over 256 characters (422), so a hash for one could never be used."""
        self.assertTrue(make_hash.hash_password("x" * 256).startswith("$argon2id$"))
        with self.assertRaises(ValueError):
            make_hash.hash_password("x" * 257)

    def test_limit_matches_the_login_field(self):
        r = TestClient(create_app(load_settings(good_env()), FakeStore(Clock()))).post(
            "/v1/login", json={"username": USER, "password": "y" * (make_hash.MAX_LENGTH + 1)})
        self.assertEqual(r.status_code, 422)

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


class TestLoginLimitPerAddress(AppCase):
    """Lead's decision: failures are counted per client address. A locked address never locks another one."""

    def from_address(self, address):
        return TestClient(self.app, client=(address, 50000))

    def attempt(self, client, password):
        return client.post("/v1/login", json={"username": USER, "password": password})

    def test_a_locked_address_does_not_lock_another_address(self):
        stranger, owner = self.from_address("203.0.113.9"), self.from_address("198.51.100.7")
        for _ in range(5):
            self.assert_error(self.attempt(stranger, "wrong-password-123"), 401, "unauthorized")
        self.assert_error(self.attempt(stranger, PASSWORD), 429, "too_many_attempts")  # even the right password
        self.assertEqual(self.attempt(owner, PASSWORD).status_code, 200)

    def test_failures_from_different_addresses_are_not_added_together(self):
        for i in range(10):
            c = self.from_address(f"203.0.113.{i}")
            self.assert_error(self.attempt(c, "wrong-password-123"), 401, "unauthorized")
        self.assertEqual(self.attempt(self.from_address("198.51.100.7"), PASSWORD).status_code, 200)

    def test_each_address_gets_its_own_five(self):
        a, b = self.from_address("203.0.113.1"), self.from_address("203.0.113.2")
        for _ in range(5):
            self.attempt(a, "wrong-password-123")
            self.attempt(b, "wrong-password-123")
        self.assert_error(self.attempt(a, PASSWORD), 429, "too_many_attempts")
        self.assert_error(self.attempt(b, PASSWORD), 429, "too_many_attempts")

    def test_successful_logins_never_use_up_the_attempts(self):
        c = self.from_address("198.51.100.7")
        for _ in range(12):
            self.assertEqual(self.attempt(c, PASSWORD).status_code, 200)

    def test_failures_still_count_after_successful_logins(self):
        c = self.from_address("198.51.100.7")
        for _ in range(4):
            self.attempt(c, "wrong-password-123")
        for _ in range(3):
            self.assertEqual(self.attempt(c, PASSWORD).status_code, 200)
        self.assert_error(self.attempt(c, "wrong-password-123"), 401, "unauthorized")  # the 5th failure
        self.assert_error(self.attempt(c, PASSWORD), 429, "too_many_attempts")

    def test_lock_ends_after_fifteen_minutes_for_that_address(self):
        c = self.from_address("203.0.113.9")
        for _ in range(5):
            self.attempt(c, "wrong-password-123")
        self.assert_error(self.attempt(c, PASSWORD), 429, "too_many_attempts")
        self.clock.advance(minutes=15, seconds=1)
        self.assertEqual(self.attempt(c, PASSWORD).status_code, 200)


class TestLoginLimitIPv6AndProxy(AppCase):
    """Task P7. One home or phone usually gets a whole IPv6 /64, so the /64 is one address for the limit."""

    def attempt(self, address, password, headers=None, app=None):
        c = TestClient(app or self.app, client=(address, 50000))
        return c.post("/v1/login", json={"username": USER, "password": password}, headers=headers or {})

    def fail_five_times(self, address, **kw):
        for _ in range(5):
            self.assert_error(self.attempt(address, "wrong-password-123", **kw), 401, "unauthorized")

    def behind_proxy(self):
        return ProxyHeadersMiddleware(self.app, trusted_hosts="127.0.0.1")  # what the service file asks uvicorn for

    def test_changing_the_address_inside_one_64_does_not_give_new_attempts(self):
        for i in range(5):
            self.attempt(f"2001:db8:1:2::{i + 1}", "wrong-password-123")
        self.assert_error(self.attempt("2001:db8:1:2:aaaa::9", PASSWORD), 429, "too_many_attempts")

    def test_another_64_is_not_locked(self):
        self.fail_five_times("2001:db8:1:2::1")
        self.assertEqual(self.attempt("2001:db8:1:3::1", PASSWORD).status_code, 200)

    def test_ipv4_written_as_ipv6_is_one_address_not_one_shared_block(self):
        self.fail_five_times("::ffff:203.0.113.9")
        self.assert_error(self.attempt("203.0.113.9", PASSWORD), 429, "too_many_attempts")
        self.assertEqual(self.attempt("::ffff:198.51.100.7", PASSWORD).status_code, 200)

    def test_behind_the_proxy_a_stranger_does_not_lock_the_client_out(self):
        app = self.behind_proxy()
        self.fail_five_times("127.0.0.1", headers={"X-Forwarded-For": "203.0.113.9"}, app=app)
        owner = {"X-Forwarded-For": "198.51.100.7"}
        self.assertEqual(self.attempt("127.0.0.1", PASSWORD, headers=owner, app=app).status_code, 200)

    def test_an_address_header_that_did_not_come_from_the_proxy_is_ignored(self):
        app = self.behind_proxy()
        for i in range(5):
            self.attempt("203.0.113.9", "wrong-password-123", headers={"X-Forwarded-For": f"10.0.0.{i}"}, app=app)
        r = self.attempt("203.0.113.9", PASSWORD, headers={"X-Forwarded-For": "10.0.0.99"}, app=app)
        self.assert_error(r, 429, "too_many_attempts")


class TestLoginLimitUnderParallelRequests(AppCase):
    """The attempt is reserved before the slow password check, so parallel requests cannot get past the limit."""

    def test_sixty_wrong_logins_at_once_check_at_most_five_passwords(self):
        calls, lock = [], threading.Lock()
        real = auth.credentials_ok

        def slow_check(*args, **kw):
            with lock:
                calls.append(1)
            time.sleep(0.05)  # the real Argon2 check is slow too; this keeps the window open
            return real(*args, **kw)

        def one(_):
            c = TestClient(self.app, client=("203.0.113.9", 50000))
            return c.post("/v1/login", json={"username": USER, "password": "wrong-password-123"}).status_code

        with mock.patch.object(auth, "credentials_ok", slow_check):
            with ThreadPoolExecutor(max_workers=30) as pool:
                codes = list(pool.map(one, range(60)))
        self.assertLessEqual(len(calls), 5)
        self.assertEqual(codes.count(401), 5)
        self.assertEqual(codes.count(429), 55)

    def test_parallel_right_logins_do_not_lock_the_owner_out(self):
        def one(_):
            c = TestClient(self.app, client=("198.51.100.7", 50000))
            return c.post("/v1/login", json={"username": USER, "password": PASSWORD}).status_code

        with ThreadPoolExecutor(max_workers=10) as pool:
            codes = list(pool.map(one, range(20)))
        self.assertEqual(set(codes), {200})


class TestLimiterUnit(unittest.TestCase):
    def setUp(self):
        self.t = datetime(2026, 12, 28, 15, 0, 0, tzinfo=DHAKA)

    def test_reserve_gives_five_places_then_refuses(self):
        lim = auth.LoginLimiter()
        self.assertEqual([lim.reserve("a", self.t) is not None for _ in range(7)], [True] * 5 + [False] * 2)

    def test_release_gives_the_place_back(self):
        lim = auth.LoginLimiter()
        tickets = [lim.reserve("a", self.t) for _ in range(5)]
        self.assertIsNone(lim.reserve("a", self.t))
        lim.release("a", tickets[0])
        self.assertIsNotNone(lim.reserve("a", self.t))

    def test_reserving_in_threads_never_passes_the_limit(self):
        lim = auth.LoginLimiter()
        with ThreadPoolExecutor(max_workers=30) as pool:
            got = list(pool.map(lambda _: lim.reserve("a", self.t), range(200)))
        self.assertEqual(len([g for g in got if g is not None]), 5)

    def test_memory_is_capped_and_empty_addresses_are_dropped(self):
        lim = auth.LoginLimiter(max_addresses=50)
        for i in range(500):
            lim.reserve(f"addr{i}", self.t)
        self.assertLessEqual(len(lim), 50)
        later = self.t + timedelta(minutes=16)
        lim.reserve("fresh", later)
        self.assertEqual(len(lim), 1)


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

    def test_orders_waiting_counts_only_orders_the_client_can_answer(self):
        """Lead's decision: leave out low balance orders, block orders and orders the bot sends itself."""
        h = self.auth()
        markets = {m["market"]: m for m in self.client.get("/v1/home", headers=h).json()["markets"]}
        for name, m in markets.items():
            orders = self.client.get("/v1/orders", params={"market": name, "state": "waiting"}, headers=h).json()["orders"]
            expected = len([o for o in orders if not o["low_balance"] and o["news_result"] != "block" and o["needs_confirm"]])
            self.assertEqual(m["orders_waiting"], expected, name)
        waiting = self.client.get("/v1/orders", params={"state": "waiting"}, headers=h).json()["orders"]
        self.assertTrue(any(o["low_balance"] for o in waiting), "fake data must hold a low balance order")
        self.assertTrue(any(o["news_result"] == "block" for o in waiting), "fake data must hold a waiting block order")
        self.assertTrue(any(not o["needs_confirm"] for o in waiting), "fake data must hold a waiting order the bot sends itself")
        self.assertEqual(markets["dse"]["orders_waiting"], 2)  # DEMOA (buy) and DEMOC (sell)
        self.assertEqual(markets["us"]["orders_waiting"], 0)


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

    def test_dates_that_do_not_exist_give_422(self):
        h = self.auth()
        for bad in ("2026-99-99", "2026-02-30", "2026-13-01", "2026-00-10", "0000-01-01"):
            with self.subTest(date=bad):
                self.assert_error(self.client.get("/v1/orders", params={"date": bad}, headers=h), 422, "invalid")

    def test_a_real_leap_day_is_accepted(self):
        r = self.client.get("/v1/orders", params={"date": "2028-02-29"}, headers=self.auth())
        self.assertEqual((r.status_code, r.json()), (200, {"orders": []}))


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


class CryptoStore(FakeStore):
    """A crypto order has a fractional quantity. The contract asks for whole numbers for shares only."""

    def __init__(self, now):
        super().__init__(now)
        self._orders.append(fake_store._order(
            "binance", "USDT", "2026-12-29", "DEMOX", "BUY", qty=0.015, close=40000.0, available=900.0,
            needs_confirm=False))
        self._orders.append(fake_store._order(
            "binance", "USDT", "2026-12-28", "DEMOY", "BUY", state="filled", qty=0.5, close=2000.0, available=1200.0,
            needs_confirm=False, filled_qty=0.25, filled_price=2001.5))


class TestFractionalQuantities(unittest.TestCase):
    def setUp(self):
        self.clock = Clock()
        self.app = create_app(load_settings(good_env()), CryptoStore(self.clock), now=self.clock)
        self.client = TestClient(self.app)
        self.h = {"Authorization": "Bearer " + self.client.post(
            "/v1/login", json={"username": USER, "password": PASSWORD}).json()["token"]}

    def test_fractional_quantities_are_served_not_a_500(self):
        r = self.client.get("/v1/orders", params={"market": "binance"}, headers=self.h)
        self.assertEqual(r.status_code, 200, r.text)
        by = {o["symbol"]: o for o in r.json()["orders"]}
        self.assertEqual(by["DEMOX"]["suggested_qty"], 0.015)
        self.assertEqual(by["DEMOY"]["filled_qty"], 0.25)

    def test_fractional_quantities_in_the_detail(self):
        r = self.client.get("/v1/orders/binance-2026-12-29-DEMOX-BUY", headers=self.h)
        self.assertEqual((r.status_code, r.json()["suggested_qty"]), (200, 0.015))

    def test_whole_share_quantities_stay_whole_numbers(self):
        r = self.client.get("/v1/orders/dse-2026-12-29-DEMOA-BUY", headers=self.h)
        self.assertIn('"suggested_qty":30,', r.text.replace(" ", ""))
        self.assertIn('"filled_qty":0,', r.text.replace(" ", ""))


class TestErrorsAndRoutes(AppCase):
    def test_unknown_path_uses_the_error_shape(self):
        self.assert_error(self.client.get("/nothing-here"), 404, "not_found")

    def test_wrong_method_uses_the_error_shape(self):
        r = self.client.post("/health")
        self.assertEqual(r.status_code, 405)
        self.assertEqual(set(r.json()), {"error"})

    def test_paths_that_are_not_in_the_contract_do_not_exist(self):
        h = self.auth()
        for method, path in (("GET", "/v1/admin"), ("POST", "/v1/mode"), ("POST", "/v1/api-key"),
                             ("POST", "/v1/loss-limit"), ("PUT", "/v1/capital-limit")):
            with self.subTest(path=path):
                self.assertIn(self.client.request(method, path, headers=h).status_code, (404, 405))


class TestLogoutRemovesThePhone(AppCase):
    """POST /v1/logout with an installation_id: that phone gets no more notifications."""

    def setUp(self):
        super().setUp()
        self.store = FakeStore(self.clock)
        self.client = TestClient(create_app(self.settings, self.store, now=self.clock))
        self.store.register_device("phone-a", "android")
        self.store.register_device("phone-b", "android")

    def phones(self):
        return sorted(i for i, _ in self.store._devices)

    def logout(self, body=None, token=None):
        token = token or self.token()
        r = self.client.post("/v1/logout", headers={"Authorization": f"Bearer {token}"}, **({"json": body} if body is not None else {}))
        return r, token

    def test_the_named_phone_is_removed_and_the_other_stays(self):
        r, token = self.logout({"installation_id": "phone-a"})
        self.assertEqual((r.status_code, r.json()), (200, {"logged_out": True}))
        self.assertEqual(self.phones(), ["phone-b"])
        self.assertEqual(self.client.get("/v1/home", headers={"Authorization": f"Bearer {token}"}).status_code, 401)

    def test_without_a_body_or_an_id_no_phone_is_removed(self):
        for body in (None, {}, {"installation_id": None}):
            with self.subTest(body=body):
                self.assertEqual(self.logout(body)[0].status_code, 200)
                self.assertEqual(self.phones(), ["phone-a", "phone-b"])

    def test_an_unknown_id_answers_the_same_and_still_cancels_the_token(self):
        r, token = self.logout({"installation_id": "nobody"})
        self.assertEqual((r.status_code, r.json()), (200, {"logged_out": True}))
        self.assertEqual(self.phones(), ["phone-a", "phone-b"])
        self.assertEqual(self.client.get("/v1/home", headers={"Authorization": f"Bearer {token}"}).status_code, 401)

    def test_registering_again_brings_the_phone_back(self):
        self.logout({"installation_id": "phone-a"})
        self.store.register_device("phone-a", "android")
        self.assertEqual(self.phones(), ["phone-a", "phone-b"])

    def test_without_a_token_no_phone_is_removed(self):
        r = self.client.post("/v1/logout", json={"installation_id": "phone-a"})
        self.assert_error(r, 401, "unauthorized")
        self.assertEqual(self.phones(), ["phone-a", "phone-b"])

    def test_the_id_is_never_logged(self):
        with self.assertLogs(level="DEBUG") as logs:
            logging.getLogger("tradebot.server").debug("start")
            self.logout({"installation_id": "secret-phone-id"})
            self.logout({"installation_id": "secret-phone-id" + "x" * 300})
        self.assertNotIn("secret-phone-id", "\n".join(l for l in logs.output if "HTTP Request" not in l))


class TestLogout(AppCase):
    def bearer(self, token):
        return {"Authorization": f"Bearer {token}"}

    def test_logout_answers_and_the_old_token_gets_401_everywhere(self):
        token = self.token()
        r = self.client.post("/v1/logout", headers=self.bearer(token))
        self.assertEqual((r.status_code, r.json()), (200, {"logged_out": True}))
        for method, path in (("GET", "/v1/home"), ("GET", "/v1/orders"), ("GET", "/v1/positions"),
                             ("POST", "/v1/logout"), ("GET", "/v1/news")):
            with self.subTest(path=path):
                self.assert_error(self.client.request(method, path, headers=self.bearer(token)), 401, "unauthorized")

    def test_a_new_login_works_after_logout(self):
        old = self.token()
        self.client.post("/v1/logout", headers=self.bearer(old))
        new = self.token()
        self.assertEqual(self.client.get("/v1/home", headers=self.bearer(new)).status_code, 200)
        self.assertEqual(self.client.get("/v1/home", headers=self.bearer(old)).status_code, 401)

    def test_logout_needs_a_token(self):
        self.assert_error(self.client.post("/v1/logout"), 401, "unauthorized")
        self.assert_error(self.client.post("/v1/logout", headers=self.bearer("junk")), 401, "unauthorized")

    def test_logout_needs_no_body(self):
        r = self.client.post("/v1/logout", headers=self.bearer(self.token()))
        self.assertEqual(r.status_code, 200)

    def test_logging_out_one_phone_keeps_the_other_logged_in(self):
        # Same second, same user: the two tokens must still be different tokens.
        phone_a, phone_b = self.token(), self.token()
        self.assertNotEqual(phone_a, phone_b)
        self.client.post("/v1/logout", headers=self.bearer(phone_a))
        self.assertEqual(self.client.get("/v1/home", headers=self.bearer(phone_a)).status_code, 401)
        self.assertEqual(self.client.get("/v1/home", headers=self.bearer(phone_b)).status_code, 200)

    def test_parallel_logouts_of_one_token_leave_it_revoked_and_never_crash(self):
        token = self.token()
        with ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(lambda _: self.client.post("/v1/logout", headers=self.bearer(token)).status_code,
                                  range(16)))
        self.assertGreaterEqual(codes.count(200), 1)
        self.assertEqual(self.client.get("/v1/home", headers=self.bearer(token)).status_code, 401)
        self.assertTrue(all(c in (200, 401) for c in codes))

    def test_a_token_without_an_id_is_refused(self):
        now = int(self.clock().timestamp())
        old_style = jwt.encode({"sub": USER, "iat": now, "exp": now + 3600}, SECRET, algorithm="HS256")
        self.assert_error(self.client.get("/v1/home", headers=self.bearer(old_style)), 401, "unauthorized")

    def test_the_revoked_list_forgets_a_token_after_its_own_expiry(self):
        revoked = auth.RevokedTokens()
        t = self.clock()
        revoked.revoke("a", t + timedelta(hours=8), t)
        self.assertTrue(revoked.contains("a"))
        revoked.revoke("b", t + timedelta(hours=16), t + timedelta(hours=9))
        self.assertFalse(revoked.contains("a"))
        self.assertTrue(revoked.contains("b"))
        self.assertEqual(len(revoked), 1)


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
