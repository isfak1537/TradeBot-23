"""Bonus shares: the events the lead enters, how they are stored, and the adjusted prices (task L11)."""
import json
import os
import sys
import tempfile
import unittest

import pandas as pd
import psycopg

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import events, records  # noqa: E402
from tests import testdb  # noqa: E402

LINK = "https://old.dsebd.org/old_news.php?inst=CITYBANK&criteria=3&archive=news"


def raw(**change):
    item = {"market": "dse", "symbol": "CITYBANK", "kind": "bonus", "percent": 12.5,
            "first_day": "2025-05-24", "credit_date": "2025-08-10", "link": LINK}
    item.update(change)
    return {k: v for k, v in item.items() if v is not ...}


class TestCheck(unittest.TestCase):
    def refused(self, word, **change):
        with self.assertRaises(events.Refused) as e:
            events.check(raw(**change))
        self.assertIn(word, str(e.exception))

    def test_a_bonus_is_read_as_a_ratio(self):
        self.assertEqual(events.check(raw()), {
            "market": "dse", "symbol": "CITYBANK", "kind": "bonus", "ratio": 0.125,
            "first_day": "2025-05-24", "credit_date": "2025-08-10", "link": LINK})

    def test_the_credit_date_may_be_missing(self):
        self.assertIsNone(events.check(raw(credit_date=...))["credit_date"])
        self.assertIsNone(events.check(raw(credit_date=None))["credit_date"])

    def test_no_event_for_a_share(self):
        got = events.check(raw(kind="none", percent=..., credit_date=..., link=...))
        self.assertEqual((got["kind"], got["ratio"], got["link"]), ("none", None, None))
        self.refused("percent", kind="none", credit_date=...)
        self.refused("credit_date", kind="none", percent=...)

    def test_rights_splits_and_cash_are_refused(self):
        for kind, word in (("rights", "not built"), ("split", "not built"), ("cash", "not built"), ("gift", "bonus")):
            self.refused(word, kind=kind)

    def test_only_dse_and_cse(self):
        for market in ("us", "binance", "nyse"):
            self.refused("dse and cse", market=market)

    def test_the_percent(self):
        for bad in (0, -5, 101, "12.5", True, float("nan"), float("inf"), None, ...):
            self.refused("percent", percent=bad)
        self.assertEqual(events.check(raw(percent=100))["ratio"], 1.0)

    def test_the_dates(self):
        for bad in ("24-05-2025", "2025-5-24", "2025-02-30", "", None, ...):
            self.refused("first_day", first_day=bad)
        self.refused("credit_date", credit_date="soon")
        self.refused("before", credit_date="2025-05-23")

    def test_the_link_and_the_share(self):
        for bad in ("", "see news", "http://old.dsebd.org/x", None, ...):
            self.refused("link", link=bad)
        for bad in ("", "city bank", "citybank", None, ...):
            self.refused("symbol", symbol=bad)

    def test_an_unknown_name_is_refused_and_a_note_is_not(self):
        self.refused("ratio", ratio=0.125)
        self.assertEqual(events.check(raw(_record_date="2025-05-22"))["ratio"], 0.125)


class TestFile(unittest.TestCase):
    def write(self, text):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        f = os.path.join(d.name, "events.json")
        with open(f, "w", encoding="utf-8") as out:
            out.write(text)
        return f

    def test_the_events_of_our_shares(self):
        got = [(e["symbol"], e["ratio"], e["first_day"], e["credit_date"]) for e in events.load()]
        self.assertEqual(got, [
            ("CITYBANK", 0.125, "2025-05-24", "2025-08-10"),
            ("BRACBANK", 0.125, "2025-05-26", "2025-06-24"),
            ("MIDLANDBNK", 0.03, "2025-05-24", "2025-07-15"),
            ("LOVELLO", 0.05, "2025-11-09", "2026-01-11"),
            ("CITYBANK", 0.15, "2026-05-04", "2026-07-15"),
            ("BRACBANK", 0.15, "2026-05-18", "2026-06-30"),
            ("MIDLANDBNK", 0.03, "2026-06-02", "2026-07-27")])
        for e in events.load():
            self.assertEqual(e["link"], f"https://old.dsebd.org/old_news.php?inst={e['symbol']}&criteria=3&archive=news")

    def test_a_file_that_cannot_be_trusted_is_refused_whole(self):
        one = json.dumps(raw())
        cases = [
            ("not valid JSON", "{"),
            ("events", "[]"),
            ("events", '{"events": {}}'),
            ("written twice", '{"events": [], "events": []}'),
            ("event 2", '{"events": [%s, %s]}' % (one, json.dumps(raw(symbol="AAA", percent=0)))),
            ("twice", '{"events": [%s, %s]}' % (one, one)),
        ]
        for word, text in cases:
            with self.assertRaises(events.Refused) as e:
                events.load(self.write(text))
            self.assertIn(word, str(e.exception), text)
        with self.assertRaises(events.Refused):
            events.load(os.path.join(tempfile.gettempdir(), "no-such-events.json"))


