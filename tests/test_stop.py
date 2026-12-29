"""Stop, undo, resume, the message outbox, the runs and safety rows."""
import contextlib
import io
import json
import os
import subprocess
import sys
import threading
import unittest
from datetime import datetime, timedelta, timezone
from unittest import mock

import test_core as tc
import test_signals as ts
import testdb
from core import config, daily, notify, records
import run

at = ts.at


def ago(**kw):
    return datetime.now(timezone.utc) - timedelta(**kw)


class StopBase(ts.SignalsBase):
    def stop(self, when=None):
        """By default long enough ago that it can no longer be undone."""
        return self.rec.stop("dse", "lead", when or ago(minutes=5))

    def resume(self, when=None, password_ok=True):
        return self.rec.resume("dse", "lead", when or datetime.now(timezone.utc), password_ok)

    def paper(self):
        return self.rec.get_state("dse")

    def real(self):
        return self.rec.get_state("dse", "real")

    def filled(self):
        return [(o[0], o[1], o[2]) for o in self.rec.orders("dse")]

    def messages(self, kind=None):
        return [m for m in self.rec.messages("dse") if kind is None or m["kind"] == kind]


class TestStopAndResume(StopBase):
    """The two functions that run.py and the server both use."""

    def test_stop_expires_waiting_rows_and_remembers_them(self):
        self.run_day("2026-12-14")
        ids = sorted(r["id"] for r in self.signals("waiting"))
        now = datetime.now(timezone.utc)
        self.assertEqual(self.stop(now), now + timedelta(seconds=30))
        f = self.rec.flags("dse")
        self.assertEqual((f["stopped"], f["changed_by"], sorted(f["expired_ids"]), f["resumed_at"]), (True, "lead", ids, None))
        self.assertEqual(self.signals("waiting"), [])

    def test_a_second_stop_keeps_the_first_undo_time(self):
        first = self.stop(ago(seconds=10))
        self.assertEqual(self.stop(datetime.now(timezone.utc)), first)

    def test_undo_brings_the_rows_back_and_is_no_resume(self):
        self.run_day("2026-12-14")
        before = self.signals()
        self.stop(ago(seconds=5))
        self.assertEqual(self.resume(password_ok=False), "undone")
        self.assertEqual(self.signals(), before)
        self.assertIsNone(self.rec.flags("dse")["resumed_at"])

    def test_undo_does_not_touch_a_row_the_client_answered(self):
        self.run_day("2026-12-14", "alert")
        first = self.signals()[0]["id"]
        self.stop(ago(seconds=5))
        self.server("UPDATE signals SET state = 'skipped' WHERE id = %s", (first,))
        self.resume(password_ok=False)
        self.assertEqual(self.row(first)["state"], "skipped")

    def test_later_resume_needs_the_password_and_brings_nothing_back(self):
        self.run_day("2026-12-14")
        self.stop()
        self.assertEqual(self.resume(password_ok=False), "password_needed")
        self.assertTrue(self.rec.flags("dse")["stopped"])
        self.assertEqual(self.resume(), "resumed")
        self.assertEqual(self.signals("waiting"), [])
        self.assertFalse(self.rec.flags("dse")["stopped"])
        self.assertIsNotNone(self.rec.flags("dse")["resumed_at"])

    def test_resume_of_a_market_that_runs_is_refused(self):
        self.assertEqual(self.resume(), "not_stopped")

    def test_halted_needs_the_password_even_inside_the_undo_time(self):
        self.rec.put_state("dse", {"halted": True, "seen_resume": None})
        self.assertTrue(self.rec.halted("dse"))
        self.stop(ago(seconds=5))
        self.assertEqual(self.resume(password_ok=False), "password_needed")
        self.assertEqual(self.resume(), "resumed")
        self.assertFalse(self.rec.halted("dse"))
        self.assertEqual(self.resume(), "not_stopped")

    def test_the_server_user_can_use_the_same_functions(self):
        self.run_day("2026-12-14")
        with contextlib.closing(records.Records(testdb.as_user("tradebot_server"))) as server:
            server.stop("dse", "client", ago(seconds=5))
            self.assertEqual(self.signals("waiting"), [])
            self.assertEqual(server.resume("dse", "client", datetime.now(timezone.utc), False), "undone")
            self.assertFalse(server.halted("dse"))
        self.assertEqual(len(self.signals("waiting")), 10)

    def test_a_stop_waits_for_a_run_that_is_saving(self):
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        with self.rec.transaction():
            self.rec.lock_flags()
            thread = threading.Thread(target=lambda: other.stop("dse", "client", ago(minutes=5)))
            thread.start()
            thread.join(0.3)
            self.assertTrue(thread.is_alive())
        thread.join(10)
        self.assertTrue(self.rec.flags("dse")["stopped"])

    def test_a_stop_pressed_during_a_run_expires_what_that_run_saves(self):
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        thread = threading.Thread(target=lambda: other.stop("dse", "client", ago(minutes=5)))
        real_process = daily.process

        def process(*args):
            thread.start()
            thread.join(0.3)
            self.assertTrue(thread.is_alive())
            return real_process(*args)

        with mock.patch.object(daily, "process", process):
            self.run_day("2026-12-14")
        thread.join(10)
        self.assertEqual(self.signals("waiting"), [])
        self.assertEqual(len(self.signals("expired")), 10)


