"""The server reads the book of a market with a broker (as tradebot_server), and may not write the broker's orders."""
import unittest

import psycopg
from fastapi.testclient import TestClient

import test_broker_fills as bf
import testdb
from test_server import PASSWORD, USER, Clock, good_env
from server import app as server_app


class TestTheServerWithABrokerBook(bf.Base):
    def setUp(self):
        super().setUp()
        clock = Clock()
        env = good_env(TRADEBOT_DATA="real", API_DATABASE_URL=testdb.as_user("tradebot_server"))
        self.client = TestClient(server_app.create_app_from_env(env, now=clock), raise_server_exceptions=False)
        token = self.client.post("/v1/login", json={"username": USER, "password": PASSWORD}).json()["token"]
        self.headers = {"Authorization": f"Bearer {token}"}

    def get(self, path):
        r = self.client.get(path, headers=self.headers)
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()

    def positions(self):
        return {p["symbol"]: p["qty"] for p in self.get("/v1/positions")["positions"] if p["market"] == "dse"}

    def test_positions_and_home_of_a_broker_book_that_holds_shares(self):
        held = self.holding()
        self.assertEqual(len(held), 3)
        self.assertEqual(self.positions(), held)
        self.assertIn("dse", [m["market"] for m in self.get("/v1/home")["markets"]])

    def test_fills_that_no_daily_run_has_taken_yet_are_counted(self):
        self.daily("2026-12-14")
        self.execute("2026-12-15")
        self.fill_all()
        self.execute("2026-12-15", "09:45")
        self.assertEqual(self.positions(), {r["symbol"]: r["filled_qty"] for r in self.rows("filled")})
        self.assertEqual(len(self.positions()), 3)
        self.get("/v1/home")

    def test_the_server_reads_the_broker_orders_and_cannot_write_them(self):
        self.holding()
        with testdb.connect(testdb.as_user("tradebot_server")) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM tradebot.broker_orders").fetchone()[0], 3)
            for statement in ("UPDATE tradebot.broker_orders SET filled_qty = 0",
                              "INSERT INTO tradebot.broker_orders (client_order_id, market, mode, symbol, side, qty, "
                              "limit_price, state) VALUES ('x', 'dse', 'paper', 'S00', 'BUY', 1, 1, 'sending')",
                              "DELETE FROM tradebot.broker_orders"):
                with self.assertRaises(psycopg.errors.InsufficientPrivilege, msg=statement):
                    c.execute(statement)


if __name__ == "__main__":
    unittest.main()
