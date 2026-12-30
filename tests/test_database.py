import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

import psycopg

import test_core as tc
import testdb
from core import daily, records

FILL = {"date": "2026-12-10", "symbol": "AAA", "side": "BUY", "qty": 3, "price": 10.5, "reason": "x"}


class TestNameGuard(unittest.TestCase):
    """No database needed: a refused name is never connected to."""

    def test_other_databases_are_refused_without_connecting(self):
        for url in ["postgresql:///toyota_erp_test", "postgresql:///toyota_erp", "postgresql:///futsal",
                    "postgresql:///tradebot", "postgresql:///", "dbname=futsal",
                    "postgresql:///tradebot_test?dbname=toyota_erp_test", "service=tradebot_test"]:
            with mock.patch.object(testdb.psycopg, "connect") as connect:
                with self.assertRaises(RuntimeError, msg=url):
                    testdb.reset(url=url)
                connect.assert_not_called()

    def test_tradebot_test_names_are_accepted(self):
        for url in ["postgresql:///tradebot_test", "postgresql://u@host:5432/tradebot_ci_test"]:
            testdb.check_name(url)

    def test_name_is_checked_again_after_connecting(self):
        with mock.patch.object(testdb.psycopg, "connect") as connect:
            connect.return_value.execute.return_value.fetchone.return_value = ("toyota_erp_test",)
            with self.assertRaises(RuntimeError):
                testdb.connect("postgresql:///tradebot_test")


class TestMigrationFiles(unittest.TestCase):
    def test_numbers_start_at_one_without_gaps(self):
        self.assertEqual([n for n, _ in records.migration_files()], list(range(1, len(records.migration_files()) + 1)))

    def test_a_gap_or_repeated_number_is_refused(self):
        for names in (["0001_a.sql", "0003_b.sql"], ["0001_a.sql", "0001_b.sql"], ["1.sql"]):
            d = tempfile.mkdtemp()
            self.addCleanup(shutil.rmtree, d)
            for n in names:
                open(os.path.join(d, n), "w", encoding="utf-8").close()
            with self.assertRaises(SystemExit, msg=names):
                records.migration_files(d)


class TestNoConnection(unittest.TestCase):
    def test_bot_stops_and_does_not_show_the_url(self):
        with self.assertRaises(SystemExit) as stop:
            records.Records("postgresql://tradebot_bot:NOTAREALPASSWORD@127.0.0.1:1/tradebot_test")
        self.assertIn("Cannot connect", str(stop.exception))
        self.assertNotIn("NOTAREALPASSWORD", str(stop.exception))

    def test_bot_stops_without_a_url(self):
        with mock.patch.dict(os.environ, {"DATABASE_URL": ""}):
            with self.assertRaises(SystemExit) as stop:
                records.Records()
        self.assertIn("DATABASE_URL is not set", str(stop.exception))


class TestMigrations(unittest.TestCase):
    def setUp(self):
        testdb.need()
        testdb.reset()
        self.owner = testdb.as_user("tradebot_owner")

    def tables(self):
        with testdb.connect(testdb.URL) as c:
            return [r[0] for r in c.execute("SELECT tablename FROM pg_tables WHERE schemaname = 'tradebot' ORDER BY 1")]

    def test_empty_database_then_twice(self):
        self.assertEqual(records.migrate(self.owner), [n for n, _ in records.migration_files()])
        self.assertEqual(self.tables(), [
            "broker_blocks", "broker_orders", "capital_limits", "confirmations", "decisions", "devices", "equity", "event_arrivals", "events", "flags", "messages", "news", "orders",
            "paper_days", "reports", "revoked_tokens", "runs", "safety", "schema_migrations", "signals", "state",
            "suggestions"])
        self.assertEqual(records.migrate(self.owner), [])

    def test_a_database_with_data_is_upgraded(self):
        first = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, first)
        shutil.copy(records.migration_files()[0][1], first)
        records.migrate(self.owner, directory=first)
        with testdb.connect(testdb.URL) as c:
            c.execute("INSERT INTO tradebot.orders (key, market, date, symbol, side, qty, price, mode, reason) "
                      "VALUES ('k', 'dse', '2026-12-10', 'AAA', 'BUY', 1, 10, 'paper', 'x')")
        self.assertEqual(records.migrate(self.owner)[0], 2)
        rec = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(rec.close)
        self.assertEqual(rec.orders("dse"), [("2026-12-10", "AAA", "BUY", 1, 10.0, "paper", "x")])

    def test_bot_refuses_a_database_that_is_not_migrated(self):
        with self.assertRaises(SystemExit) as stop:
            records.Records(testdb.as_user("tradebot_bot"))
        self.assertIn("run.py migrate", str(stop.exception))

    def test_failed_migration_leaves_nothing_behind(self):
        d = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, d)
        for name, text in [("0001_ok.sql", "CREATE TABLE a (x int);"), ("0002_bad.sql", "CREATE TABLE b (x int); SELECT nothing;")]:
            with open(os.path.join(d, name), "w", encoding="utf-8") as f:
                f.write(text)
        with self.assertRaises(SystemExit) as stop:
            records.migrate(self.owner, directory=d)
        self.assertIn("Migration 2 failed", str(stop.exception))
        self.assertEqual(self.tables(), ["a", "schema_migrations"])
        with testdb.connect(testdb.URL) as c:
            self.assertEqual(c.execute("SELECT version FROM tradebot.schema_migrations").fetchall(), [(1,)])

    def test_database_newer_than_the_code_is_refused(self):
        records.migrate(self.owner)
        with testdb.connect(testdb.URL) as c:
            c.execute("INSERT INTO tradebot.schema_migrations (version) VALUES (99)")
        for start in (lambda: records.migrate(self.owner), lambda: records.Records(testdb.as_user("tradebot_bot"))):
            with self.assertRaises(SystemExit) as stop:
                start()
            self.assertIn("newer than this code", str(stop.exception))