class TestStoppedBook(StopBase):
    def test_while_stopped_nothing_fills_and_nothing_is_signalled(self):
        self.run_day("2026-12-14")
        self.stop()
        report = self.run_day("2026-12-15")
        self.assertEqual((self.filled(), self.paper()["pending"], self.paper()["positions"]), ([], [], {}))
        self.assertEqual(self.signals("waiting"), [])
        self.assertIn("Stop is on", report)
        self.assertEqual([r["date"] for r in self.rec.equity("dse", "paper")], ["2026-12-14", "2026-12-15"])

    def test_stop_and_resume_between_two_runs_is_still_seen(self):
        self.run_day("2026-12-14")
        old = {o["sym"] for o in self.paper()["pending"]}
        self.assertTrue(old)
        self.stop()
        self.resume()
        self.run_day("2026-12-15")
        self.assertEqual(self.filled(), [])
        self.assertTrue(self.signals("waiting"))
        self.assertEqual({r["signal_date"] for r in self.signals("waiting")}, {"2026-12-15"})

    def test_a_later_undone_stop_does_not_hide_an_earlier_one(self):
        self.run_day("2026-12-14")
        self.stop()
        self.resume()
        self.stop(ago(seconds=5))
        self.assertEqual(self.resume(password_ok=False), "undone")
        self.run_day("2026-12-15")
        self.assertEqual(self.filled(), [])

    def test_an_undone_stop_changes_nothing(self):
        self.run_day("2026-12-14")
        self.stop(ago(seconds=5))
        self.resume(password_ok=False)
        self.run_day("2026-12-15")
        self.assertEqual(len(self.filled()), len({o[1] for o in self.filled()}))
        self.assertTrue(self.filled())

    def test_one_resume_is_acted_on_once(self):
        self.run_day("2026-12-14")
        self.stop()
        self.resume()
        self.run_day("2026-12-15")
        self.run_day("2026-12-16")
        self.assertTrue(self.filled())

    def test_in_the_real_book_a_placed_order_is_held_only_once_its_result_is_reported(self):
        self.run_day("2026-12-14", "alert")
        placed = self.signals("waiting")[0]
        self.server("UPDATE signals SET state = 'placed' WHERE id = %s", (placed["id"],))
        self.stop()
        self.run_day("2026-12-15", "alert")
        self.assertEqual(self.filled(), [])
        self.server("UPDATE signals SET state = 'filled', filled_qty = 1, filled_price = 50 WHERE id = %s", (placed["id"],))
        self.run_day("2026-12-16", "alert")
        self.assertEqual(self.filled(), [("2026-12-15", placed["symbol"], "BUY")])

    def test_missed_days_while_stopped_give_no_signal(self):
        for mode in ("paper", "alert"):
            self.run_day("2026-12-14", mode)
            self.stop()
            self.run_day("2026-12-18", mode)
            self.assertEqual(self.signals("waiting"), [], mode)
            self.assertEqual({r["signal_date"] for r in self.signals(mode=mode)}, {"2026-12-14"}, mode)
            self.resume()

    def test_after_a_resume_missed_days_give_no_order_except_the_newest(self):
        self.run_day("2026-12-14")
        self.stop()
        self.resume()
        self.run_day("2026-12-18")
        self.assertEqual(self.filled(), [])
        self.assertEqual({r["signal_date"] for r in self.signals("waiting")}, {"2026-12-18"})

    def test_held_shares_are_kept_and_signalled_again_after_resume(self):
        self.run_day("2026-12-14")
        self.script.buy = False
        self.run_day("2026-12-15")
        held = self.paper()["positions"]
        self.script.sell = True
        self.stop()
        self.run_day("2026-12-17")
        self.assertEqual((self.paper()["positions"], self.paper()["pending"]), (held, []))
        self.resume()
        self.run_day("2026-12-18")
        self.assertEqual({o["sym"] for o in self.paper()["pending"]}, set(held))

    def test_a_run_inside_the_undo_time_waits_for_it_to_end(self):
        self.run_day("2026-12-14")
        self.stop(datetime.now(timezone.utc))
        waited = []

        def sleep(seconds):
            waited.append(seconds)
            with testdb.connect(testdb.URL) as c:
                c.execute("UPDATE tradebot.flags SET undo_until = now() - interval '1 second'")

        self.cfg["mode"] = "paper"
        with contextlib.redirect_stdout(io.StringIO()):
            daily.run(self.cfg, self.appr, tc.FakeLive(self.cfg), self.script, self.h, self.rec, today="2026-12-15",
                      now=at("2026-12-15"), sleep=sleep)
        self.assertEqual(len(waited), 1)
        self.assertTrue(0 < waited[0] <= 31)
        self.assertEqual(self.filled(), [])

    def test_a_stopped_day_is_not_a_paper_day(self):
        self.stop()
        report = self.run_day("2026-12-18")
        self.assertIn("Not counted as a paper day: Stop is on", report)
        self.assertEqual(self.rec.paper_day_count("dse", self.h), 3)


