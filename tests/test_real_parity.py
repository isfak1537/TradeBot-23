"""P5 tests: the same tests that check the FakeStore, run again against the real database.

The invented data of FakeStore is written into a fresh test database through the bot's own records functions. Then
every test of tests/test_server_actions.py runs against RealStore. If the two stores ever disagree, a test fails here.
The database is used as the user tradebot_server, as in real use.
"""
import os
import sys
import unittest

from fastapi.testclient import TestClient

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import testdb  # noqa: E402
import tests.test_server_actions as base  # noqa: E402
from tests.test_server import Clock, USER, good_env  # noqa: E402
from server import app as server_app, fake_store  # noqa: E402
from server.config import load_settings  # noqa: E402

SIGNAL_KEYS = ("id", "market", "currency", "trade_date", "symbol", "side", "suggested_qty", "last_close", "low_balance",
               "available", "one_share_cost", "state", "news_result", "needs_confirm", "reason", "news_reason",
               "news_checked")
CHECKS = ("backtest", "paper_run", "client_approval", "legal_opinion", "order_route", "limits_armed")


def seed(rec, clock, halted=()):
    """Write the invented FakeStore data the way the bot writes its own."""
    for name, v in fake_store._MARKETS.items():
        rec.put_safety({"market": name, "currency": v["currency"], "mode": "paper", "requested_mode": "paper",
                        "checks": [{"id": c, "ok": c == "limits_armed"} for c in CHECKS],
                        "daily_loss_limit_pct": 5.0, "total_loss_limit_pct": 20.0, "stop_value": v["stop_value"],
                        "capital_used": 0.0, "paper_days": v["paper_days"], "paper_days_required": 20})
        start = v["start_value"]
        rec.put_equity(name, "paper", "paper", "2026-12-27", start * 1.002, v["cash"], start, without=start * 1.0015)
        rec.put_equity(name, "paper", "paper", "2026-12-28", v["value"], v["cash"], start, without=v["value"] - 150.0)
        held = {p["symbol"]: {"qty": p["qty"], "px": p["avg_price"], "d": p["bought_on"], "k": 0}
                for p in fake_store._POSITIONS if p["market"] == name}
        rec.put_state(name, {"cash": v["cash"], "peak": v["value"], "equity": v["value"], "halted": name in halted,
                             "positions": held, "pending": [], "k": 5, "last_date": "2026-12-28", "funded": start,
                             "last_close": {p["symbol"]: p["last_close"] for p in fake_store._POSITIONS
                                            if p["market"] == name}})
        run = rec.start_run("daily", name)
        rec.finish_run(run, True, "")
        if v["max_capital"] is not None:
            rec.set_capital_limit(name, v["max_capital"])
    for o in fake_store._orders():
        row = {k: o[k] for k in SIGNAL_KEYS if k in o}
        row.update(mode="paper", signal_date=o["trade_date"], state="waiting")
        rec.add_signal(row)
        rec.set_news(o["id"], o["news_result"], o["news_reason"], o["news_checked"])
        if o["state"] != "waiting":
            rec.set_signal(o["id"], o["state"], o["filled_qty"], o["filled_price"])
        if o["news"]:
            ids = [rec.save_news(o["market"], o["symbol"], dict(n, published=n["published"]), clock()) for n in o["news"]]
            rec.put_decision(o["id"], o["news_result"], o["news_reason"], ids)
        if o["claude_suggestion"]:
            s = o["claude_suggestion"]
            rec.add_suggestion(o["market"], o["symbol"], o["id"], s["stance"], s["text"], s["urls"])
    for n in fake_store._NEWS:
        rec.save_news(n["market"], n["symbol"], {k: n[k] for k in ("headline", "event", "direction", "url", "published")},
                      clock())


class RealMixin:
    """Replaces the setUp of the FakeStore tests: same login, same clock, but the real store and a seeded database."""
    halted = ()

    def setUp(self):
        testdb.need()
        self.rec = testdb.fresh()
        self.addCleanup(self.rec.close)
        self.clock = Clock()
        seed(self.rec, self.clock, self.halted)
        self.env = good_env(TRADEBOT_DATA="real", API_DATABASE_URL=testdb.as_user("tradebot_server"))
        self.settings = load_settings(self.env)
        self.app = server_app.create_app_from_env(self.env, now=self.clock)
        self.client = TestClient(self.app)
        self.hdr = self.auth()


# Tests that build a FakeStore by hand cannot run on the real one; real_store has its own tests for them.
SKIP = {"test_resume_from_halted", "test_every_change_is_kept_with_its_time"}


def safety_needs_a_known_market(self):
    """Same as the FakeStore test, except that cse is a real market of the config: it has no run yet, so it answers
    with the 'before the first run' shape (every check false), not 404."""
    self.assert_error(self.get("/v1/safety"), 422, "invalid")
    self.assert_error(self.get("/v1/safety", params={"market": "nonsense"}), 422, "invalid")
    body = self.get("/v1/safety", params={"market": "cse"}).json()
    self.assertEqual((body["mode"], body["checked_at"], body["stop_value"]), ("off", None, None))
    self.assertFalse(any(c["ok"] for c in body["checks"]))


def make(cls):
    ns = {"__doc__": f"{cls.__name__} on the real database"}
    if hasattr(cls, "test_safety_needs_a_known_market"):
        ns["test_safety_needs_a_known_market"] = safety_needs_a_known_market
    for name in SKIP & set(dir(cls)):
        ns[name] = unittest.skip("builds a FakeStore by hand; tested in test_real_store.py")(lambda self: None)
    return type(f"Real{cls.__name__}", (RealMixin, cls), ns)


RealTestNeedLogin = make(base.TestNeedLogin)
RealTestConfirm = make(base.TestConfirm)
RealTestSkip = make(base.TestSkip)
RealTestStopAndResume = make(base.TestStopAndResume)
RealTestSafetyAndCapitalLimit = make(base.TestSafetyAndCapitalLimit)
RealTestReadOnlyPaths = make(base.TestReadOnlyPaths)

if __name__ == "__main__":
    unittest.main()