class TestStore(tc.DBBase):
    def test_repeated_writes(self):
        self.assertTrue(self.rec.add_order("dse", "paper", FILL))
        self.assertFalse(self.rec.add_order("dse", "paper", FILL))
        self.rec.add_paper_day("dse", "h", "2026-12-10", 1.5)
        self.rec.add_paper_day("dse", "h", "2026-12-10", 2.5)
        self.assertEqual(self.rec.paper_days("dse", "h"), [("2026-12-10", 2.5)])
        self.assertEqual(self.rec.orders("dse"), [("2026-12-10", "AAA", "BUY", 3, 10.5, "paper", "x")])

    def test_two_connections_write_the_same_order_at_once(self):
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        second = []
        with self.rec.transaction():
            self.assertTrue(self.rec.add_order("dse", "paper", FILL))
            thread = threading.Thread(target=lambda: second.append(other.add_order("dse", "paper", FILL)))
            thread.start()
            thread.join(0.3)
            self.assertTrue(thread.is_alive())  # waits for the first one to finish
        thread.join(10)
        self.assertEqual(second, [False])
        self.assertEqual(len(self.rec.orders("dse")), 1)

    def test_saved_state_reads_back_identical_and_in_order(self):
        state = {"cash": 0.1 + 0.2, "peak": 100000.0, "equity": 1e-7, "halted": False, "k": -1, "last_date": "",
                 "positions": {s: {"qty": 3, "px": 33.333333333333336, "d": "2026-12-01", "k": 0} for s in ["ZZ", "A", "LONGNAME"]},
                 "pending": [{"sym": "B", "side": "BUY", "why": "x", "amount": 500.0}], "last_close": {"ZZ": 1.0}}
        self.rec.put_state("dse", state)
        back = self.rec.get_state("dse")
        self.assertEqual(back, state)
        self.assertEqual(list(back["positions"]), ["ZZ", "A", "LONGNAME"])
        self.assertIsInstance(back["peak"], float)

    def test_numbers_are_stored_exactly(self):
        self.rec.add_paper_day("dse", "h", "2026-12-10", 97347.68458189923)
        self.assertEqual(self.rec.paper_days("dse", "h")[0][1], 97347.68458189923)

    def test_report_with_infinity(self):
        self.rec.save_report("dse", "s", "h", True, {"pf": float("inf")})
        self.assertEqual(self.rec.latest_report("dse", "s")["summary"], {"pf": float("inf")})

    def test_column_types(self):
        with testdb.connect(testdb.URL) as c:
            types = dict(c.execute("SELECT table_name || '.' || column_name, data_type FROM information_schema.columns "
                                   "WHERE table_schema = 'tradebot'").fetchall())
        self.assertEqual((types["orders.price"], types["paper_days.equity"], types["state.state"]), ("numeric", "numeric", "jsonb"))
        for column in ("orders.created", "reports.created", "state.updated"):
            self.assertEqual(types[column], "timestamp with time zone")