class TestHalted(StopBase):
    def crash(self, mode="paper"):
        """Buy on the 11th, fill on the 14th, and halve every price on the 15th."""
        self.run_day("2026-12-11", mode, plugin=tc.CrashBD)
        self.script.buy = False
        self.run_day("2026-12-14", mode, plugin=tc.CrashBD)

    def test_the_limit_while_stopped_gives_no_sell_order(self):
        self.crash()
        self.stop()
        self.run_day("2026-12-15", plugin=tc.CrashBD)
        self.assertTrue(self.paper()["halted"])
        self.assertEqual(self.paper()["pending"], [])
        message, = self.messages("loss_limit")
        self.assertEqual(message["body"], "ক্ষতি 20% সীমায় পৌঁছেছে। আপনি bot থামিয়ে রেখেছেন, তাই bot বেচতে বলবে না। "
                                          "শেয়ার নিজে দেখুন।")

    def test_the_limit_without_stop_names_the_sell_list_and_is_written_once(self):
        self.crash()
        self.run_day("2026-12-15", plugin=tc.CrashBD)
        self.run_day("2026-12-16", plugin=tc.CrashBD)
        message, = self.messages("loss_limit")
        self.assertEqual(message["body"], "ক্ষতি 20% সীমায় পৌঁছেছে। সব শেয়ার বেচার তালিকায়। App খুলে দেখুন।")

    def test_the_percent_comes_from_the_market(self):
        self.crash()
        self.cfg["kill_drawdown"] = 0.15
        self.run_day("2026-12-15", plugin=tc.CrashBD)
        self.assertIn("15%", self.messages("loss_limit")[0]["body"])

    def test_resume_clears_the_halt_and_it_does_not_halt_again_the_next_day(self):
        self.crash()
        self.stop()
        self.run_day("2026-12-15", plugin=tc.CrashBD)
        held = self.paper()["positions"]
        self.assertEqual(self.resume(), "resumed")
        self.run_day("2026-12-16", plugin=tc.CrashBD)
        self.assertFalse(self.paper()["halted"])
        self.assertLess(self.paper()["peak"], 100000)
        self.assertEqual(self.paper()["positions"], held)
        self.run_day("2026-12-17", plugin=tc.CrashBD)
        self.assertFalse(self.paper()["halted"])

    def test_resume_drops_the_old_kill_switch_sells(self):
        self.crash()
        self.run_day("2026-12-15", plugin=tc.CrashBD)
        self.assertTrue([o for o in self.paper()["pending"] if o["why"] == "kill switch"])
        self.resume()
        self.run_day("2026-12-16", plugin=tc.CrashBD)
        self.assertEqual(self.paper()["pending"], [])
        self.assertEqual([o for o in self.filled() if o[2] == "SELL"], [])
        self.assertTrue(self.paper()["positions"])


