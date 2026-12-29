"""Task L10: one daily run at a time, the watchdog and the backup."""
import contextlib
import io
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from unittest import mock

from psycopg.conninfo import make_conninfo

import test_core as tc
import test_signals as ts
import testdb
from core import backup, config, daily, records, watchdog

at = ts.at
CHECK = "tradebot_backup_check_test"
FRIDAY, THURSDAY = "2026-12-18", "2026-12-17"
FAILED = "Backup হয়নি। দলনেতাকে জানান।"


def quiet(fn, *args, **kw):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        return fn(*args, **kw), out.getvalue()


class TestRunLock(tc.DBBase):
    def other(self):
        rec = records.Records(testdb.as_user("tradebot_bot"))
        self.addCleanup(rec.close)
        return rec

    def start(self, market="dse"):
        cfg = dict(config.market(market), mode="off")
        return quiet(daily.start, cfg, self.rec, lambda: self.fail("a second run must load nothing"))

    def count(self, table):
        with testdb.connect(testdb.URL) as c:
            return c.execute(f"SELECT count(*) FROM tradebot.{table}").fetchone()[0]

    def test_a_second_run_at_the_same_time_changes_nothing(self):
        with self.other().run_lock("dse") as got:
            self.assertTrue(got)
            text, out = self.start()
        self.assertIsNone(text)
        self.assertIn("already going", out)
        self.assertEqual((self.count("runs"), self.count("messages"), self.count("safety")), (0, 0, 0))

    def test_the_lock_is_per_market_and_is_given_back(self):
        other = self.other()
        with other.run_lock("cse"), self.rec.run_lock("dse") as got:
            self.assertTrue(got)
        with other.run_lock("dse") as got:
            self.assertTrue(got)

    def test_the_lock_is_given_back_when_the_run_fails(self):
        def broken():
            raise RuntimeError("no plug-in")

        with self.assertRaises(RuntimeError):
            quiet(daily.start, config.market("dse"), self.rec, broken)
        with self.other().run_lock("dse") as got:
            self.assertTrue(got)


class TestWatchdog(tc.DBBase):
    def run_row(self, day, clock="15:05", ok=True, command="daily", market="dse"):
        with testdb.connect(testdb.URL) as c:
            c.execute("INSERT INTO tradebot.runs (command, market, started, finished, ok) VALUES (%s,%s,%s,%s,%s)",
                      (command, market, at(day, clock), None if ok is None else at(day, clock), ok))

    def watch(self, day=THURSDAY, clock="15:30", mode="paper", market="dse"):
        quiet(watchdog.check, dict(config.market(market), mode=mode), self.rec, at(day, clock))
        return [m for m in self.rec.messages(market) if m["kind"] == "run_failed"]

    def test_a_missing_run_gives_one_message_a_day(self):
        self.assertEqual(len(self.watch()), 1)
        self.assertEqual(len(self.watch(clock="23:00")), 1)
        self.assertEqual(len(self.watch(day="2026-12-20")), 2)

    def test_each_market_has_its_own_message(self):
        self.run_row(THURSDAY, market="cse")
        self.assertEqual(len(self.watch()), 1)
        self.assertEqual(self.watch(market="cse"), [])

    def test_a_good_run_today_gives_none(self):
        self.run_row(THURSDAY)
        self.assertEqual(self.watch(), [])

    def test_a_failed_or_unfinished_run_does_not_count(self):
        self.run_row(THURSDAY, ok=False)
        self.run_row(THURSDAY, ok=None)
        self.assertEqual(len(self.watch()), 1)

    def test_only_a_news_run_does_not_count(self):
        self.run_row(THURSDAY, command="news")
        self.assertEqual(len(self.watch()), 1)

    def test_yesterday_does_not_count_and_today_is_the_markets_day(self):
        self.run_row("2026-12-16", "23:59")
        self.assertEqual(len(self.watch()), 1)

    def test_a_run_just_after_midnight_in_dhaka_counts(self):
        self.run_row(THURSDAY, "00:10")  # still Wednesday in UTC
        self.assertEqual(self.watch(), [])

    def test_a_day_off_gives_none(self):
        self.assertEqual(self.watch(day=FRIDAY), [])

    def test_a_market_that_is_off_gives_none(self):
        self.assertEqual(self.watch(mode="off"), [])