class TestUserRights(tc.DBBase):
    def refused(self, user, statement):
        with testdb.connect(testdb.as_user(user)) as c:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege, msg=f"{user}: {statement}"):
                c.execute(statement)

    def test_server_user_reads_but_cannot_change_the_book(self):
        self.rec.put_state("dse", {"cash": 1.0})
        with testdb.connect(testdb.as_user("tradebot_server")) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM tradebot.state").fetchone()[0], 1)
        for table in ("state", "orders", "paper_days", "reports"):
            self.refused("tradebot_server", f"DELETE FROM tradebot.{table}")
        self.refused("tradebot_server", "UPDATE tradebot.state SET state = '{}'")
        self.refused("tradebot_server", "INSERT INTO tradebot.state (market, state) VALUES ('x', '{}')")
        self.refused("tradebot_server", "CREATE TABLE tradebot.x (y int)")

    def test_bot_user_cannot_delete_or_change_the_tables(self):
        self.refused("tradebot_bot", "DELETE FROM tradebot.orders")
        self.refused("tradebot_bot", "DROP TABLE tradebot.orders")
        self.refused("tradebot_bot", "CREATE TABLE tradebot.x (y int)")


SIGNAL = ("INSERT INTO tradebot.signals (id, market, currency, mode, signal_date, trade_date, symbol, side, suggested_qty, "
          "last_close, low_balance, state, news_result, needs_confirm, reason, news_checked) VALUES ('s1', 'dse', 'BDT', "
          "'alert', '2026-12-14', '2026-12-15', 'AAA', 'BUY', 1, 10, false, 'waiting', 'buy', true, 'x', false)")
NEWS = ("INSERT INTO tradebot.news (market, symbol, headline, event, direction, url, published, checked_at) "
        "VALUES ('dse', 'AAA', 'h', 'other', 'good', 'https://example.com', '2026-12-14', now())")
HASH = "a" * 64


