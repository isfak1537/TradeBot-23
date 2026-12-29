"""P2 tests: the answers the client sends (confirm, skip, stop, resume, capital limit) and the read-only paths.

All data is invented (FakeStore). Order ids used here:
  dse-2026-12-29-DEMOA-BUY waiting buy        dse-2026-12-29-DEMOB-BUY low balance buy
  dse-2026-12-29-DEMOC-SELL waiting sell      dse-2026-12-29-DEMOD-BUY blocked by news
  dse-2026-12-28-DEMOE-BUY placed             dse-2026-12-28-DEMOF-BUY filled
  dse-2026-12-28-DEMOG-SELL skipped           dse-2026-12-27-DEMOH-BUY expired
  us-2026-12-28-DEMOI-BUY rejected            us-2026-12-29-DEMOL-BUY waiting, the bot sends it itself
"""
import io
import logging
import os
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from tests.test_server import DETAIL_KEYS, PASSWORD, SECRET, AppCase  # noqa: E402
from server.app import create_app  # noqa: E402
from server.fake_store import FakeStore  # noqa: E402

A = "dse-2026-12-29-DEMOA-BUY"
B_LOW = "dse-2026-12-29-DEMOB-BUY"
C_SELL = "dse-2026-12-29-DEMOC-SELL"
D_BLOCK = "dse-2026-12-29-DEMOD-BUY"
E_PLACED = "dse-2026-12-28-DEMOE-BUY"
F_FILLED = "dse-2026-12-28-DEMOF-BUY"
G_SKIPPED = "dse-2026-12-28-DEMOG-SELL"
H_EXPIRED = "dse-2026-12-27-DEMOH-BUY"
I_REJECTED = "us-2026-12-28-DEMOI-BUY"
L_BOT = "us-2026-12-29-DEMOL-BUY"
DSE_WAITING = {A, B_LOW, C_SELL, D_BLOCK}


class ActionCase(AppCase):
    def setUp(self):
        super().setUp()
        self.hdr = self.auth()

    def get(self, path, **kw):
        return self.client.get(path, headers=self.hdr, **kw)

    def post(self, path, body=None):
        return self.client.post(path, json=body, headers=self.hdr)

    def confirm(self, order_id, body):
        return self.post(f"/v1/orders/{order_id}/confirm", body)

    def skip(self, order_id, body=None):
        return self.post(f"/v1/orders/{order_id}/skip", {} if body is None else body)

    def order(self, order_id):
        r = self.get(f"/v1/orders/{order_id}")
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def home(self, market):
        return next(m for m in self.get("/v1/home").json()["markets"] if m["market"] == market)

    def states(self, market="dse"):
        return {o["id"]: o["state"] for o in self.get("/v1/orders", params={"market": market}).json()["orders"]}


class TestNeedLogin(ActionCase):
    def test_every_new_path_refuses_a_missing_or_bad_token(self):
        calls = [
            ("post", f"/v1/orders/{A}/confirm", {"state": "placed"}),
            ("post", f"/v1/orders/{A}/skip", {}),
            ("post", "/v1/stop", {"market": "dse"}),
            ("post", "/v1/resume", {"market": "dse"}),
            ("get", "/v1/safety?market=dse", None),
            ("post", "/v1/capital-limit", {"market": "dse", "max_capital": 5000, "password": PASSWORD}),
            ("get", "/v1/positions", None),
            ("get", "/v1/news", None),
            ("get", "/v1/results?market=dse", None),
            ("post", "/v1/devices", {"installation_id": "example-id", "platform": "android"}),
        ]
        for method, path, body in calls:
            for headers in ({}, {"Authorization": "Bearer nonsense"}):
                with self.subTest(path=path, headers=bool(headers)):
                    r = self.client.request(method.upper(), path, json=body, headers=headers)
                    self.assert_error(r, 401, "unauthorized")

    def test_an_expired_token_is_refused_on_a_new_path(self):
        self.clock.advance(hours=8, seconds=1)
        self.assert_error(self.post(f"/v1/orders/{A}/skip", {}), 401, "unauthorized")


