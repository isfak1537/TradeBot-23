"""The closed days of DSE and CSE (config/holidays.json)."""
import contextlib
import io
import json
import os
import unittest

import test_core as tc
import test_signals as ts
from core import config, holidays, notify, signals, watchdog

LINE = "No holiday list for"
at = ts.at


def write(root, data):
    with open(os.path.join(root, "config", "holidays.json"), "w", encoding="utf-8") as f:
        f.write(data if isinstance(data, str) else json.dumps(data))


def lists(**years):
    """lists(y2026=["2026-12-31"]) is a file with that list for dse and for cse."""
    market = {year[1:]: {d: "closed" for d in days} for year, days in years.items()}
    return {"_how": "a note", "dse": dict(market, _source="test"), "cse": dict(market)}


class TestTradeDate(tc.Base):
    def day(self, signal_date, now=None):
        return signals.trade_date(self.cfg, signal_date, now)

    def test_a_holiday_next_to_a_weekend(self):
        write(self.tmp, lists(y2026=["2026-12-31"], y2027=[]))
        self.assertEqual(self.day("2026-12-30"), "2027-01-03")  # Thursday closed, then Friday and Saturday

    def test_two_holidays_in_a_row_after_a_weekend(self):
        write(self.tmp, lists(y2026=["2026-12-20", "2026-12-21"]))
        self.assertEqual(self.day("2026-12-17"), "2026-12-22")

    def test_the_change_of_the_year(self):
        write(self.tmp, lists(y2026=["2026-12-30", "2026-12-31"], y2027=["2027-01-03"]))
        self.assertEqual(self.day("2026-12-29"), "2027-01-04")

    def test_a_year_without_a_list_has_weekdays_only(self):
        write(self.tmp, lists(y2026=["2026-12-31"]))
        self.assertEqual(self.day("2026-12-30"), "2027-01-03")
        self.assertFalse(holidays.has_list(self.cfg, "2027-01-03"))
        self.assertTrue(holidays.has_list(self.cfg, "2026-12-30"))

    def test_today_does_not_count_when_it_is_closed(self):
        write(self.tmp, lists(y2026=["2026-12-16"]))
        self.assertEqual(self.day("2026-12-14", at("2026-12-15", "09:00")), "2026-12-15")
        self.assertEqual(self.day("2026-12-15", at("2026-12-16", "09:00")), "2026-12-17")

    def test_us_and_binance_do_not_read_the_file(self):
        write(self.tmp, "this is broken")
        for market, then in [("us", "2026-12-31"), ("binance", "2026-12-31")]:
            cfg = config.market(market)
            self.assertEqual(signals.trade_date(cfg, "2026-12-30"), then)
            self.assertTrue(holidays.has_list(cfg, "2030-01-01"))


class TestTheFile(tc.Base):
    BROKEN = {
        "not JSON": "{",
        "not an object": "[]",
        "a market that is not an object": {"dse": []},
        "a year that is not an object": {"dse": {"2026": ["2026-12-31"]}},
        "not a year": {"dse": {"26": {}}},
        "not a date": {"dse": {"2026": {"2026-13-01": "x"}}},
        "another way of writing a date": {"dse": {"2026": {"20261231": "x"}}},
        "a date of another year": {"dse": {"2026": {"2027-01-03": "x"}}},
        "no reason": {"dse": {"2026": {"2026-12-31": ""}}},
        "a date twice": '{"dse": {"2026": {"2026-12-31": "a", "2026-12-31": "b"}}}',
    }

    def test_a_wrong_date_or_a_broken_file_stops_with_a_clear_message(self):
        for name, data in self.BROKEN.items():
            write(self.tmp, data)
            with self.assertRaises(SystemExit, msg=name) as stop:
                holidays.closed(self.cfg)
            self.assertIn("config/holidays.json", str(stop.exception), name)

    def test_a_missing_file_stops_too(self):
        os.remove(os.path.join(self.tmp, "config", "holidays.json"))
        with self.assertRaises(SystemExit):
            holidays.closed(self.cfg)

    def test_a_file_saved_with_a_byte_order_mark_is_read(self):
        write(self.tmp, "﻿" + json.dumps(lists(y2026=["2026-12-31"])))
        self.assertEqual(holidays.closed(self.cfg), {"2026-12-31"})