class TestCheckName(unittest.TestCase):
    """The real rule, without a database."""

    def test_only_the_exact_name_written_in_the_address(self):
        self.assertIsNone(backup.check_refusal("postgresql:///tradebot_restore_check?user=tradebot_owner", backup.CHECK_NAME))
        for url in ["postgresql:///tradebot", "postgresql:///tradebot_test", "postgresql:///tradebot_restore_check2",
                    "postgresql:///Tradebot_restore_check", "postgresql:///postgres", "postgresql://localhost",
                    "dbname=tradebot_restore_check service=other", "not an address", ""]:
            self.assertIsNotNone(backup.check_refusal(url, backup.CHECK_NAME), url)

    def test_a_wrong_name_is_refused_before_anything(self):
        env = {"BACKUP_DATABASE_URL": "postgresql:///tradebot_test",
               "BACKUP_CHECK_DATABASE_URL": "postgresql:///some_other_project"}
        folder = os.path.join(tempfile.mkdtemp(), "backups")
        self.addCleanup(shutil.rmtree, os.path.dirname(folder))
        with mock.patch.object(records, "connect") as connect, mock.patch("subprocess.run") as tool, \
                mock.patch.object(backup, "report") as report:
            with self.assertRaises(SystemExit) as stop:
                quiet(backup.run, env, folder)
        self.assertIn("tradebot_restore_check", str(stop.exception))
        self.assertNotIn("some_other_project", str(stop.exception))
        connect.assert_not_called()
        tool.assert_not_called()
        report.assert_called_once()
        self.assertFalse(os.path.exists(folder))


class Folder(unittest.TestCase):
    def make_folder(self):
        folder = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, folder)
        return folder

    def old_backups(self, folder, n):
        names = [f"tradebot-202601{i:02d}-020000-000000.dump" for i in range(1, n + 1)]
        for name in names:
            with open(os.path.join(folder, name), "wb") as f:
                f.write(b"old")
        return names

    def foreign(self, folder):
        names = ["notes.txt", "tradebot-20250101.dump", "tradebot-20250101-020000-000000.dump.bak"]
        for name in names:
            with open(os.path.join(folder, name), "wb") as f:
                f.write(b"mine")
        os.mkdir(os.path.join(folder, "tradebot-20250101-020000-000000.dump"))
        return names + ["tradebot-20250101-020000-000000.dump"]


class TestPrune(Folder):
    def test_the_newest_14_stay_and_foreign_files_are_never_deleted(self):
        folder = self.make_folder()
        old, mine = self.old_backups(folder, 16), self.foreign(folder)
        backup.prune(folder, os.path.join(folder, old[-1]))
        self.assertEqual(sorted(os.listdir(folder)), sorted(old[2:] + mine))

    def test_the_new_backup_stays_even_when_the_clock_went_back(self):
        folder = self.make_folder()
        old = self.old_backups(folder, 15)
        backup.prune(folder, os.path.join(folder, old[0]))
        self.assertEqual(sorted(os.listdir(folder)), [old[0]] + old[2:])


def pg_tools_problem():
    """Why the tests that dump cannot run here, or None."""
    if not testdb.URL:
        return "TEST_DATABASE_URL is not set"
    with testdb.connect(testdb.URL) as c:
        server = c.info.server_version // 10000
    for tool in ("pg_dump", "pg_restore"):
        if not shutil.which(tool):
            return f"{tool} is not installed"
        text = subprocess.run([tool, "--version"], capture_output=True, text=True).stdout
        found = re.search(r"\) (\d+)", text)
        if not found or int(found.group(1)) < server:
            return f"{tool} is older than the server (PostgreSQL {server}): {text.strip()}"
    return None


