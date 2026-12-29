"""The client's answers change the holdings (task L8): the daily run, the paper switch, the reminder and restart."""
import contextlib
import io
import unittest
from unittest import mock

import test_core as tc
import test_signals as ts
from core import config, daily, gate, holdings, news, notify, restart
import run

FEE = 0.004
at = ts.at


class Base(ts.SignalsBase):
    def answer(self, signal_id, qty=None, price=None, state="filled"):
        if state == "filled":
            self.server("UPDATE signals SET state = 'filled', filled_qty = %s, filled_price = %s WHERE id = %s",
                        (qty, price, signal_id))
        else:
            self.server("UPDATE signals SET state = %s WHERE id = %s", (state, signal_id))

    def waiting(self, side="BUY"):
        return sorted((r for r in self.signals("waiting") if r["side"] == side), key=lambda r: r["id"])

    def real(self):
        return self.rec.get_state("dse", "real")

    def paper(self):
        return self.rec.get_state("dse")

    def messages(self, kind=None):
        return [m for m in self.rec.messages("dse") if kind is None or m["kind"] == kind]

    def remind(self, day):
        with contextlib.redirect_stdout(io.StringIO()):
            return notify.remind(self.rec, self.cfg, at(day, "14:30"))


class TestAlert(Base):
    def first(self):
        self.run_day("2026-12-14", "alert")
        return self.waiting()

    def test_without_an_answer_nothing_is_held_and_the_row_expires(self):
        rows = self.first()
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        self.assertEqual((self.real()["positions"], self.real()["cash"]), ({}, 100000))
        self.assertEqual({self.row(r["id"])["state"] for r in rows}, {"expired"})
        self.assertEqual(self.rec.orders("dse"), [])

    def test_an_answer_reaches_the_book_and_the_orders_table(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        report = self.run_day("2026-12-15", "alert")
        self.assertEqual(self.real()["positions"][row["symbol"]]["qty"], 10)
        self.assertAlmostEqual(self.real()["cash"], 100000 - 500 * (1 + FEE))
        self.assertEqual(self.real()["applied"], {row["id"]: 10})
        self.assertEqual(self.rec.orders("dse"), [("2026-12-15", row["symbol"], "BUY", 10, 50.0, "alert", "test buy")])
        self.assertIn(f"BUY {row['symbol']}: 10 @ 50.00", report)

    def test_a_run_twice_takes_the_answer_once(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.run_day("2026-12-15", "alert")
        once = self.real()
        self.assertIsNone(self.run_day("2026-12-15", "alert"))
        self.assertEqual(self.real(), once)
        self.run_day("2026-12-16", "alert")
        self.assertEqual((self.real()["cash"], len(self.rec.orders("dse"))), (once["cash"], 1))

    def test_a_crash_before_the_save_takes_nothing_twice(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        with mock.patch.object(self.rec, "put_safety", side_effect=RuntimeError("power cut")):
            with self.assertRaises(RuntimeError):
                self.run_day("2026-12-15", "alert")
        self.assertEqual((self.real().get("applied"), self.rec.orders("dse")), ({}, []))
        self.run_day("2026-12-15", "alert")
        self.assertEqual((self.real()["positions"][row["symbol"]]["qty"], len(self.rec.orders("dse"))), (10, 1))

    def test_a_corrected_answer_updates_its_order_and_the_sale_after_it(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.script.buy, self.script.sell = False, True
        self.run_day("2026-12-15", "alert")
        sell = self.waiting("SELL")[0]
        self.assertIn("not settled", sell["reason"])
        self.run_day("2026-12-17", "alert")
        sell = self.waiting("SELL")[0]
        self.assertNotIn("not settled", sell["reason"])
        self.answer(sell["id"], 10, 60.0)
        self.run_day("2026-12-20", "alert")
        ret = self.sql_one("SELECT ret FROM orders WHERE side = 'SELL'")
        self.assertAlmostEqual(float(ret), 60 * (1 - FEE) / (50 * (1 + FEE)) - 1)
        self.answer(row["id"], 10, 40.0)
        self.run_day("2026-12-21", "alert")
        self.assertEqual([o[4] for o in self.rec.orders("dse")], [40.0, 60.0])
        self.assertAlmostEqual(float(self.sql_one("SELECT ret FROM orders WHERE side = 'SELL'")),
                               60 * (1 - FEE) / (40 * (1 + FEE)) - 1)

    def sql_one(self, query):
        return self.rec.db.execute(query).fetchone()[0]

    def test_two_signals_of_one_share_side_and_date_are_both_recorded(self):
        row = self.first()[0]
        self.rec.add_signal(dict(row, id=f"{row['id']}-2", state="waiting"))
        self.answer(row["id"], 10, 50.0)
        self.answer(f"{row['id']}-2", 5, 51.0)
        self.run_day("2026-12-15", "alert")
        self.assertEqual(sorted(o[3] for o in self.rec.orders("dse")), [5, 10])
        self.assertEqual(self.real()["positions"][row["symbol"]]["qty"], 15)

    def test_a_refused_answer_gives_one_message(self):
        row = self.first()[0]
        self.answer(row["id"], 1.5, 50.0)
        report = self.run_day("2026-12-15", "alert")
        self.assertIn("not taken", report)
        report = self.run_day("2026-12-16", "alert")
        self.assertNotIn("not taken", report)
        self.assertEqual(len([m for m in self.messages("warning") if m["signal_id"] == row["id"]]), 1)

    def test_a_placed_buy_waits_for_its_result(self):
        row = self.first()[0]
        sym = row["symbol"]
        self.answer(row["id"], state="placed")
        report = self.run_day("2026-12-15", "alert")
        self.assertEqual(self.real()["positions"], {})
        self.assertNotIn(sym, {r["symbol"] for r in self.waiting()})
        self.assertIn(f"Waiting for a result: BUY {sym}", report)
        self.answer(row["id"], 10, 50.0)
        self.run_day("2026-12-16", "alert")
        self.assertEqual(self.real()["positions"][sym]["qty"], 10)

    def test_remind_covers_a_placed_order_without_a_result(self):
        row = self.first()[0]
        for other in self.waiting()[1:]:
            self.answer(other["id"], state="skipped")
        self.assertIsNotNone(self.remind("2026-12-15"))
        self.answer(row["id"], state="placed")
        self.assertIn("ফল", self.remind("2026-12-15"))
        self.assertIsNone(self.remind("2026-12-15"))  # once a day
        self.assertIn("ফল", self.remind("2026-12-16"))
        self.assertIsNone(self.remind("2026-12-18"))  # a Friday is no trading day
        self.assertIn("ফল", self.remind("2026-12-20"))
        self.answer(row["id"], 10, 50.0)
        self.assertIsNone(self.remind("2026-12-21"))

    def take_back(self, signal_id):
        self.server("UPDATE signals SET state = 'skipped', filled_qty = 0, filled_price = NULL WHERE id = %s", (signal_id,))

    def test_a_fill_taken_back_leaves_the_book_and_the_trades(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        self.take_back(row["id"])
        view = holdings.view(self.cfg, self.rec, "real")
        self.assertEqual((view["positions"], view["cash"]), ({}, 100000))
        report = self.run_day("2026-12-16", "alert")
        self.assertIn(f"BUY {row['symbol']}: taken back", report)
        self.assertEqual((self.real()["positions"], self.real()["cash"], self.real()["applied"]), ({}, 100000, {}))
        self.assertEqual([o[3] for o in self.rec.orders("dse")], [0])
        self.answer(row["id"], 7, 50.0)
        self.run_day("2026-12-17", "alert")
        self.assertEqual(([o[3] for o in self.rec.orders("dse")], self.real()["positions"][row["symbol"]]["qty"]), ([7], 7))

    def test_a_sale_taken_back_is_no_longer_a_trade(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.script.buy, self.script.sell = False, True
        self.run_day("2026-12-15", "alert")
        sell = self.waiting("SELL")[0]
        self.answer(sell["id"], 10, 60.0)
        self.run_day("2026-12-16", "alert")
        self.take_back(sell["id"])
        self.run_day("2026-12-17", "alert")
        self.assertEqual(self.real()["positions"][row["symbol"]]["qty"], 10)
        self.assertEqual(self.rec.db.execute("SELECT qty, ret FROM orders WHERE side = 'SELL'").fetchone(), (0, None))

    def test_taking_back_a_sold_buy_gives_one_message(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.script.buy, self.script.sell = False, True
        self.run_day("2026-12-15", "alert")
        self.answer(self.waiting("SELL")[0]["id"], 10, 60.0)
        self.run_day("2026-12-16", "alert")
        cash = self.real()["cash"]
        self.take_back(row["id"])
        self.run_day("2026-12-17", "alert")
        self.run_day("2026-12-20", "alert")
        self.assertEqual(self.real()["cash"], cash)
        self.assertEqual(len([m for m in self.messages("warning") if m["signal_id"] == row["id"]]), 1)

    def test_a_blocked_buy_reported_filled_is_taken(self):
        row = self.first()[0]
        self.rec.set_news(row["id"], "block", "bad news", True)
        self.answer(row["id"], 10, 50.0)
        self.run_day("2026-12-15", "alert")
        self.assertEqual(self.real()["positions"][row["symbol"]]["qty"], 10)

    def test_answers_are_taken_while_stopped_and_give_no_signal(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.rec.stop("dse", "lead", ts.datetime.now(ts.timezone.utc) - ts.timedelta(minutes=5))
        self.script.sell = True
        self.run_day("2026-12-15", "alert")
        self.assertEqual(self.real()["positions"][row["symbol"]]["qty"], 10)
        self.assertEqual(self.signals("waiting"), [])

    def test_added_money_counts_as_funded(self):
        self.rec.set_capital_limit("dse", 1000)
        row = self.first()[0]
        self.answer(row["id"], 100, 50.0)
        self.run_day("2026-12-15", "alert")
        cost = 5000 * (1 + FEE)
        self.assertAlmostEqual(self.real()["funded"], cost)
        self.assertEqual(self.real()["cash"], 0)
        self.assertEqual(self.waiting(), [])
        last = self.rec.equity("dse", "real")[-1]
        self.assertAlmostEqual(last["start_value"], cost)
        self.rec.set_capital_limit("dse", 9000)
        self.run_day("2026-12-16", "alert")
        self.assertAlmostEqual(self.real()["cash"], 8000)
        self.assertAlmostEqual(self.real()["funded"], cost + 8000)

    def test_a_correction_after_a_raised_limit_keeps_the_raise(self):
        self.rec.set_capital_limit("dse", 1000)
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        self.rec.set_capital_limit("dse", 9000)
        self.run_day("2026-12-16", "alert")
        self.answer(row["id"], 10, 40.0)
        self.run_day("2026-12-17", "alert")
        self.assertAlmostEqual(self.real()["cash"], 9000 - 400 * (1 + FEE))
        self.assertEqual(self.real()["funded"], 9000)

    def test_the_read_only_view_shows_answers_no_run_has_taken(self):
        row = self.first()[0]
        self.answer(row["id"], 10, 50.0)
        before = self.real()
        view = holdings.view(self.cfg, self.rec, "real")
        self.assertEqual(view["positions"][row["symbol"]]["qty"], 10)
        self.assertAlmostEqual(view["cash"], 100000 - 500 * (1 + FEE))
        self.assertEqual(self.real(), before)

    def test_a_book_without_a_log_shows_its_own_state(self):
        self.run_day("2026-12-14")
        self.run_day("2026-12-15")
        view = holdings.view(self.cfg, self.rec, "paper")
        self.assertEqual((view["positions"], view["cash"]), (self.paper()["positions"], self.paper()["cash"]))


class TestAlertAndLive(Base):
    def test_an_answer_is_not_counted_again_after_a_live_run(self):
        self.run_day("2026-12-14", "alert")
        row = self.waiting()[0]
        self.answer(row["id"], 10, 50.0)
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        self.run_day("2026-12-16", "live")
        self.run_day("2026-12-17", "alert")
        self.assertEqual((self.real()["positions"][row["symbol"]]["qty"], self.real()["cash"]),
                         (10, 100000 - 500 * (1 + FEE)))

    def test_orders_of_missed_days_can_still_be_reported(self):
        self.run_day("2026-12-14", "alert")
        self.run_day("2026-12-17", "alert")
        missed = [r for r in self.signals("expired") if r["signal_date"] == "2026-12-15"]
        self.assertTrue(missed)
        self.assertEqual(self.real()["positions"], {})
        self.answer(missed[0]["id"], 10, 50.0)
        self.run_day("2026-12-18", "alert")
        self.assertEqual(self.real()["positions"][missed[0]["symbol"]]["qty"], 10)


class TestPaperSwitch(Base):
    def count(self):
        return self.rec.paper_day_count("dse", self.h)

    def normal_days(self):
        for d in ["2026-12-08", "2026-12-09", "2026-12-10", "2026-12-13", "2026-12-14"]:
            self.run_day(d)

    def days(self):
        """As the gate, the report and the safety row count them."""
        return gate.paper_days(self.cfg, self.rec, self.h)

    def switch(self, on):
        self.cfg["paper_confirm"] = on

    def test_without_the_setting_the_state_has_no_new_keys(self):
        self.run_day("2026-12-14")
        for key in ("confirm", "log", "taken", "since", "ignore"):
            self.assertNotIn(key, self.paper())
        self.assertEqual(self.count(), 4)

    def test_on_starts_a_new_book_that_waits_for_answers_and_counts_no_day(self):
        self.normal_days()
        self.assertTrue(self.paper()["positions"])
        old = [r["id"] for r in self.signals("waiting")]
        orders, curve = self.rec.orders("dse"), self.rec.equity("dse", "paper")
        self.switch(True)
        report = self.run_day("2026-12-15")
        self.assertIn("new paper book", report)
        self.assertEqual((self.paper()["positions"], self.paper()["cash"], self.paper()["since"]), ({}, 100000, "2026-12-15"))
        self.assertEqual({self.row(i)["state"] for i in old}, set() if not old else {"expired"})
        self.assertEqual((self.rec.orders("dse"), self.rec.equity("dse", "paper")[:-1]), (orders, curve))
        self.assertTrue(all(r["needs_confirm"] for r in self.signals("waiting")))
        self.assertEqual(self.count(), 0)
        self.assertEqual(self.rec.safety("dse")["paper_days"], 0)
        last = self.rec.equity("dse", "paper")[-1]
        self.assertEqual(last["with_news"], last["without_news"])

    def test_a_switch_on_a_day_already_run_replaces_its_orders_and_counts_nothing_of_it(self):
        self.run_day("2026-12-14")
        old = sorted(r["id"] for r in self.waiting())
        self.assertEqual(self.count(), 4)
        self.answer(old[0], state="skipped")  # an answered row of the old book must not block the new one
        self.switch(True)
        self.run_day("2026-12-14")
        self.assertEqual({self.row(i)["state"] for i in old[1:]}, {"expired"})
        self.assertEqual(sorted(r["id"] for r in self.waiting()), [f"{i}-2" for i in old])
        self.assertEqual((self.days(), self.rec.safety("dse")["paper_days"]), (0, 0))
        self.switch(False)
        self.run_day("2026-12-14")
        self.assertEqual(self.days(), 1)  # the new book's own run of today

    def test_a_switch_before_new_prices_does_not_count_the_old_books_day(self):
        self.run_day("2026-12-14")
        self.switch(True)
        self.run_day("2026-12-15", until="2026-12-14")
        self.switch(False)
        self.run_day("2026-12-16", until="2026-12-14")
        self.assertEqual((self.paper()["since"], self.days()), ("2026-12-16", 0))

    def test_a_rehearsal_answer_counts_and_off_starts_again(self):
        self.normal_days()
        self.switch(True)
        self.run_day("2026-12-15")
        row = self.waiting()[0]
        self.answer(row["id"], 10, 50.0)
        self.run_day("2026-12-16")
        self.assertEqual(self.paper()["positions"][row["symbol"]]["qty"], 10)
        self.assertEqual(self.count(), 0)
        nonews = self.rec.get_state("dse", "nonews")
        rehearsal = self.waiting()
        self.switch(False)
        report = self.run_day("2026-12-17")
        self.assertIn("new paper book", report)
        self.assertEqual((self.paper()["positions"], self.paper()["cash"], self.paper()["since"]), ({}, 100000, "2026-12-17"))
        self.assertNotIn("confirm", self.paper())
        self.assertNotEqual(self.rec.get_state("dse", "nonews"), nonews)
        self.assertEqual(self.rec.get_state("dse", "nonews")["positions"], {})
        self.assertEqual({self.row(r["id"])["state"] for r in rehearsal}, {"expired"})
        self.assertFalse(any(r["needs_confirm"] for r in self.signals("waiting")))
        self.assertEqual(self.count(), 1)  # the 4 counted days before the rehearsal are gone
        self.answer(rehearsal[0]["id"], 7, 50.0)  # a late answer to a signal of the old book
        self.run_day("2026-12-18")
        self.assertNotIn(7, [o[3] for o in self.rec.orders("dse")])
        self.assertEqual(self.count(), 2)

    def test_the_gate_counts_no_day_while_the_book_and_the_setting_differ(self):
        self.normal_days()
        self.switch(True)
        checks = gate.live_checks(self.cfg, self.appr, self.rec, "sma_20_50", self.h, tc.FakeLive(self.cfg))
        self.assertEqual([c[1] for c in checks if c[0] == "paper run"], [False])

    def test_a_late_answer_to_the_first_book_does_not_reach_the_rehearsal(self):
        self.run_day("2026-12-14")
        old = self.waiting()[0]
        self.switch(True)
        self.run_day("2026-12-15")
        self.answer(old["id"], 7, 50.0)
        self.run_day("2026-12-16")
        self.assertEqual(self.paper()["positions"], {})

    def test_added_money_in_the_rehearsal_raises_the_start_value(self):
        self.switch(True)
        self.run_day("2026-12-14")
        self.answer(self.waiting()[0]["id"], 3000, 50.0)
        self.run_day("2026-12-15")
        self.assertAlmostEqual(self.rec.equity("dse", "paper")[-1]["start_value"], 150000 * (1 + FEE))

    def test_remind_in_the_rehearsal_says_fake_money(self):
        self.switch(True)
        self.run_day("2026-12-14")
        self.assertIn("নকল টাকা", self.remind("2026-12-15"))


class TestRestart(Base):
    def old_book(self):
        self.run_day("2026-12-14", "alert")
        rows = self.waiting()
        self.answer(rows[0]["id"], 100, 50.0)
        self.script.buy = False
        self.run_day("2026-12-15", "alert")
        state = self.real()
        state.update(last_date="2025-01-05")  # longer ago than the loaded history covers
        self.rec.put_state("dse", state, "real")
        return rows

    def restart(self, entries, agree=True):
        self.cfg["mode"] = "alert"
        plugin = tc.FakeLive(self.cfg)
        data = plugin.load_history("2026-06-01", "2026-12-20", symbols=[f"S{i:02d}" for i in range(30)])
        seen = []
        with contextlib.redirect_stdout(io.StringIO()):
            done = restart.restart(self.cfg, plugin, self.rec, data, entries, lambda text: seen.append(text) or agree)
        close = {s: float(df["close"].iloc[-1]) for s, df in data.items()}
        return done, seen, close

    def test_waiting_orders_expire_and_a_change_while_asking_saves_nothing(self):
        rows = self.old_book()
        self.server("UPDATE signals SET state = 'waiting' WHERE id = %s", (rows[1]["id"],))
        before = self.real()

        def change(text):
            self.answer(rows[0]["id"], 90, 50.0)
            return True

        self.cfg["mode"] = "alert"
        plugin = tc.FakeLive(self.cfg)
        data = plugin.load_history("2026-06-01", "2026-12-20", symbols=[f"S{i:02d}" for i in range(30)])
        with self.assertRaises(SystemExit):
            restart.restart(self.cfg, plugin, self.rec, data, [], change)
        self.assertEqual((self.real(), self.row(rows[1]["id"])["state"]), (before, "waiting"))
        self.assertTrue(self.restart([])[0])
        self.assertEqual(self.row(rows[1]["id"])["state"], "expired")

    def test_refused_when_the_gap_is_not_too_long(self):
        self.run_day("2026-12-14", "alert")
        with self.assertRaises(SystemExit):
            self.restart([])

    def test_the_daily_report_of_a_too_long_gap_names_restart(self):
        self.old_book()
        self.assertIn("python run.py restart dse", self.run_day("2026-12-21", "alert") or self.messages("report")[-1]["body"])

    def test_no_reminder_for_orders_from_before_a_restart(self):
        rows = self.old_book()
        self.answer(rows[1]["id"], state="placed")
        self.restart([])
        self.assertIsNone(self.remind("2026-12-15"))

    def test_no_leaves_everything_as_it_was(self):
        self.old_book()
        before = self.real()
        done, seen, _ = self.restart([("S01", 5, 40.0)], agree=False)
        self.assertEqual((done, self.real()), (False, before))
        self.assertIn("S01", seen[0])

    def test_yes_continues_from_the_newest_date(self):
        rows = self.old_book()
        held = rows[0]["symbol"]
        other = "S29" if held != "S29" else "S28"
        before = self.real()
        done, _, close = self.restart([(other, 5, 40.0)])
        state = self.real()
        self.assertTrue(done)
        self.assertEqual((state["last_date"], list(state["positions"]), state["positions"][other]["qty"]),
                         ("2026-12-18", [other], 5))
        self.assertAlmostEqual(state["cash"], before["cash"] + 100 * close[held] * (1 - FEE) - 200 * (1 + FEE))
        self.assertEqual(state["peak"], before["peak"])
        self.assertEqual(state["applied"][rows[0]["id"]], 100)
        self.assertEqual(self.signals("waiting"), [])
        self.answer(rows[0]["id"], 90, 50.0)  # answered before the restart: it does not reach the new start
        self.run_day("2026-12-21", "alert")
        self.assertEqual(list(self.real()["positions"]), [other])

    def test_shares_that_cost_more_than_the_cash_are_added_money(self):
        self.old_book()
        before = self.real()
        self.restart([("S01", 10000, 40.0)])
        state = self.real()
        self.assertEqual(state["cash"], 0)
        added = state["funded"] - before["funded"]
        self.assertGreater(added, 0)
        self.assertAlmostEqual(state["peak"], before["peak"] + added)

    def test_the_command_reads_lines_and_needs_yes(self):
        self.assertEqual(run.parse_holdings(["gp 10 250.5", "", "ignored"]), [("GP", 10, 250.5)])
        for bad in (["GP 10"], ["GP 0 5"], ["GP 1.5 5"], ["GP 5 nan"], ["GP 5 1", "GP 5 1"]):
            with self.assertRaises(SystemExit, msg=bad):
                run.parse_holdings(bad)


class TestNewsRecheck(Base):
    def test_every_market_has_the_setting_off(self):
        for name in ("dse", "cse"):
            self.assertIs(config.market(name)["paper_confirm"], False)


if __name__ == "__main__":
    unittest.main()