class TestNewTableRights(tc.DBBase):
    def setUp(self):
        super().setUp()
        self.allowed("tradebot_bot", SIGNAL)

    def allowed(self, user, *statements):
        with testdb.connect(testdb.as_user(user)) as c:
            for statement in statements:
                c.execute(statement)

    def refused(self, user, *statements, error=psycopg.errors.InsufficientPrivilege):
        with testdb.connect(testdb.as_user(user)) as c:
            for statement in statements:
                with self.assertRaises(error, msg=f"{user}: {statement}"):
                    c.execute(statement)

    def broken(self, user, *statements):
        self.refused(user, *statements, error=psycopg.errors.CheckViolation)

    def test_server_changes_only_the_answer_of_a_signal(self):
        self.allowed("tradebot_server", "SELECT * FROM tradebot.signals",
                     "UPDATE tradebot.signals SET state = 'filled', filled_qty = 1, filled_price = 10")
        for column in ("id = 'x'", "suggested_qty = 2", "news_result = 'block'", "news_reason = 'x'",
                       "news_checked = true", "needs_confirm = false", "trade_date = '2027-01-01'"):
            self.refused("tradebot_server", f"UPDATE tradebot.signals SET {column}")
        self.refused("tradebot_server", SIGNAL.replace("'s1'", "'s2'"), "DELETE FROM tradebot.signals")

    def test_bot_changes_the_answer_and_the_news_of_a_signal(self):
        self.allowed("tradebot_bot", "UPDATE tradebot.signals SET state = 'expired'",
                     "UPDATE tradebot.signals SET news_result = 'block', news_reason = 'x', news_checked = true")
        for column in ("suggested_qty = 2", "trade_date = '2027-01-01'", "reason = 'y'"):
            self.refused("tradebot_bot", f"UPDATE tradebot.signals SET {column}")
        self.refused("tradebot_bot", "DELETE FROM tradebot.signals")

    def test_confirmations_are_only_added_by_the_server(self):
        add = "INSERT INTO tradebot.confirmations (signal_id, answer) VALUES ('s1', 'placed')"
        self.allowed("tradebot_server", add, "SELECT * FROM tradebot.confirmations")
        self.allowed("tradebot_bot", "SELECT * FROM tradebot.confirmations")
        self.refused("tradebot_server", "UPDATE tradebot.confirmations SET answer = 'skipped'",
                     "DELETE FROM tradebot.confirmations",
                     "INSERT INTO tradebot.confirmations (signal_id, answer, created) VALUES ('s1', 'placed', now())")
        self.refused("tradebot_bot", add)

    def test_capital_limits_are_only_added(self):
        self.allowed("tradebot_server", "INSERT INTO tradebot.capital_limits (market, max_capital) VALUES ('dse', 5)",
                     "SELECT * FROM tradebot.capital_limits")
        self.allowed("tradebot_bot", "INSERT INTO tradebot.capital_limits (market, max_capital, set_by) "
                                     "VALUES ('dse', 6, 'lead')")
        for user in ("tradebot_server", "tradebot_bot"):
            self.refused(user, "UPDATE tradebot.capital_limits SET max_capital = 9", "DELETE FROM tradebot.capital_limits",
                         "INSERT INTO tradebot.capital_limits (market, max_capital, created) VALUES ('dse', 5, now())")
        self.refused("tradebot_server",
                     "INSERT INTO tradebot.capital_limits (market, max_capital, set_by) VALUES ('dse', 5, 'lead')")
        with testdb.connect(testdb.URL) as c:
            self.assertEqual(c.execute("SELECT set_by FROM tradebot.capital_limits ORDER BY id").fetchall(),
                             [("client",), ("lead",)])

    def test_the_database_refuses_a_bad_capital_limit(self):
        for amount in ("0", "-1", "1000000000001", "'NaN'", "'Infinity'"):
            self.broken("tradebot_server",
                        f"INSERT INTO tradebot.capital_limits (market, max_capital) VALUES ('dse', {amount})")
        self.allowed("tradebot_server", "INSERT INTO tradebot.capital_limits (market, max_capital) VALUES ('dse', 1e12)")

    def test_the_database_refuses_a_bad_filled_quantity_or_price(self):
        for values in ("filled_qty = -1", "filled_qty = 1", "filled_price = 10", "filled_qty = 0, filled_price = 10",
                       "filled_qty = 1, filled_price = 0", "filled_qty = 'NaN', filled_price = 1",
                       "filled_qty = 1, filled_price = 'Infinity'", "state = 'filled'"):
            self.broken("tradebot_server", f"UPDATE tradebot.signals SET {values}")
        add = "INSERT INTO tradebot.confirmations (signal_id, answer, qty, price) VALUES ('s1', {})"
        for values in ("'filled', 0, 10", "'filled', 1, 0", "'filled', -1, 10", "'filled', 'NaN', 10",
                       "'filled', 1, NULL", "'filled', NULL, NULL", "'placed', 1, NULL", "'skipped', 1, 10"):
            self.broken("tradebot_server", add.format(values))
        self.allowed("tradebot_server", add.format("'filled', 0.015, 10"))

    def test_flags_are_written_by_the_server_and_the_bot(self):
        for user, market in (("tradebot_server", "dse"), ("tradebot_bot", "cse")):
            self.allowed(user, "INSERT INTO tradebot.flags (market, stopped, changed_by, changed_at) "
                               f"VALUES ('{market}', true, 'x', now())",
                         "UPDATE tradebot.flags SET stopped = false, resumed_at = now()", "SELECT * FROM tradebot.flags")
            self.refused(user, "DELETE FROM tradebot.flags")

    def test_messages_server_marks_only_what_was_sent(self):
        add = "INSERT INTO tradebot.messages (market, kind, title, body) VALUES ('dse', 'k', 't', 'b')"
        self.allowed("tradebot_bot", add, "UPDATE tradebot.messages SET title = 'u'")
        self.allowed("tradebot_server", "SELECT * FROM tradebot.messages",
                     "UPDATE tradebot.messages SET sent = now(), tries = 1")
        for column in ("title = 'x'", "body = 'x'", "kind = 'x'", "market = 'x'"):
            self.refused("tradebot_server", f"UPDATE tradebot.messages SET {column}")
        self.refused("tradebot_server", add, "DELETE FROM tradebot.messages")
        self.refused("tradebot_bot", "DELETE FROM tradebot.messages")

    def test_devices_belong_to_the_server(self):
        add = "INSERT INTO tradebot.devices (installation_id, platform) VALUES ('d1', 'android')"
        self.allowed("tradebot_server", add, "SELECT * FROM tradebot.devices",
                     "UPDATE tradebot.devices SET platform = 'ios', last_seen = now(), removed_at = now()")
        self.allowed("tradebot_bot", "SELECT * FROM tradebot.devices")
        self.refused("tradebot_server", "UPDATE tradebot.devices SET installation_id = 'x'", "DELETE FROM tradebot.devices")
        self.refused("tradebot_bot", add, "UPDATE tradebot.devices SET removed_at = now()")

    def test_revoked_tokens_are_for_the_server_only(self):
        add = "INSERT INTO tradebot.revoked_tokens (token_hash, expires_at) VALUES ('{}', now())"
        self.allowed("tradebot_server", add.format(HASH), "SELECT * FROM tradebot.revoked_tokens")
        self.refused("tradebot_server", "UPDATE tradebot.revoked_tokens SET expires_at = now()",
                     "DELETE FROM tradebot.revoked_tokens")
        self.refused("tradebot_bot", "SELECT * FROM tradebot.revoked_tokens", add.format("b" * 64),
                     "DELETE FROM tradebot.revoked_tokens")
        # Only a SHA-256 hash in hex fits, so a token itself cannot be saved by mistake.
        for bad in ("header.payload.signature", "a" * 63, "A" * 64):
            self.broken("tradebot_server", add.format(bad))

    def test_the_server_only_reads_what_the_bot_writes(self):
        self.allowed("tradebot_bot", NEWS,
                     "INSERT INTO tradebot.suggestions (market, symbol, stance, text) VALUES ('dse', 'AAA', 'neutral', 't')",
                     "INSERT INTO tradebot.decisions (signal_id, result, reason) VALUES ('s1', 'buy', 'r')",
                     "INSERT INTO tradebot.safety (market, currency, mode, requested_mode, checks, daily_loss_limit_pct, "
                     "total_loss_limit_pct, capital_used, paper_days, paper_days_required) VALUES "
                     "('dse', 'BDT', 'paper', 'paper', '[]', 5, 20, 0, 0, 20)",
                     "INSERT INTO tradebot.runs (command, market) VALUES ('daily', 'dse')",
                     "INSERT INTO tradebot.equity (market, book, mode, date, with_news, without_news, cash, start_value) "
                     "VALUES ('dse', 'paper', 'paper', '2026-12-14', 1, 1, 1, 1)",
                     "UPDATE tradebot.runs SET finished = now(), ok = true")
        for table in ("news", "suggestions", "decisions", "safety", "runs", "equity"):
            self.allowed("tradebot_server", f"SELECT * FROM tradebot.{table}")
            self.refused("tradebot_server", f"DELETE FROM tradebot.{table}",
                         f"INSERT INTO tradebot.{table} DEFAULT VALUES")
            self.refused("tradebot_bot", f"DELETE FROM tradebot.{table}")
        self.refused("tradebot_server", "UPDATE tradebot.equity SET with_news = 2", "UPDATE tradebot.runs SET ok = false",
                     "UPDATE tradebot.safety SET mode = 'live'")