class TestBackup(tc.DBBase, Folder):
    def setUp(self):
        testdb.need()
        problem = pg_tools_problem()
        if problem:
            self.skipTest(f"Backup test skipped: {problem}")
        super().setUp()
        self.check = testdb.other_database(CHECK)
        testdb.reset(url=self.check)
        self.folder = os.path.join(self.make_folder(), "backups")
        self.rec.set_capital_limit("dse", 5000)
        self.rec.set_capital_limit("cse", 7000)
        self.rec.add_message("dse", "warning", "t", "b")
        self.env = {"PATH": os.environ["PATH"], "BACKUP_DATABASE_URL": testdb.as_user("tradebot_owner"),
                    "BACKUP_CHECK_DATABASE_URL": self.check, "DATABASE_URL": testdb.as_user("tradebot_bot")}

    def back_up(self):
        return quiet(backup.run, self.env, self.folder, check_name=CHECK)

    def failures(self):
        return [m for m in self.rec.messages("dse") if m["kind"] == "run_failed"]

    def fails(self):
        before = os.listdir(self.folder) if os.path.isdir(self.folder) else []
        with self.assertRaises(SystemExit) as stop:
            self.back_up()
        self.assertEqual(os.listdir(self.folder) if os.path.isdir(self.folder) else [], before)
        self.assertEqual([m["body"] for m in self.failures()], [FAILED])
        for secret in (v for k, v in self.env.items() if k.startswith("BACKUP_")):
            self.assertNotIn(secret, str(stop.exception))

    def test_a_backup_is_restored_and_counted(self):
        path, out = self.back_up()
        self.assertRegex(os.path.basename(path), r"^tradebot-\d{8}-\d{6}-\d{6}\.dump$")
        self.assertEqual(os.listdir(self.folder), [os.path.basename(path)])
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with testdb.connect(self.check) as c:
            self.assertEqual(c.execute("SELECT count(*) FROM tradebot.capital_limits").fetchone()[0], 2)
        self.assertEqual(self.failures(), [])
        self.assertNotIn("postgresql", out)
        self.back_up()  # the schema in the check database is replaced
        self.assertEqual(len(os.listdir(self.folder)), 2)

    def test_only_the_schema_tradebot_is_replaced_and_dumped(self):
        with testdb.connect(self.check) as c:
            c.execute("DROP SCHEMA IF EXISTS keep_me CASCADE")
            c.execute("CREATE SCHEMA keep_me")
        self.back_up()
        with testdb.connect(self.check) as c:
            self.assertTrue(c.execute("SELECT 1 FROM pg_namespace WHERE nspname = 'keep_me'").fetchone())

    def test_the_fifteenth_backup_removes_the_oldest_and_no_foreign_file(self):
        os.makedirs(self.folder)
        old, mine = self.old_backups(self.folder, 14), self.foreign(self.folder)
        path, _ = self.back_up()
        self.assertEqual(sorted(os.listdir(self.folder)), sorted(old[1:] + mine + [os.path.basename(path)]))

    def test_a_failed_restore_keeps_every_good_backup(self):
        os.makedirs(self.folder)
        self.old_backups(self.folder, 14)
        # This user may not create a schema in the check database.
        self.env["BACKUP_CHECK_DATABASE_URL"] = make_conninfo(self.check, user="tradebot_bot")
        self.fails()

    def test_a_count_that_differs_fails(self):
        real = records.table_counts
        calls = []

        def counts(conn):
            found = real(conn)
            calls.append(1)
            return found if len(calls) == 1 else dict(found, messages=found["messages"] + 1)

        with mock.patch.object(records, "table_counts", counts):
            self.fails()

    def test_a_user_who_cannot_read_every_table_fails(self):
        self.env["BACKUP_DATABASE_URL"] = testdb.as_user("tradebot_server")
        self.fails()

    def test_a_missing_address_fails(self):
        del self.env["BACKUP_DATABASE_URL"]
        self.fails()

    def test_a_database_that_is_gone_says_so(self):
        gone = make_conninfo(testdb.URL, dbname="tradebot_gone_test")
        self.env.update(BACKUP_DATABASE_URL=gone, DATABASE_URL=gone)
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as stop:
            backup.run(self.env, self.folder, check_name=CHECK)
        self.assertIn("could not be recorded", out.getvalue())
        self.assertNotIn("dbname", out.getvalue() + str(stop.exception))

    def test_the_password_goes_through_the_environment(self):
        address, env = backup.tool_address("postgresql://u:s3cret@localhost/tradebot", {})
        self.assertNotIn("s3cret", address)
        self.assertEqual(env["PGPASSWORD"], "s3cret")