class TestSameIdAgain(StopBase):
    def late_sells(self, mode="paper"):
        """Sells for Thursday, issued from Tuesday's prices in a run made late on Wednesday."""
        self.run_day("2026-12-14", mode)
        if mode == "alert":  # the client reports the buys, so there are shares to sell
            self.server("UPDATE signals SET state = 'filled', filled_qty = 1, filled_price = last_close "
                        "WHERE state = 'waiting'")
        self.script.buy, self.script.sell = False, True
        self.run_day("2026-12-16", mode, until="2026-12-15", now=at("2026-12-16", "15:00"))
        sells = self.signals("waiting")
        self.assertEqual({(r["side"], r["trade_date"]) for r in sells}, {("SELL", "2026-12-17")})
        return [r["id"] for r in sells]

    def wednesday(self, mode="paper"):
        """Wednesday's prices arrive that evening: also for Thursday."""
        return self.run_day("2026-12-16", mode, now=at("2026-12-16", "20:00"))

    def check_issued_again(self, ids, suffix="-2"):
        self.assertEqual(sorted(r["id"] for r in self.signals("waiting")), sorted(i + suffix for i in ids))
        for i in ids:
            self.assertEqual(self.row(i)["state"], "expired")
        pending = {o["sym"] for o in self.paper()["pending"] if o["side"] == "SELL"}
        self.assertEqual(pending, {r["symbol"] for r in self.signals("waiting")})

    def test_after_stop_and_resume(self):
        ids = self.late_sells()
        self.stop()
        self.resume()
        self.wednesday()
        self.check_issued_again(ids)

    def test_after_the_market_was_off(self):
        ids = self.late_sells()
        self.run_day("2026-12-16", "off")
        self.wednesday()
        self.check_issued_again(ids)

    def test_the_next_one_ends_in_three(self):
        ids = self.late_sells()
        for i in ids:
            row = {k: v for k, v in self.row(i).items() if k not in ("filled_qty", "filled_price")}
            self.rec.add_signal(dict(row, id=i + "-2", state="expired"))
        self.run_day("2026-12-16", "off")
        self.wednesday()
        self.check_issued_again(ids, "-3")

    def check_not_issued_again(self, answer):
        ids = self.late_sells("alert")
        for i in ids:
            self.server("UPDATE signals SET state = %s WHERE id = %s", (answer, i))
        before = len(self.signals())
        report = self.wednesday("alert")
        self.assertEqual(len(self.signals()), before)
        self.assertEqual(self.signals("waiting"), [])
        self.assertIn("Already answered", report)
        self.assertNotIn("Place at the next open):\n  SELL", report)

    def test_a_placed_order_is_not_issued_again(self):
        self.check_not_issued_again("placed")

    def test_a_skipped_order_is_not_issued_again(self):
        self.check_not_issued_again("skipped")

    def test_a_missed_day_row_gets_no_suffix(self):
        self.run_day("2026-12-14", "alert", script=tc.DatedScript(), plugin=tc.TaggedBD)
        self.run_day("2026-12-18", "alert", script=tc.DatedScript(buys={("S00", "2026-12-15")}), plugin=tc.TaggedBD)
        self.assertEqual([r["id"] for r in self.signals()], ["dse-2026-12-16-S00-BUY"])


