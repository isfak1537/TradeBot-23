"""All storage, in PostgreSQL. SQL lives only here and in core/migrations/."""
import json
import os
import re
from decimal import Decimal

import psycopg
from psycopg import sql
from psycopg.types.json import Jsonb

SCHEMA = "tradebot"
MIGRATIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")


def connect(url, name):
    """name is the environment variable the URL came from. The URL is never printed: it may hold a password."""
    if not url:
        raise SystemExit(f"{name} is not set. See docs/DATABASE_SETUP.md. Nothing was done.")
    try:
        return psycopg.connect(url, autocommit=True, connect_timeout=10)
    except psycopg.Error:
        raise SystemExit(f"Cannot connect to the database. Check {name} and that PostgreSQL is running. Nothing was done.") from None


def use_schema(conn, schema):
    conn.execute(sql.SQL("SET search_path TO {}").format(sql.Identifier(schema)))


def migration_files(directory=MIGRATIONS):
    """[(number, path)] of the files named 0001_name.sql, 0002_name.sql and so on, without gaps."""
    found = []
    for f in sorted(os.listdir(directory)):
        if f.endswith(".sql"):
            m = re.fullmatch(r"(\d{4})_\w+\.sql", f)
            if not m:
                raise SystemExit(f"Migration file '{f}' is not named like 0001_name.sql")
            found.append((int(m.group(1)), os.path.join(directory, f)))
    if [n for n, _ in found] != list(range(1, len(found) + 1)):
        raise SystemExit("Migration numbers must be 0001, 0002 and so on, each used once")
    return found


def applied_versions(conn):
    return [r[0] for r in conn.execute("SELECT version FROM schema_migrations ORDER BY version")]


def newer_than_code(applied, files):
    if applied and applied[-1] > len(files):
        raise SystemExit(f"The database is at migration {applied[-1]}, newer than this code. Update the code. Nothing was done.")


def migrate(url=None, schema=SCHEMA, directory=MIGRATIONS):
    """Apply each new migration once, in its own transaction. Returns the numbers applied now."""
    files = migration_files(directory)
    with connect(url or os.environ.get("MIGRATE_DATABASE_URL"), "MIGRATE_DATABASE_URL") as conn:
        conn.execute("SELECT pg_advisory_lock(hashtext(%s))", (f"tradebot-migrate:{schema}",))  # one migration run at a time
        name = sql.Identifier(schema)
        conn.execute(sql.SQL("CREATE SCHEMA IF NOT EXISTS {}").format(name))
        conn.execute(sql.SQL("GRANT USAGE ON SCHEMA {} TO tradebot_bot, tradebot_server").format(name))
        use_schema(conn, schema)
        conn.execute("CREATE TABLE IF NOT EXISTS schema_migrations "
                     "(version integer PRIMARY KEY, applied timestamptz NOT NULL DEFAULT now())")
        applied = applied_versions(conn)
        newer_than_code(applied, files)
        done = []
        for number, file in files:
            if number in applied:
                continue
            with open(file, encoding="utf-8") as f:
                text = f.read()
            try:
                with conn.transaction():
                    conn.execute(text)
                    conn.execute("INSERT INTO schema_migrations (version) VALUES (%s)", (number,))
            except psycopg.Error as e:
                raise SystemExit(f"Migration {number} failed and was rolled back: {e}") from None
            done.append(number)
        return done


def numeric(x):
    """The exact shortest form of a float, so reading it back gives the same float."""
    return Decimal(repr(float(x)))


class Records:
    def __init__(self, url=None, schema=SCHEMA):
        self.db = connect(url or os.environ.get("DATABASE_URL"), "DATABASE_URL")
        try:
            use_schema(self.db, schema)
            try:
                applied = applied_versions(self.db)
            except psycopg.errors.UndefinedTable:
                applied = []
            files = migration_files()
            newer_than_code(applied, files)
            if len(applied) < len(files):
                raise SystemExit("The database is not migrated. Run: python run.py migrate. Nothing was done.")
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def transaction(self):
        """Everything written inside is saved together, or not at all."""
        return self.db.transaction()

    def save_report(self, market, strategy, h, passed, summary):
        self.db.execute("INSERT INTO reports (market, strategy, strategy_hash, passed, summary) VALUES (%s,%s,%s,%s,%s)",
                        (market, strategy, h, bool(passed), json.dumps(summary)))

    def latest_report(self, market, strategy):
        row = self.db.execute("SELECT strategy_hash, passed, summary, created FROM reports WHERE market=%s AND strategy=%s ORDER BY id DESC LIMIT 1",
                              (market, strategy)).fetchone()
        if not row:
            return None
        created = row[3].astimezone().replace(tzinfo=None).isoformat(timespec="seconds")
        return {"strategy_hash": row[0], "passed": row[1], "summary": json.loads(row[2]), "created": created}

    def state_row(self, market, book):
        """Each market has a paper book and a real book."""
        return market if book == "paper" else f"{market}:{book}"

    def get_state(self, market, book="paper"):
        row = self.db.execute("SELECT state FROM state WHERE market=%s", (self.state_row(market, book),)).fetchone()
        if not row:
            return None
        state = row[0]
        if "positions" in state:
            state["positions"] = dict(state["positions"])
        return state

    def put_state(self, market, state, book="paper"):
        if "positions" in state:
            # jsonb reorders the names in an object, and the order of held shares decides the order of sells and sums.
            state = dict(state, positions=list(state["positions"].items()))
        self.db.execute("INSERT INTO state (market, state) VALUES (%s,%s) "
                        "ON CONFLICT (market) DO UPDATE SET state = excluded.state, updated = now()",
                        (self.state_row(market, book), Jsonb(state)))

    def add_paper_day(self, market, h, date, equity):
        self.db.execute("INSERT INTO paper_days (market, strategy_hash, date, equity) VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT (market, strategy_hash, date) DO UPDATE SET equity = excluded.equity",
                        (market, h, date, numeric(equity)))

    def paper_day_count(self, market, h):
        return self.db.execute("SELECT count(*) FROM paper_days WHERE market=%s AND strategy_hash=%s", (market, h)).fetchone()[0]

    def paper_days(self, market, h):
        rows = self.db.execute("SELECT date, equity FROM paper_days WHERE market=%s AND strategy_hash=%s ORDER BY date", (market, h))
        return [(d.isoformat(), float(e)) for d, e in rows]

    def add_order(self, market, mode, fill):
        # alert and live share the real book, so they share one key: an order is recorded once across both.
        mark = "" if mode == "paper" else "real:"
        key = f"{market}:{mark}{fill['date']}:{fill['symbol']}:{fill['side']}"
        # ON CONFLICT, not an error: an error would spoil the whole transaction of the run.
        done = self.db.execute("INSERT INTO orders (key, market, date, symbol, side, qty, price, mode, reason) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key) DO NOTHING",
                               (key, market, fill["date"], fill["symbol"], fill["side"], int(fill["qty"]), numeric(fill["price"]), mode, fill["reason"]))
        return done.rowcount == 1

    def orders(self, market):
        """[(date, symbol, side, qty, price, mode, reason)]"""
        rows = self.db.execute("SELECT date, symbol, side, qty, price, mode, reason FROM orders WHERE market=%s "
                               'ORDER BY date, symbol COLLATE "C", side, mode', (market,))
        return [(r[0].isoformat(), r[1], r[2], r[3], float(r[4]), r[5], r[6]) for r in rows]