class TestConfirm(ActionCase):
    def test_placed_changes_the_state_and_returns_the_full_order(self):
        r = self.confirm(A, {"state": "placed"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(set(r.json()), DETAIL_KEYS)
        self.assertEqual(r.json()["state"], "placed")
        self.assertEqual(self.states()[A], "placed")

    def test_the_waiting_count_drops_after_an_answer(self):
        before = self.home("dse")["orders_waiting"]
        self.confirm(A, {"state": "placed"})
        self.assertEqual(self.home("dse")["orders_waiting"], before - 1)

    def test_the_same_placed_twice_is_safe(self):
        first = self.confirm(A, {"state": "placed"})
        second = self.confirm(A, {"state": "placed"})
        self.assertEqual((first.status_code, second.status_code), (200, 200))
        self.assertEqual(first.json(), second.json())

    def test_filled_records_the_real_quantity_and_price(self):
        r = self.confirm(A, {"state": "filled", "qty": 30, "price": 331.5})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["state"], r.json()["filled_qty"], r.json()["filled_price"]), ("filled", 30, 331.5))

    def test_the_same_filled_twice_never_adds(self):
        body = {"state": "filled", "qty": 30, "price": 331.5}
        self.confirm(A, body)
        r = self.confirm(A, body)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["filled_qty"], 30)

    def test_a_part_fill_is_replaced_by_the_next_call(self):
        self.confirm(A, {"state": "filled", "qty": 10, "price": 330.0})
        self.assertEqual(self.order(A)["filled_qty"], 10)
        r = self.confirm(A, {"state": "filled", "qty": 30, "price": 331.0})
        self.assertEqual((r.json()["filled_qty"], r.json()["filled_price"]), (30, 331.0))
        r = self.confirm(A, {"state": "filled", "qty": 12, "price": 332.0})
        self.assertEqual(r.json()["filled_qty"], 12)  # replaced, not 42

    def test_placed_then_filled_works(self):
        self.confirm(A, {"state": "placed"})
        r = self.confirm(A, {"state": "filled", "qty": 5, "price": 330.0})
        self.assertEqual(r.json()["state"], "filled")

    def test_placed_after_filled_is_refused(self):
        self.confirm(A, {"state": "filled", "qty": 5, "price": 330.0})
        self.assert_error(self.confirm(A, {"state": "placed"}), 409, "not_allowed")
        self.assertEqual(self.order(A)["state"], "filled")

    def test_a_late_fill_after_skipped_is_accepted(self):
        self.assertEqual(self.skip(A).status_code, 200)
        r = self.confirm(A, {"state": "filled", "qty": 30, "price": 331.5})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["state"], "filled")

    def test_a_late_fill_after_expired_is_accepted(self):
        r = self.confirm(H_EXPIRED, {"state": "filled", "qty": 12, "price": 64.0})
        self.assertEqual((r.status_code, r.json()["state"]), (200, "filled"))

    def test_placed_after_skipped_or_expired_is_refused(self):
        self.skip(A)
        self.assert_error(self.confirm(A, {"state": "placed"}), 409, "not_allowed")
        self.assert_error(self.confirm(H_EXPIRED, {"state": "placed"}), 409, "not_allowed")

    def test_a_blocked_order_cannot_be_placed(self):
        self.assert_error(self.confirm(D_BLOCK, {"state": "placed"}), 409, "not_allowed")
        self.assertEqual(self.order(D_BLOCK)["state"], "waiting")

    def test_a_client_who_bought_a_blocked_share_anyway_can_report_it_filled(self):
        r = self.confirm(D_BLOCK, {"state": "filled", "qty": 10, "price": 75.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["state"], r.json()["filled_qty"], r.json()["filled_price"]), ("filled", 10, 75.0))
        self.assertEqual(self.order(D_BLOCK)["news_result"], "block")  # the news result does not change

    def test_an_order_the_bot_sends_itself_cannot_be_confirmed(self):
        for body in ({"state": "placed"}, {"state": "filled", "qty": 4, "price": 60.0}):
            with self.subTest(body=body):
                self.assert_error(self.confirm(L_BOT, body), 409, "not_allowed")
        self.assert_error(self.confirm(I_REJECTED, {"state": "placed"}), 409, "not_allowed")

    def test_a_low_balance_order_is_listed_and_can_be_confirmed(self):
        listed = next(o for o in self.get("/v1/orders").json()["orders"] if o["id"] == B_LOW)
        self.assertEqual((listed["low_balance"], listed["suggested_qty"], listed["state"]), (True, 0, "waiting"))
        r = self.confirm(B_LOW, {"state": "filled", "qty": 1, "price": 540.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual((r.json()["state"], r.json()["filled_qty"], r.json()["suggested_qty"]), ("filled", 1, 0))

    def test_an_unknown_order_gives_404(self):
        self.assert_error(self.confirm("dse-1999-01-01-NOPE-BUY", {"state": "placed"}), 404, "not_found")

    def test_bad_bodies_give_422_and_change_nothing(self):
        bad = [
            {}, {"state": "skipped"}, {"state": "nonsense"},
            {"state": "filled"}, {"state": "filled", "qty": 5}, {"state": "filled", "price": 330.0},
            {"state": "filled", "qty": 0, "price": 330.0}, {"state": "filled", "qty": -3, "price": 330.0},
            {"state": "filled", "qty": 5, "price": 0}, {"state": "filled", "qty": 5, "price": -1.5},
            {"state": "filled", "qty": "5", "price": 330.0}, {"state": "filled", "qty": 5, "price": "330"},
            {"state": "filled", "qty": True, "price": 330.0}, {"state": "filled", "qty": None, "price": 330.0},
            {"state": "filled", "qty": 30.5, "price": 330.0},  # a share is whole
            {"state": "placed", "qty": 5, "price": 330.0},
        ]
        for body in bad:
            with self.subTest(body=body):
                self.assert_error(self.confirm(A, body), 422, "invalid")
        self.assertEqual(self.order(A)["state"], "waiting")

    def test_huge_numbers_give_422_not_a_crash(self):
        huge = [10 ** 400, -(10 ** 400), 1e300, 1e10]
        for field in ("qty", "price"):
            for big in huge:
                body = {"state": "filled", "qty": 5, "price": 330.0, field: big}
                with self.subTest(field=field, big=str(big)[:12]):
                    self.assert_error(self.confirm(A, body), 422, "invalid")
        self.assertEqual(self.order(A)["state"], "waiting")

    def test_infinity_and_nan_as_raw_text_give_422_not_a_crash(self):
        # The JSON library inside the server reads these words as numbers, so send them as raw text.
        for word in (b"Infinity", b"-Infinity", b"NaN"):
            for field in (b"qty", b"price"):
                other = b'"price": 330.0' if field == b"qty" else b'"qty": 5'
                raw = b'{"state": "filled", "' + field + b'": ' + word + b", " + other + b"}"
                with self.subTest(field=field, word=word):
                    r = self.client.post(f"/v1/orders/{A}/confirm", content=raw,
                                         headers={**self.hdr, "Content-Type": "application/json"})
                    self.assert_error(r, 422, "invalid")
        for word in (b"Infinity", b"NaN"):
            raw = b'{"market": "dse", "max_capital": ' + word + b', "password": "wrong-password-123"}'
            r = self.client.post("/v1/capital-limit", content=raw, headers={**self.hdr, "Content-Type": "application/json"})
            self.assert_error(r, 422, "invalid")

    def test_a_number_with_thousands_of_digits_gives_422_not_a_crash(self):
        raw = b'{"state": "filled", "qty": ' + b"9" * 5000 + b', "price": 330.0}'
        r = self.client.post(f"/v1/orders/{A}/confirm", content=raw,
                             headers={**self.hdr, "Content-Type": "application/json"})
        self.assertIn(r.status_code, (400, 422), r.text)
        self.assertEqual(self.order(A)["state"], "waiting")

    def test_the_largest_accepted_qty_and_price_still_work(self):
        r = self.confirm(A, {"state": "filled", "qty": 1_000_000_000, "price": 1_000_000_000.0})
        self.assertEqual(r.status_code, 200, r.text)

    def test_a_whole_number_sent_as_a_float_is_accepted_and_stays_whole(self):
        r = self.confirm(A, {"state": "filled", "qty": 30.0, "price": 330.0})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertIn('"filled_qty":30,', r.text.replace(" ", ""))

    def test_crypto_may_be_filled_with_a_fraction(self):
        store = FakeStore(self.clock)
        coin = dict(store._orders[0], id="binance-2026-12-29-DEMOX-BUY", market="binance", symbol="DEMOX", currency="USDT")
        store._orders.append(coin)
        client = TestClient(create_app(self.settings, store, now=self.clock))
        r = client.post(f"/v1/orders/{coin['id']}/confirm", json={"state": "filled", "qty": 0.015, "price": 60000.5},
                        headers=self.hdr)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["filled_qty"], 0.015)

    def test_parallel_answers_to_one_order_leave_it_consistent(self):
        def call(i):
            body = {"state": "placed"} if i % 2 else {"state": "filled", "qty": 10, "price": 330.0}
            return self.confirm(A, body).status_code

        with ThreadPoolExecutor(max_workers=16) as pool:
            codes = list(pool.map(call, range(40)))
        self.assertTrue(set(codes) <= {200, 409}, codes)
        final = self.order(A)
        self.assertEqual(final["state"], "filled")
        self.assertEqual(final["filled_qty"], 10)


class TestSkip(ActionCase):
    def test_skip_sets_the_state_and_returns_the_full_order(self):
        r = self.skip(A, {"reason": "Price moved too much"})
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(set(r.json()), DETAIL_KEYS)
        self.assertEqual(r.json()["state"], "skipped")
        self.assertEqual(self.states()[A], "skipped")

    def test_the_reason_is_optional(self):
        self.assertEqual(self.post(f"/v1/orders/{A}/skip", None).status_code, 200)

    def test_skip_on_a_filled_order_means_I_did_not_buy_or_sell(self):
        self.assertEqual(self.order(F_FILLED)["state"], "filled")
        r = self.skip(F_FILLED, {"reason": "I did not buy it after all"})
        self.assertEqual(r.status_code, 200, r.text)
        o = r.json()
        self.assertEqual((o["state"], o["filled_qty"], o["filled_price"]), ("skipped", 0, None))
        self.assertEqual(self.order(F_FILLED)["state"], "skipped")

    def test_skip_on_a_filled_order_needs_no_reason_and_twice_is_safe(self):
        self.assertEqual(self.post(f"/v1/orders/{F_FILLED}/skip", None).status_code, 200)
        r = self.skip(F_FILLED)
        self.assertEqual((r.status_code, r.json()["filled_qty"], r.json()["filled_price"]), (200, 0, None))

    def test_a_later_fill_counts_again_and_replaces_the_values(self):
        self.skip(F_FILLED)
        r = self.confirm(F_FILLED, {"state": "filled", "qty": 7, "price": 55.5})
        self.assertEqual((r.status_code, r.json()["state"], r.json()["filled_qty"], r.json()["filled_price"]),
                         (200, "filled", 7, 55.5))

    def test_a_filled_order_that_the_bot_sends_itself_still_cannot_be_skipped(self):
        # An order with needs_confirm false is the broker's word, not the client's answer.
        self.assert_error(self.skip(L_BOT), 409, "not_allowed")

    def test_skip_twice_is_safe(self):
        self.assertEqual(self.skip(A).status_code, 200)
        self.assertEqual(self.skip(A).status_code, 200)

    def test_an_order_the_bot_sends_itself_cannot_be_skipped(self):
        self.assert_error(self.skip(L_BOT), 409, "not_allowed")
        self.assert_error(self.skip(I_REJECTED), 409, "not_allowed")

    def test_unknown_order_and_bad_reason(self):
        self.assert_error(self.skip("dse-1999-01-01-NOPE-BUY"), 404, "not_found")
        self.assert_error(self.skip(A, {"reason": "x" * 501}), 422, "invalid")
        self.assert_error(self.skip(A, {"reason": 5}), 422, "invalid")

    def test_the_waiting_count_drops(self):
        before = self.home("dse")["orders_waiting"]
        self.skip(A)
        self.assertEqual(self.home("dse")["orders_waiting"], before - 1)


class TestStopAndResume(ActionCase):
    def stop(self, market="dse"):
        return self.post("/v1/stop", {"market": market})

    def resume(self, market="dse", password=None):
        body = {"market": market}
        if password is not None:
            body["password"] = password
        return self.post("/v1/resume", body)

    def test_stop_one_market(self):
        r = self.stop("dse")
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual((body["market"], body["stopped"]), ("dse", True))
        self.assertEqual(body["undo_until"], "2026-12-28T15:02:30+06:00")  # 30 seconds after the fake clock
        self.assertEqual(set(body), {"market", "stopped", "undo_until"})
        self.assertTrue(self.home("dse")["stopped"])
        self.assertFalse(self.home("us")["stopped"])

    def test_stop_expires_waiting_orders_and_nothing_else(self):
        self.stop("dse")
        states = self.states("dse")
        for oid in DSE_WAITING:
            self.assertEqual(states[oid], "expired", oid)
        self.assertEqual(states[E_PLACED], "placed")
        self.assertEqual(states[F_FILLED], "filled")
        self.assertEqual(states[G_SKIPPED], "skipped")
        self.assertEqual(self.home("dse")["orders_waiting"], 0)
        self.assertEqual(self.states("us")[L_BOT], "waiting")  # another market is untouched

    def test_stop_all(self):
        r = self.stop("all")
        self.assertEqual((r.status_code, r.json()["market"], r.json()["stopped"]), (200, "all", True))
        self.assertTrue(self.home("dse")["stopped"] and self.home("us")["stopped"])
        self.assertEqual(self.states("us")[L_BOT], "expired")

    def test_stop_twice_keeps_the_first_undo_time(self):
        first = self.stop().json()["undo_until"]
        self.clock.advance(seconds=10)
        self.assertEqual(self.stop().json()["undo_until"], first)

    def test_bad_stop_bodies(self):
        for body in ({}, {"market": "nonsense"}, {"market": ""}, {"market": None}):
            with self.subTest(body=body):
                self.assert_error(self.post("/v1/stop", body), 422, "invalid")

    def test_undo_within_30_seconds_needs_no_password_and_brings_the_orders_back(self):
        self.stop()
        self.clock.advance(seconds=29)
        r = self.resume()
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json(), {"market": "dse", "stopped": False, "halted": False})
        states = self.states()
        for oid in DSE_WAITING:
            self.assertEqual(states[oid], "waiting", oid)
        self.assertFalse(self.home("dse")["stopped"])
        self.assertEqual(self.home("dse")["orders_waiting"], 2)

    def test_undo_brings_back_only_the_orders_the_stop_expired(self):
        self.stop()
        self.skip(A)  # the client answered one of them in the meantime
        self.resume()
        states = self.states()
        self.assertEqual(states[A], "skipped")
        self.assertEqual(states[B_LOW], "waiting")
        self.assertEqual(states[H_EXPIRED], "expired")  # expired before the stop, stays expired

    def test_after_30_seconds_a_password_is_needed(self):
        self.stop()
        self.clock.advance(seconds=31)
        self.assert_error(self.resume(), 422, "invalid")
        self.assertTrue(self.home("dse")["stopped"])

    def test_resume_with_the_right_password_after_the_undo_time_keeps_orders_expired(self):
        self.stop()
        self.clock.advance(seconds=31)
        r = self.resume(password=PASSWORD)
        self.assertEqual((r.status_code, r.json()["stopped"]), (200, False))
        self.assertFalse(self.home("dse")["stopped"])
        self.assertEqual(self.states()[A], "expired")  # the bot decides again on its next run

    def test_resume_with_a_wrong_password_gives_401(self):
        self.stop()
        self.clock.advance(seconds=31)
        self.assert_error(self.resume(password="wrong-password-123"), 401, "unauthorized")
        self.assertTrue(self.home("dse")["stopped"])

    def test_wrong_passwords_on_resume_count_as_failed_logins(self):
        self.stop()
        self.clock.advance(seconds=31)
        codes = [self.resume(password=f"wrong-password-{i}").status_code for i in range(5)]
        self.assertEqual(codes, [401] * 5)
        self.assert_error(self.resume(password=PASSWORD), 429, "too_many_attempts")  # even the right one is locked
        self.assert_error(self.login(), 429, "too_many_attempts")  # and login shares the same lock

    def test_a_market_that_is_not_stopped_cannot_be_resumed(self):
        self.assert_error(self.resume(password=PASSWORD), 409, "not_allowed")
        self.assert_error(self.resume(), 409, "not_allowed")

    def test_resume_needs_one_known_market(self):
        self.assert_error(self.resume("all", PASSWORD), 422, "invalid")
        self.assert_error(self.resume("nonsense", PASSWORD), 422, "invalid")
        self.assert_error(self.post("/v1/resume", {}), 422, "invalid")

    def test_resume_from_halted(self):
        store = FakeStore(self.clock, halted=("us",))
        client = TestClient(create_app(self.settings, store, now=self.clock))
        home = next(m for m in client.get("/v1/home", headers=self.hdr).json()["markets"] if m["market"] == "us")
        self.assertTrue(home["halted"])
        # a halt has no undo window: the password is always needed
        r = client.post("/v1/resume", json={"market": "us"}, headers=self.hdr)
        self.assert_error(r, 422, "invalid")
        r = client.post("/v1/resume", json={"market": "us", "password": "wrong-password-123"}, headers=self.hdr)
        self.assert_error(r, 401, "unauthorized")
        r = client.post("/v1/resume", json={"market": "us", "password": PASSWORD}, headers=self.hdr)
        self.assertEqual((r.status_code, r.json()), (200, {"market": "us", "stopped": False, "halted": False}))
        home = next(m for m in client.get("/v1/home", headers=self.hdr).json()["markets"] if m["market"] == "us")
        self.assertFalse(home["halted"])

    def test_the_password_is_never_logged(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        root.addHandler(handler)
        old = root.level
        root.setLevel(logging.DEBUG)
        try:
            self.stop()
            self.clock.advance(seconds=31)
            self.resume(password="wrong-password-secret-xyz")
            self.resume(password=PASSWORD)
        finally:
            root.removeHandler(handler)
            root.setLevel(old)
        logged = stream.getvalue()
        for secret in ("wrong-password-secret-xyz", PASSWORD, SECRET):
            self.assertNotIn(secret, logged)


class TestSafetyAndCapitalLimit(ActionCase):
    def limit(self, body):
        return self.post("/v1/capital-limit", body)

    def good(self, **over):
        return dict({"market": "dse", "max_capital": 7000, "password": PASSWORD}, **over)

    def test_safety_has_the_contract_shape(self):
        r = self.get("/v1/safety", params={"market": "dse"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(set(body), {
            "market", "currency", "mode", "requested_mode", "max_capital", "capital_used", "daily_loss_limit_pct",
            "total_loss_limit_pct", "stop_value", "paper_days", "paper_days_required", "checks", "checked_at"})
        self.assertEqual([c["id"] for c in body["checks"]],
                         ["backtest", "paper_run", "client_approval", "legal_opinion", "order_route", "limits_armed"])
        for c in body["checks"]:
            self.assertEqual(set(c), {"id", "ok"})
        self.assertEqual((body["market"], body["currency"], body["mode"]), ("dse", "BDT", "paper"))

    def test_safety_for_a_market_with_no_limit_yet(self):
        body = self.get("/v1/safety", params={"market": "us"}).json()
        self.assertIsNone(body["max_capital"])

    def test_safety_needs_a_known_market(self):
        self.assert_error(self.get("/v1/safety"), 422, "invalid")
        self.assert_error(self.get("/v1/safety", params={"market": "nonsense"}), 422, "invalid")
        self.assert_error(self.get("/v1/safety", params={"market": "cse"}), 404, "not_found")

    def test_the_right_password_changes_the_limit(self):
        r = self.limit(self.good())
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(set(body), {"market", "currency", "max_capital", "changed_at"})
        self.assertEqual((body["market"], body["currency"], body["max_capital"]), ("dse", "BDT", 7000.0))
        self.assertEqual(body["changed_at"], "2026-12-28T15:02:00+06:00")
        self.assertEqual(self.get("/v1/safety", params={"market": "dse"}).json()["max_capital"], 7000.0)

    def test_the_limit_never_changes_the_mode(self):
        before = self.get("/v1/safety", params={"market": "dse"}).json()
        self.limit(self.good(max_capital=1_000_000))
        after = self.get("/v1/safety", params={"market": "dse"}).json()
        self.assertEqual((after["mode"], after["requested_mode"], after["checks"]),
                         (before["mode"], before["requested_mode"], before["checks"]))
        self.assertEqual(self.home("dse")["mode"], "paper")

    def test_a_lower_limit_is_allowed_and_sells_nothing(self):
        self.limit(self.good(max_capital=100))
        self.assertEqual(self.states()[F_FILLED], "filled")
        self.assertEqual(self.get("/v1/safety", params={"market": "dse"}).json()["max_capital"], 100.0)

    def test_every_change_is_kept_with_its_time(self):
        store = FakeStore(self.clock)
        client = TestClient(create_app(self.settings, store, now=self.clock))
        client.post("/v1/capital-limit", json=self.good(max_capital=7000), headers=self.hdr)
        self.clock.advance(minutes=5)
        client.post("/v1/capital-limit", json=self.good(max_capital=3000.5), headers=self.hdr)
        changes = store.capital_changes()
        self.assertEqual([(c["market"], c["old"], c["new"]) for c in changes],
                         [("dse", 5000.0, 7000.0), ("dse", 7000.0, 3000.5)])
        self.assertEqual(changes[1]["at"], "2026-12-28T15:07:00+06:00")

    def test_a_wrong_password_gives_401_and_changes_nothing(self):
        self.assert_error(self.limit(self.good(password="wrong-password-123")), 401, "unauthorized")
        self.assertEqual(self.get("/v1/safety", params={"market": "dse"}).json()["max_capital"], 5000.0)

    def test_wrong_passwords_count_as_failed_logins(self):
        for i in range(5):
            self.assert_error(self.limit(self.good(password=f"wrong-password-{i}")), 401, "unauthorized")
        self.assert_error(self.limit(self.good()), 429, "too_many_attempts")
        self.assertEqual(self.get("/v1/safety", params={"market": "dse"}).json()["max_capital"], 5000.0)

    def test_a_right_password_gives_back_only_its_own_place(self):
        for _ in range(4):
            self.assert_error(self.limit(self.good(password="wrong-password-123")), 401, "unauthorized")
        self.assertEqual(self.limit(self.good()).status_code, 200)  # takes the 5th place and gives it back
        self.assert_error(self.limit(self.good(password="wrong-password-123")), 401, "unauthorized")  # the 5th failure
        self.assert_error(self.limit(self.good()), 429, "too_many_attempts")

    def test_bad_amounts_give_422_before_the_password_is_looked_at(self):
        for amount in (0, -1, -5000.5, "abc", "5000", True, False, None, [5], {"a": 1}, 1e13, 10 ** 400, -(10 ** 400)):
            with self.subTest(amount=amount):
                self.assert_error(self.limit(self.good(max_capital=amount, password="wrong-password-123")), 422, "invalid")
        # none of those counted as a failed login
        self.assertEqual(self.limit(self.good()).status_code, 200)

    def test_the_largest_accepted_limit_still_works(self):
        self.assertEqual(self.limit(self.good(max_capital=10 ** 12)).status_code, 200)
        self.assert_error(self.limit(self.good(max_capital=10 ** 12 + 1)), 422, "invalid")

    def test_missing_fields_and_unknown_markets(self):
        self.assert_error(self.limit({"market": "dse", "max_capital": 5000}), 422, "invalid")
        self.assert_error(self.limit({"market": "dse", "password": PASSWORD}), 422, "invalid")
        self.assert_error(self.limit(self.good(market="nonsense")), 422, "invalid")
        self.assert_error(self.limit(self.good(market="cse")), 404, "not_found")

    def test_the_password_is_never_logged_or_returned(self):
        stream = io.StringIO()
        handler = logging.StreamHandler(stream)
        root = logging.getLogger()
        root.addHandler(handler)
        old = root.level
        root.setLevel(logging.DEBUG)
        try:
            bad = self.limit(self.good(password="wrong-password-secret-xyz"))
            ok = self.limit(self.good())
        finally:
            root.removeHandler(handler)
            root.setLevel(old)
        for secret in ("wrong-password-secret-xyz", PASSWORD, SECRET):
            self.assertNotIn(secret, stream.getvalue())
            self.assertNotIn(secret, bad.text + ok.text)


class TestReadOnlyPaths(ActionCase):
    def test_positions(self):
        r = self.get("/v1/positions")
        self.assertEqual(r.status_code, 200, r.text)
        positions = r.json()["positions"]
        self.assertTrue(positions)
        for p in positions:
            self.assertEqual(set(p), {"market", "currency", "symbol", "qty", "avg_price", "last_close", "bought_on",
                                      "profit", "sell_signal"})
        only = self.get("/v1/positions", params={"market": "us"}).json()["positions"]
        self.assertTrue(only and all(p["market"] == "us" for p in only))
        self.assert_error(self.get("/v1/positions", params={"market": "nonsense"}), 422, "invalid")

    def test_news_and_its_filters(self):
        items = self.get("/v1/news").json()["news"]
        self.assertTrue(items)
        for n in items:
            self.assertEqual(set(n), {"market", "symbol", "headline", "event", "direction", "url", "published",
                                      "checked_at"})
        self.assertTrue(any(n["symbol"] is None for n in items))  # news about the whole market
        dse = self.get("/v1/news", params={"market": "dse"}).json()["news"]
        self.assertTrue(dse and all(n["market"] == "dse" for n in dse))
        sym = dse[0]["symbol"] or next(n["symbol"] for n in dse if n["symbol"])
        got = self.get("/v1/news", params={"symbol": sym}).json()["news"]
        self.assertTrue(got and all(n["symbol"] == sym for n in got))
        self.assertEqual(self.get("/v1/news", params={"symbol": "NOSUCH"}).json(), {"news": []})
        self.assert_error(self.get("/v1/news", params={"market": "nonsense"}), 422, "invalid")

    def test_results(self):
        r = self.get("/v1/results", params={"market": "dse"})
        self.assertEqual(r.status_code, 200, r.text)
        body = r.json()
        self.assertEqual(set(body), {"market", "currency", "mode", "start_value", "value", "change_pct", "trades",
                                     "wins", "max_drawdown_pct", "paper_days", "paper_days_required",
                                     "backtest_passed", "curve"})
        self.assertTrue(body["curve"])
        for point in body["curve"]:
            self.assertEqual(set(point), {"date", "with_news", "without_news"})
        self.assertEqual(body["mode"], "paper")
        self.assert_error(self.get("/v1/results"), 422, "invalid")
        self.assert_error(self.get("/v1/results", params={"market": "cse"}), 404, "not_found")

    def test_devices(self):
        body = {"installation_id": "example-id", "platform": "android"}
        for _ in range(2):  # registering the same phone twice is safe
            r = self.post("/v1/devices", body)
            self.assertEqual((r.status_code, r.json()), (200, {"registered": True}))
        self.assertEqual(self.post("/v1/devices", {"installation_id": "x", "platform": "ios"}).status_code, 200)
        for bad in ({}, {"installation_id": "", "platform": "android"}, {"installation_id": "x" * 257, "platform": "android"},
                    {"installation_id": "x", "platform": "web"}, {"installation_id": 5, "platform": "ios"},
                    {"installation_id": "x"}):
            with self.subTest(body=bad):
                self.assert_error(self.post("/v1/devices", bad), 422, "invalid")


if __name__ == "__main__":
    unittest.main()