class TestMessages(StopBase):
    PHONE = ("new_order", "answer_due", "order_filled", "loss_limit", "run_failed", "warning")

    def test_one_new_order_message_with_the_number_of_orders(self):
        self.run_day("2026-12-14")
        self.run_day("2026-12-14")
        message, = self.messages("new_order")
        self.assertEqual((message["title"], message["body"]),
                         ("DSE (নকল টাকা): নতুন order", "10টা নতুন order আছে। App খুলে দেখুন।"))

    def test_low_balance_rows_are_not_counted(self):
        self.rec.set_capital_limit("dse", 100)
        self.run_day("2026-12-14", "alert")
        self.assertTrue(self.signals())
        self.assertEqual(self.messages("new_order"), [])

    def test_one_order_filled_message_when_the_bot_fills(self):
        self.run_day("2026-12-14")
        self.script.buy = False
        self.run_day("2026-12-15")
        message, = self.messages("order_filled")
        self.assertEqual(message["body"], f"{len(self.filled())}টা order পূরণ হয়েছে। App খুলে দেখুন।")

    def test_in_alert_the_bot_does_not_claim_that_an_order_was_filled(self):
        self.run_day("2026-12-14", "alert")
        self.server("UPDATE signals SET state = 'filled', filled_qty = 1, filled_price = last_close WHERE state = 'waiting'")
        self.run_day("2026-12-15", "alert")
        self.assertTrue(self.filled())
        self.assertEqual(self.messages("order_filled"), [])

    def test_the_report_is_kept_and_only_it_holds_amounts(self):
        self.run_day("2026-12-14", "alert")
        self.run_day("2026-12-15", "alert")
        report = self.messages("report")[0]
        self.assertIn("Value BDT", report["body"])
        self.assertEqual(report["title"], "DSE: আজকের রিপোর্ট")
        others = [m for m in self.messages() if m["kind"] != "report"]
        self.assertTrue(others)
        for m in others:
            self.assertIn(m["kind"], self.PHONE)
            self.assertNotIn("BDT", m["title"] + m["body"])

    def test_the_warning_names_the_shares_without_quantities_once_a_day(self):
        self.rec.put_state("dse", {"cash": 0.0, "funded": 1000.0, "positions": {"GP": {"qty": 37}, "BATBC": {"qty": 3}}},
                           "real")
        self.run_day("2026-12-14")
        self.run_day("2026-12-14")
        self.run_day("2026-12-14", "off")
        message, = self.messages("warning")
        self.assertEqual((message["title"], message["body"]),
                         ("DSE: সতর্কতা", "আসল টাকার এই শেয়ার bot দেখছে না: GP, BATBC। বেচতে বলবে না, নিজে দেখুন।"))

    def test_remind_writes_once_per_trade_date(self):
        self.run_day("2026-12-14", "alert")
        self.assertEqual(self.remind("2026-12-14"), None)  # the orders are for tomorrow
        message = self.remind("2026-12-15")
        self.assertIsNone(self.remind("2026-12-15"))
        row, = self.messages("answer_due")
        self.assertEqual((row["title"], row["body"]), ("DSE: উত্তর বাকি", "10টা order-এর উত্তর দেননি। App-এ জানান কী করলেন।"))
        self.assertIn(row["signal_id"], [r["id"] for r in self.signals()])
        self.assertIsNotNone(message)

    def remind(self, day):
        with contextlib.redirect_stdout(io.StringIO()):
            return notify.remind(self.rec, self.cfg, at(day, "14:30"))

    def test_remind_has_nothing_to_say_in_paper(self):
        self.run_day("2026-12-14")
        self.assertIsNone(self.remind("2026-12-15"))

    def test_remind_has_nothing_to_say_after_an_answer(self):
        self.run_day("2026-12-14", "alert")
        self.server("UPDATE signals SET state = 'skipped'")
        self.assertIsNone(self.remind("2026-12-15"))

    def test_printing_survives_a_console_without_bangla(self):
        out = io.TextIOWrapper(io.BytesIO(), encoding="cp1252", newline="")
        with mock.patch.object(sys, "stdout", out):
            notify.show("DSE: নতুন order")
        out.flush()
        self.assertIn(b"DSE: ", out.buffer.getvalue())


