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
        self.assertEqual(self.tables(), ["orders", "paper_days", "reports", "schema_migrations", "state"])
        self.assertEqual(records.migrate(self.owner), [])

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


class TestOneTransaction(tc.DBBase):
    def setUp(self):
        super().setUp()
        os.makedirs(os.path.join(self.tmp, "records", "dse"), exist_ok=True)
        with open(os.path.join(self.tmp, "records", "dse", "universe.json"), "w", encoding="utf-8") as f:
            f.write("[" + ", ".join(f'"S{i:02d}"' for i in range(30)) + "]")
        self.cfg["mode"] = "paper"
        self.script = tc.Script()

    def run_day(self, day):
        with mock.patch.object(daily.alerts, "send") as send:
            daily.run(self.cfg, {}, tc.FakeBD(self.cfg), self.script, self.h, self.rec, today=day)
        return send

    def saved(self):
        return self.rec.get_state("dse"), self.rec.orders("dse"), self.rec.paper_days("dse", self.h)

    def test_crash_in_the_middle_changes_nothing_and_sends_nothing(self):
        self.run_day("2026-12-14")
        before = self.saved()
        with mock.patch.object(self.rec, "add_paper_day", side_effect=RuntimeError("crash")), \
                mock.patch.object(daily.alerts, "send") as send:
            with self.assertRaises(RuntimeError):
                daily.run(self.cfg, {}, tc.FakeBD(self.cfg), self.script, self.h, self.rec, today="2026-12-15")
        self.assertEqual(self.saved(), before)
        send.assert_not_called()
        self.run_day("2026-12-15")
        self.assertTrue(self.rec.orders("dse"))

    def test_report_is_sent_only_after_the_save_is_visible(self):
        seen = []
        other = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(other.close)
        with mock.patch.object(daily.alerts, "send", side_effect=lambda text: seen.append(other.get_state("dse"))):
            daily.run(self.cfg, {}, tc.FakeBD(self.cfg), self.script, self.h, self.rec, today="2026-12-14")
        self.assertEqual(len(seen), 1)
        self.assertEqual(seen[0]["last_date"], "2026-12-14")