def prices(*rows):
    """(date, close, volume); open, high and low are the close."""
    return pd.DataFrame([{"date": d, "open": c, "high": c, "low": c, "close": c, "volume": v} for d, c, v in rows])


def bonus(first_day, ratio, symbol="AAA", market="dse", kind="bonus"):
    return {"market": market, "symbol": symbol, "kind": kind, "ratio": ratio, "first_day": first_day}


class TestAdjust(unittest.TestCase):
    ROWS = (("2026-01-01", 225.0, 100), ("2026-01-04", 225.0, 100), ("2026-01-05", 200.0, 100))

    def test_earlier_prices_are_divided_and_the_input_is_unchanged(self):
        df = prices(*self.ROWS)
        before = df.copy()
        got = events.adjust(df, [bonus("2026-01-05", 0.125)], "AAA")
        self.assertEqual(list(got["close"]), [200.0, 200.0, 200.0])
        self.assertEqual(list(got["open"]), [200.0, 200.0, 200.0])
        self.assertEqual(list(got["volume"]), [112.5, 112.5, 100])
        pd.testing.assert_frame_equal(df, before)

    def test_two_events_multiply(self):
        got = events.adjust(prices(*self.ROWS), [bonus("2026-01-04", 0.5), bonus("2026-01-05", 0.25)], "AAA")
        self.assertEqual(list(got["close"]), [225.0 / 1.875, 225.0 / 1.25, 200.0])

    def test_without_an_event_the_very_same_prices_come_back(self):
        df = prices(*self.ROWS)
        for found in ([], [bonus("2026-01-05", 0.1, symbol="BBB")], [bonus("2026-01-05", None, kind="none")]):
            self.assertIs(events.adjust(df, found, "AAA"), df)

    def test_cse_the_record_date_row_without_trades_is_left_out(self):
        df = prices(("2026-01-01", 225.0, 100), ("2026-01-04", 200.0, 0), ("2026-01-05", 201.0, 100))
        got = events.adjust(df, [bonus("2026-01-05", 0.125, market="cse")], "AAA")
        self.assertEqual(list(got["date"]), ["2026-01-01", "2026-01-05"])
        self.assertEqual(list(got["close"]), [200.0, 201.0])
        traded = prices(("2026-01-01", 225.0, 100), ("2026-01-04", 225.0, 5), ("2026-01-05", 201.0, 100))
        self.assertEqual(len(events.adjust(traded, [bonus("2026-01-05", 0.125, market="cse")], "AAA")), 3)
        self.assertEqual(len(events.adjust(df, [bonus("2026-01-05", 0.125)], "AAA")), 3)  # DSE keeps it