class TestRuns(StopBase):
    def runs(self):
        with testdb.connect(testdb.URL) as c:
            return c.execute("SELECT command, market, ok, finished IS NOT NULL, message FROM tradebot.runs ORDER BY id").fetchall()

    def test_a_good_run_and_a_run_without_new_prices(self):
        self.run_day("2026-12-14")
        self.run_day("2026-12-14")
        self.assertEqual(self.runs(), [("daily", "dse", True, True, "")] * 2)

    def test_a_crash_is_recorded_although_the_run_is_rolled_back(self):
        self.run_day("2026-12-14")
        before = self.paper(), self.signals(), len(self.messages())
        with mock.patch.object(self.rec, "add_paper_day", side_effect=RuntimeError("password=NOTAREALSECRET")):
            with self.assertRaises(RuntimeError):
                self.run_day("2026-12-15")
        self.assertEqual((self.paper(), self.signals()), before[:2])
        self.assertEqual(self.runs()[-1], ("daily", "dse", False, True, "হিসাব হয়নি (RuntimeError)"))
        self.assertEqual([m["kind"] for m in self.messages()[before[2]:]], ["run_failed"])
        self.assertNotIn("NOTAREALSECRET", json.dumps(self.messages(), default=str))

    def test_a_failure_while_loading_is_recorded_too(self):
        def load():
            raise FileNotFoundError("approvals.json")

        self.cfg["mode"] = "paper"
        with self.assertRaises(FileNotFoundError), contextlib.redirect_stdout(io.StringIO()):
            daily.start(self.cfg, self.rec, load)
        self.assertEqual(self.runs()[-1][2], False)
        message, = self.messages("run_failed")
        self.assertEqual((message["title"], message["body"]),
                         ("DSE (নকল টাকা): আজকের হিসাব হয়নি", "Bot আজ কাজ শেষ করতে পারেনি। দলনেতাকে জানান।"))

    def test_a_failed_data_check_is_a_failed_run(self):
        self.run_day("2026-12-14", plugin=tc.HoleBD)
        tc.HoleBD.holes = ("2026-12-15",)
        self.addCleanup(setattr, tc.HoleBD, "holes", ())
        self.run_day("2026-12-15", plugin=tc.HoleBD)
        self.assertEqual(self.runs()[-1][2], False)
        self.assertEqual(len(self.messages("run_failed")), 1)
        self.assertIn("Data check FAILED", self.messages("report")[-1]["body"])