class TestTheFileWeShip(unittest.TestCase):
    """The lead may edit it; these only check what must stay true."""

    def test_it_is_right_and_names_its_sources(self):
        with open(os.path.join(tc.REAL_ROOT, "config", "holidays.json"), encoding="utf-8") as f:
            data = json.load(f)
        for market in ("dse", "cse"):
            self.assertIn("https://", data[market]["_source"])
            cfg = config.market(market)
            self.assertIn("2026-12-31", holidays.closed(cfg))
            self.assertEqual(signals.trade_date(cfg, "2026-12-30"), "2027-01-03")


class TestRemindAndWatchdog(ts.SignalsBase):
    def setUp(self):
        super().setUp()
        write(self.tmp, lists(y2026=["2026-12-16"]))

    def remind(self, day):
        with contextlib.redirect_stdout(io.StringIO()):
            return notify.remind(self.rec, self.cfg, at(day, "14:30"))

    def test_no_reminder_on_a_closed_day_and_it_comes_the_next_day(self):
        self.run_day("2026-12-14", "alert")
        self.assertIsNone(self.remind("2026-12-16"))
        self.assertEqual([m for m in self.rec.messages("dse") if m["kind"] == "answer_due"], [])
        self.assertIsNotNone(self.remind("2026-12-17"))

    def test_no_watchdog_message_on_a_closed_day(self):
        self.cfg["mode"] = "paper"
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertFalse(watchdog.check(self.cfg, self.rec, at("2026-12-16", "15:30")))
            self.assertTrue(watchdog.check(self.cfg, self.rec, at("2026-12-17", "15:30")))

    def test_a_broken_file_writes_no_reminder_and_no_watchdog_message(self):
        self.cfg["mode"] = "paper"
        write(self.tmp, "{")
        with self.assertRaises(SystemExit):
            self.remind("2026-12-17")
        with self.assertRaises(SystemExit):
            watchdog.check(self.cfg, self.rec, at("2026-12-17", "15:30"))
        self.assertEqual(self.rec.messages("dse"), [])


class TestTheDailyRun(ts.SignalsBase):
    def test_the_trade_date_of_the_rows_skips_the_holiday(self):
        write(self.tmp, lists(y2026=["2026-12-15", "2026-12-16"]))
        report = self.run_day("2026-12-14")
        self.assertEqual({r["trade_date"] for r in self.signals("waiting")}, {"2026-12-17"})
        self.assertNotIn(LINE, report)

    REST_OF_THE_YEAR = [f"2026-12-{n}" for n in range(18, 32)]  # the invented prices end in December

    def test_one_line_when_the_year_of_the_next_trade_date_has_no_list(self):
        write(self.tmp, lists(y2026=self.REST_OF_THE_YEAR))
        self.script.buy = False  # no positions from the first run
        self.assertNotIn(LINE, self.run_day("2026-12-16"))
        self.script.buy = True
        report = self.run_day("2026-12-17")
        self.assertEqual([line for line in report.splitlines() if LINE in line],
                         ["No holiday list for 2027 in config/holidays.json: weekdays only, so a holiday can be taken "
                          "for a trading day."])
        self.assertEqual({r["trade_date"] for r in self.signals("waiting")}, {"2027-01-03"})

    def test_the_line_is_there_also_without_orders(self):
        write(self.tmp, lists(y2026=self.REST_OF_THE_YEAR))
        self.script.buy = False
        self.assertIn(LINE, self.run_day("2026-12-17"))

    def test_a_broken_file_stops_the_run_before_the_book_or_a_row_is_saved(self):
        write(self.tmp, lists(y2026=["2026-02-30"]))
        with self.assertRaises(SystemExit) as stop:
            self.run_day("2026-12-14")
        self.assertIn("2026-02-30", str(stop.exception))
        self.assertIsNone(self.rec.get_state("dse"))
        self.assertEqual((self.signals(), self.rec.safety("dse")), ([], None))
        self.assertEqual({m["kind"] for m in self.rec.messages("dse")}, {"run_failed"})

    def test_a_rehearsal_says_that_nothing_fills_by_itself(self):
        self.cfg["paper_confirm"] = True
        report = self.run_day("2026-12-14")
        self.assertIn("Answer in the app; nothing fills by itself", report)
        self.assertNotIn("Simulated at the next open", report)

    def test_without_a_rehearsal_the_fill_is_still_simulated(self):
        self.assertIn("Simulated at the next open", self.run_day("2026-12-14"))


if __name__ == "__main__":
    unittest.main()