class TestOneTransaction(tc.DBBase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            f.write("[" + ", ".join(f'"S{i:02d}"' for i in range(30)) + "]")
        self.cfg["mode"] = "paper"
        self.script = tc.Script()

    def run_day(self, day):
        with mock.patch.object(daily.notify, "show") as send:
            daily.run(self.cfg, {}, tc.FakeBD(self.cfg), self.script, self.h, self.rec, today=day)
        return send

    def saved(self):
        return self.rec.get_state("dse"), self.rec.orders("dse"), self.rec.paper_days("dse", self.h)

    def test_crash_in_the_middle_changes_nothing_and_sends_nothing(self):
        self.run_day("2026-12-14")
        before = self.saved()
        with mock.patch.object(self.rec, "add_paper_day", side_effect=RuntimeError("crash")), \
                mock.patch.object(daily.notify, "show") as send:
            with self.assertRaises(RuntimeError):
                daily.run(self.cfg, {}, tc.FakeBD(self.cfg), self.script, self.h, self.rec, today="2026-12-15")
        self.assertEqual(self.saved(), before)
        printed = " ".join(c.args[0] for c in send.call_args_list)
        self.assertNotIn("Daily report", printed)  # only the failure message is printed
        self.run_day("2026-12-15")
        self.assertTrue(self.rec.orders("dse"))

    def test_report_is_sent_only_after_the_save_is_visible(self):
        seen = []
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        with mock.patch.object(daily.notify, "show", side_effect=lambda text: seen.append(other.get_state("dse"))):
            daily.run(self.cfg, {}, tc.FakeBD(self.cfg), self.script, self.h, self.rec, today="2026-12-14")
        self.assertTrue(seen)
        self.assertEqual({s["last_date"] for s in seen}, {"2026-12-14"})