class TestSafety(StopBase):
    IDS = ["backtest", "paper_run", "client_approval", "legal_opinion", "order_route", "limits_armed"]

    def safety(self):
        return self.rec.safety("dse")

    def test_after_a_paper_run(self):
        self.run_day("2026-12-14")
        self.script.buy = False
        self.run_day("2026-12-15")
        s, state = self.safety(), self.paper()
        self.assertEqual([c["id"] for c in s["checks"]], self.IDS)
        self.assertEqual([c["ok"] for c in s["checks"]], [True, True, True, True, True, True])
        used = sum(p["qty"] * p["px"] for p in state["positions"].values()) * 1.004
        self.assertEqual((s["currency"], s["mode"], s["requested_mode"], s["daily_loss_limit_pct"], s["total_loss_limit_pct"],
                          s["paper_days_required"]), ("BDT", "paper", "paper", 5, 20, 3))
        self.assertAlmostEqual(s["capital_used"], used)
        self.assertAlmostEqual(s["stop_value"], state["peak"] * 0.8)
        self.assertIsNotNone(s["checked_at"])

    def test_after_a_refused_check(self):
        self.appr = dict(self.appr, client_approved=False)
        self.run_day("2026-12-14", "alert")
        s = self.safety()
        self.assertEqual((s["mode"], s["requested_mode"]), ("paper", "alert"))
        self.assertFalse(s["checks"][2]["ok"])

    def test_in_off(self):
        self.run_day("2026-12-14", "off")
        s = self.safety()
        self.assertEqual((s["mode"], s["requested_mode"], s["stop_value"], s["capital_used"]), ("off", "off", None, 0))
        self.assertEqual([c["id"] for c in s["checks"]], self.IDS)

    def test_a_crash_leaves_the_old_row(self):
        self.run_day("2026-12-14")
        before = self.safety()
        with mock.patch.object(self.rec, "add_paper_day", side_effect=RuntimeError):
            with self.assertRaises(RuntimeError):
                self.run_day("2026-12-15")
        self.assertEqual(self.safety(), before)


class TestCommands(tc.DBBase):
    def command(self, *args):
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["run.py", *args]), contextlib.redirect_stdout(out), \
                mock.patch.dict(os.environ, {"DATABASE_URL": testdb.as_user("tradebot_bot")}):
            run.main()
        return out.getvalue()

    def test_stop_and_resume(self):
        out = self.command("stop", "dse")
        self.assertIn("Nothing is sold", out)
        self.assertTrue(self.rec.flags("dse")["stopped"])
        self.assertIn("undone", self.command("resume", "dse"))
        self.assertFalse(self.rec.flags("dse")["stopped"])
        self.assertIn("not stopped", self.command("resume", "dse"))

    def test_a_second_stop_after_the_window_offers_no_undo(self):
        self.rec.stop("dse", "client", datetime.now(timezone.utc) - timedelta(minutes=5))
        out = self.command("stop", "dse")
        self.assertIn("already stopped", out)
        self.assertNotIn("Undo within", out)

    def test_stop_all_stops_every_market(self):
        self.command("stop", "all")
        self.assertEqual({m for m in config.markets() if self.rec.flags(m)["stopped"]}, set(config.markets()))

    def test_remind(self):
        self.assertIn("No reminder", self.command("remind", "dse"))

    def test_unknown_market(self):
        for name in ("stop", "resume", "remind"):
            with self.assertRaises(SystemExit):
                self.command(name, "mars")


class TestOldChatServiceIsGone(unittest.TestCase):
    def test_no_code_setting_or_text_is_left_outside_the_decision_records(self):
        word = ("tele" "gram").encode()
        listed = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"], cwd=tc.REAL_ROOT,
                                capture_output=True, text=True, check=True).stdout.splitlines()
        found = []
        for name in listed:  # ignored files, which may hold secrets, are never listed or opened
            path = os.path.join(tc.REAL_ROOT, name)
            if name.startswith("docs/adr/") or not os.path.isfile(path):
                continue
            with open(path, "rb") as f:
                if word in f.read().lower() or word.decode() in name.lower():
                    found.append(name)
        self.assertEqual(found, [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