class TestStore(unittest.TestCase):
    def setUp(self):
        self.bot = testdb.fresh()
        self.addCleanup(self.bot.close)
        self.event = events.check(raw())

    def server(self):
        r = records.Records(testdb.as_user("tradebot_server"))
        self.addCleanup(r.close)
        return r

    def refused(self, user, statement):
        with testdb.connect(testdb.as_user(user)) as c, self.assertRaises(psycopg.errors.InsufficientPrivilege):
            c.execute(statement)

    def test_an_event_is_stored_once(self):
        number = self.bot.add_event(self.event)
        self.assertIsNone(self.bot.add_event(self.event))
        self.assertIsNone(self.bot.add_event(dict(self.event, ratio=0.2)))  # same share and day: cancel first
        got = self.bot.events("dse")
        self.assertEqual(len(got), 1)
        self.assertEqual({k: got[0][k] for k in self.event}, self.event)
        self.assertEqual((got[0]["id"], got[0]["cancelled"]), (number, None))
        self.assertEqual(self.bot.events("cse"), [])

    def test_a_cancelled_event_stays_in_the_table(self):
        number = self.bot.add_event(self.event)
        self.assertTrue(self.bot.cancel_event(number))
        self.assertFalse(self.bot.cancel_event(number))
        self.assertEqual(self.bot.events("dse"), [])
        self.assertIsNotNone(self.bot.events("dse", cancelled=True)[0]["cancelled"])
        self.assertNotEqual(self.bot.add_event(dict(self.event, ratio=0.2)), number)

    def test_the_credit_date_can_be_set_later(self):
        number = self.bot.add_event(dict(self.event, credit_date=None))
        self.assertTrue(self.bot.set_credit_date(number, "2025-08-10"))
        self.assertEqual(self.bot.events("dse")[0]["credit_date"], "2025-08-10")
        self.assertFalse(self.bot.set_credit_date(number + 1, "2025-08-10"))

    def test_the_database_refuses_a_bad_event(self):
        for change in ({"ratio": float("nan")}, {"ratio": 0}, {"ratio": 1.5}, {"ratio": None}, {"link": None},
                       {"market": "us"}, {"kind": "rights"}, {"credit_date": "2025-05-23"}, {"kind": "none"}):
            with self.assertRaises(psycopg.errors.CheckViolation, msg=str(change)):
                self.bot.add_event(dict(self.event, **change))

    def test_arrivals_name_their_event_and_book(self):
        first = self.bot.add_event(self.event)
        second = self.bot.add_event(dict(self.event, first_day="2026-05-04", credit_date=None))
        self.bot.add_arrival(first, "real", 125)
        self.bot.add_arrival(first, "real", 125)  # reported twice
        self.bot.add_arrival(second, "paper", 168)
        self.assertEqual([(a["event_id"], a["book"], a["qty"]) for a in self.bot.arrivals("dse")],
                         [(first, "real", 125), (first, "real", 125), (second, "paper", 168)])
        self.assertEqual(self.bot.arrivals("cse"), [])
        for book, qty in (("real", 0), ("real", -1), ("real", 1.5), ("real", float("nan")), ("nonews", 1)):
            with self.assertRaises(psycopg.errors.CheckViolation):
                self.bot.add_arrival(first, book, qty)
        with self.assertRaises(psycopg.errors.ForeignKeyViolation):
            self.bot.add_arrival(second + 100, "real", 1)

    def test_the_server_role_reads_events_and_records_an_arrival(self):
        number = self.bot.add_event(self.event)
        server = self.server()
        self.assertEqual([e["id"] for e in server.events("dse")], [number])
        server.add_arrival(number, "real", 125)
        self.assertEqual(server.arrivals("dse")[0]["qty"], 125)

    def test_the_server_role_can_do_nothing_else(self):
        number = self.bot.add_event(self.event)
        for statement in (
                "INSERT INTO tradebot.events (market, symbol, kind, first_day) VALUES ('dse','AAA','none','2026-01-05')",
                "UPDATE tradebot.events SET cancelled = now()",
                "DELETE FROM tradebot.events",
                "UPDATE tradebot.event_arrivals SET qty = 1",
                "DELETE FROM tradebot.event_arrivals",
                f"INSERT INTO tradebot.event_arrivals (event_id, book, qty, entered) VALUES ({number},'real',1,now())"):
            self.refused("tradebot_server", statement)

    def test_the_bot_role_cannot_delete_or_rewrite_an_event(self):
        self.bot.add_event(self.event)
        for statement in ("DELETE FROM tradebot.events", "UPDATE tradebot.events SET ratio = 0.5",
                          "DELETE FROM tradebot.event_arrivals", "UPDATE tradebot.event_arrivals SET qty = 1"):
            self.refused("tradebot_bot", statement)


if __name__ == "__main__":
    unittest.main()
