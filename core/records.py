"""All storage, in PostgreSQL. SQL lives only here and in core/migrations/."""
import contextlib
import hashlib
import json
import os
import re
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

import psycopg
from psycopg import sql
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

SCHEMA = "tradebot"
MIGRATIONS = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
BOOK_MODES = {"paper": ["paper"], "real": ["alert", "live"]}  # alert and live share the real book
SIGNAL_COLUMNS = ("id", "market", "currency", "mode", "signal_date", "trade_date", "symbol", "side", "suggested_qty",
                  "last_close", "low_balance", "available", "one_share_cost", "state", "news_result", "needs_confirm",
                  "reason", "news_reason", "news_checked")
SIGNAL_NUMBERS = ("suggested_qty", "last_close", "available", "one_share_cost")
UNDO_WINDOW = timedelta(seconds=30)  # after a stop the client may undo it without the password
NEWS_EVENTS = ("trading_halt", "z_category", "regulator_action", "audit_problem", "default_or_fraud", "earnings",
               "dividend", "ownership_change", "price_sensitive", "policy_or_economy", "market_move", "other")
SEVERE_EVENTS = NEWS_EVENTS[:5]  # bad news of these blocks a buy
NEWS_DIRECTIONS = ("good", "bad", "neutral")
STANCES = ("caution", "neutral", "favourable")
UNFINISHED = ("sending", "open", "partially_filled", "unknown")  # broker orders that may still change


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


# ---- for the backup (core/backup.py)


def table_counts(conn):
    """{table: rows} of every table in the schema tradebot."""
    names = [r[0] for r in conn.execute("SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename", (SCHEMA,))]
    query = sql.SQL("SELECT count(*) FROM {}")
    return {n: conn.execute(query.format(sql.Identifier(SCHEMA, n))).fetchone()[0] for n in names}


@contextlib.contextmanager
def snapshot(conn):
    """Yields (snapshot id, row counts). pg_dump given this id sees exactly the counted rows while the block is open."""
    with conn.transaction():
        conn.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY")
        name = conn.execute("SELECT pg_export_snapshot()").fetchone()[0]
        yield name, table_counts(conn)


def empty_check_database(conn, name):
    """Drop the schema tradebot in the check database, and nothing else. Two backups never restore into it at once."""
    if conn.execute("SELECT current_database()").fetchone()[0] != name:
        raise SystemExit(f"The check database is not {name}. Nothing was dropped.")
    conn.execute("SELECT pg_advisory_lock(hashtext('tradebot-restore-check'))")  # until the connection closes
    conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(SCHEMA)))


def numeric(x):
    """The exact shortest form of a float, so reading it back gives the same float."""
    return Decimal(repr(float(x)))


def amount(qty):
    """A quantity for the database: a whole number without ".0", a fraction as it is."""
    return Decimal(int(qty)) if float(qty).is_integer() else numeric(qty)


def plain(row):
    """A row as Python values: dates as text, numeric as int when whole and float otherwise."""
    for k, v in row.items():
        if isinstance(v, Decimal):
            row[k] = int(v) if v == v.to_integral_value() else float(v)
        elif isinstance(v, date) and not isinstance(v, datetime):
            row[k] = v.isoformat()
    return row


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
        return len(self.paper_days(market, h))

    def paper_days(self, market, h):
        """Days from the date the paper book started; all of them when the book has no start date."""
        since = (self.get_state(market) or {}).get("since")
        rows = self.db.execute("SELECT date, equity FROM paper_days WHERE market=%s AND strategy_hash=%s "
                               "AND date >= coalesce(%s::date, '-infinity') ORDER BY date", (market, h, since))
        return [(d.isoformat(), float(e)) for d, e in rows]

    def add_order(self, market, mode, fill):
        # alert and live share the real book, so they share one key: an order is recorded once across both.
        mark = "" if mode == "paper" else "real:"
        key = f"{market}:{mark}{fill['date']}:{fill['symbol']}:{fill['side']}"
        # ON CONFLICT, not an error: an error would spoil the whole transaction of the run.
        ret = None if fill.get("ret") is None else numeric(fill["ret"])
        done = self.db.execute("INSERT INTO orders (key, market, date, symbol, side, qty, price, mode, reason, ret) "
                               "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key) DO NOTHING",
                               (key, market, fill["date"], fill["symbol"], fill["side"], amount(fill["qty"]), numeric(fill["price"]),
                                mode, fill["reason"], ret))
        return done.rowcount == 1

    def put_fill(self, signal_id, market, mode, fill):
        """The fill that the client reported for one signal. A corrected answer updates its row."""
        ret = None if fill.get("ret") is None else numeric(fill["ret"])
        self.db.execute("INSERT INTO orders (key, market, date, symbol, side, qty, price, mode, reason, ret) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (key) DO UPDATE SET "
                        "qty = excluded.qty, price = excluded.price, ret = excluded.ret",
                        (f"sig:{signal_id}", market, fill["date"], fill["symbol"], fill["side"], amount(fill["qty"]),
                         numeric(fill["price"]), mode, fill["reason"], ret))

    def void_fill(self, signal_id):
        """The client says this order was not filled after all. The bot deletes nothing: a row with qty 0 is not a trade."""
        self.db.execute("UPDATE orders SET qty = 0, ret = NULL WHERE key = %s", (f"sig:{signal_id}",))

    def sale_returns(self, market, book, since=None):
        """The return after fees of each sale in this book ("paper" or "real"), from the date `since` when given.
        A buy has no return, and a fill the client took back has qty 0, so neither is a sale."""
        rows = self.db.execute("SELECT ret FROM orders WHERE market=%s AND mode = ANY(%s) AND side = 'SELL' AND qty > 0 "
                               "AND ret IS NOT NULL AND date >= coalesce(%s::date, '-infinity') ORDER BY date",
                               (market, BOOK_MODES[book], since))
        return [float(r[0]) for r in rows]

    def orders(self, market):
        """[(date, symbol, side, qty, price, mode, reason)]"""
        rows = self.db.execute("SELECT date, symbol, side, qty, price, mode, reason FROM orders WHERE market=%s "
                               'ORDER BY date, symbol COLLATE "C", side, mode', (market,))
        return [(r[0].isoformat(), r[1], r[2], int(r[3]) if r[3] == int(r[3]) else float(r[3]), float(r[4]), r[5], r[6])
                for r in rows]

    def add_signal(self, row):
        """Writing the same signal twice does nothing."""
        values = [numeric(row[c]) if c in SIGNAL_NUMBERS and row[c] is not None else row[c] for c in SIGNAL_COLUMNS]
        query = sql.SQL("INSERT INTO signals ({}) VALUES ({}) ON CONFLICT (id) DO NOTHING").format(
            sql.SQL(", ").join(map(sql.Identifier, SIGNAL_COLUMNS)),
            sql.SQL(", ").join(sql.Placeholder() * len(SIGNAL_COLUMNS)))
        return self.db.execute(query, values).rowcount == 1

    def signals(self, market):
        columns = sql.SQL(", ").join(map(sql.Identifier, SIGNAL_COLUMNS + ("filled_qty", "filled_price")))
        with self.db.cursor(row_factory=dict_row) as cur:
            cur.execute(sql.SQL('SELECT {} FROM signals WHERE market=%s ORDER BY id COLLATE "C"').format(columns), (market,))
            return [plain(r) for r in cur]

    # Every change below names state = 'waiting' in the update itself. PostgreSQL checks it again after waiting for
    # another writer, so an answer that the client sends at the same moment is never overwritten.

    def fill_signal(self, market, fill):
        """Paper only: the book filled this order, so its waiting row says so."""
        self.db.execute("UPDATE signals SET state = 'filled', filled_qty = %s, filled_price = %s "
                        "WHERE market=%s AND mode = 'paper' AND symbol=%s AND side=%s AND signal_date < %s AND state = 'waiting' "
                        "AND news_result <> 'block'",
                        (numeric(fill["qty"]), numeric(fill["price"]), market, fill["symbol"], fill["side"], fill["date"]))

    def close_signals(self, market, book, before, keep=()):
        """Expire the waiting rows of a book that are older than `before`, except the ids in `keep`."""
        self.db.execute("UPDATE signals SET state = 'expired' WHERE market=%s AND mode = ANY(%s) AND signal_date < %s "
                        "AND NOT id = ANY(%s::text[]) AND state = 'waiting'",
                        (market, BOOK_MODES[book], before, list(keep)))

    def expire_signals(self, market, book):
        """Expire every waiting row of a book that this run does not use."""
        self.db.execute("UPDATE signals SET state = 'expired' WHERE market=%s AND mode = ANY(%s) AND state = 'waiting'",
                        (market, BOOK_MODES[book]))

    def put_equity(self, market, book, mode, date, value, cash, start_value, without=None):
        """without is the value of the paper book without news. The real book has none, so both values are the same."""
        value, without = numeric(value), numeric(value if without is None else without)
        self.db.execute("INSERT INTO equity (market, book, mode, date, with_news, without_news, cash, start_value) "
                        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s) ON CONFLICT (market, book, date) DO UPDATE SET "
                        "mode = excluded.mode, with_news = excluded.with_news, without_news = excluded.without_news, "
                        "cash = excluded.cash, start_value = excluded.start_value",
                        (market, book, mode, date, value, without, numeric(cash), numeric(start_value)))

    def equity(self, market, book):
        with self.db.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT date, mode, with_news, without_news, cash, start_value FROM equity "
                        "WHERE market=%s AND book=%s ORDER BY date", (market, book))
            return [plain(r) for r in cur]

    def set_capital_limit(self, market, amount, set_by="lead"):
        if set_by == "client":
            # The app's server may insert only market and max_capital. The database writes 'client' itself.
            self.db.execute("INSERT INTO capital_limits (market, max_capital) VALUES (%s,%s)", (market, numeric(amount)))
            return
        self.db.execute("INSERT INTO capital_limits (market, max_capital, set_by) VALUES (%s,%s,%s)",
                        (market, numeric(amount), set_by))

    def capital_limit(self, market):
        """The newest limit of the market, or None when nobody has set one."""
        row = self.db.execute("SELECT max_capital FROM capital_limits WHERE market=%s ORDER BY id DESC LIMIT 1",
                              (market,)).fetchone()
        return float(row[0]) if row else None

    # ---- stop and resume. run.py and the app's server both call these, so both give the same result.

    def lock_flags(self):
        """Inside a transaction: a stop or resume waits until this one is saved. Reading is not blocked."""
        self.db.execute("LOCK TABLE flags IN SHARE MODE")

    def flags(self, market):
        with self.db.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT stopped, changed_by, changed_at, undo_until, expired_ids, resumed_at FROM flags WHERE market=%s",
                        (market,))
            row = cur.fetchone()
        if row and row["resumed_at"]:
            row["resumed_at"] = row["resumed_at"].astimezone(timezone.utc).isoformat()  # the books compare this text
        return row

    def _flag_row(self, market, by, now):
        """The row of a market, made if missing and locked. The insert also waits for a run that is saving."""
        self.db.execute("INSERT INTO flags (market, stopped, changed_by, changed_at) VALUES (%s, false, %s, %s) "
                        "ON CONFLICT (market) DO NOTHING", (market, by, now))
        self.db.execute("SELECT market FROM flags WHERE market=%s FOR UPDATE", (market,))
        return self.flags(market)

    def stop(self, market, by, now):
        """Silence a market. Its waiting orders expire; nothing is sold. Returns the time until which it can be undone."""
        with self.db.transaction():
            flag = self._flag_row(market, by, now)
            if flag["stopped"]:
                return flag["undo_until"]  # already stopped: keep the first undo time
            expired = [r[0] for r in self.db.execute(
                "UPDATE signals SET state = 'expired' WHERE market=%s AND state = 'waiting' RETURNING id", (market,))]
            until = now + UNDO_WINDOW
            self.db.execute("UPDATE flags SET stopped = true, changed_by=%s, changed_at=%s, undo_until=%s, expired_ids=%s "
                            "WHERE market=%s", (by, now, until, expired, market))
            return until

    def resume(self, market, by, now, password_ok):
        """Returns "undone", "resumed", "not_stopped" or "password_needed". Only "resumed" changes what the books do."""
        with self.db.transaction():
            flag = self._flag_row(market, by, now)
            halted = self.halted(market)
            if not flag["stopped"] and not halted:
                return "not_stopped"
            undo = flag["stopped"] and not halted and now < flag["undo_until"]
            if not undo and not password_ok:
                return "password_needed"
            if undo:  # bring back only the rows this stop expired and nobody answered since
                self.db.execute("UPDATE signals SET state = 'waiting' WHERE id = ANY(%s::text[]) AND state = 'expired'",
                                (flag["expired_ids"],))
            # resumed_at is the last resume that was not an undo. An undone stop leaves it as it was.
            self.db.execute("UPDATE flags SET stopped = false, changed_by=%s, changed_at=%s, undo_until = NULL, "
                            "expired_ids = '{}', resumed_at = CASE WHEN %s THEN resumed_at ELSE %s END WHERE market=%s",
                            (by, now, undo, now, market))
            return "undone" if undo else "resumed"

    def halted(self, market, book=None):
        """True when the book (by default that of the running mode) stopped at its loss limit and no resume came after."""
        if book is None:
            safety = self.safety(market)
            book = "real" if safety and safety["mode"] in BOOK_MODES["real"] else "paper"
        state = self.get_state(market, book)
        if not state or not state.get("halted"):
            return False
        flag = self.flags(market)
        return (flag["resumed_at"] if flag else None) == state.get("seen_resume")

    # ---- signals that a stop or a new issue needs to know about

    def latest_issue(self, signal_id):
        """(id, state, number) of the newest row issued as signal_id, signal_id-2, signal_id-3 ..., or None."""
        row = self.db.execute(
            "SELECT id, state, CASE WHEN id = %(id)s THEN 1 ELSE substr(id, length(%(id)s) + 2)::int END AS n FROM signals "
            "WHERE id = %(id)s OR (starts_with(id, %(id)s || '-') AND substr(id, length(%(id)s) + 2) ~ '^[0-9]+$') "
            "ORDER BY n DESC LIMIT 1", {"id": signal_id}).fetchone()
        return row

    def answered(self, market, book, symbol, side):
        """True when the client placed or filled the newest row of this share and side."""
        row = self.db.execute("SELECT state FROM signals WHERE market=%s AND mode = ANY(%s) AND symbol=%s AND side=%s "
                              "ORDER BY signal_date DESC, created DESC, id DESC LIMIT 1",
                              (market, BOOK_MODES[book], symbol, side)).fetchone()
        return bool(row) and row[0] in ("placed", "filled")

    # ---- the outbox, the runs and the safety row

    def add_message(self, market, kind, title, body, signal_id=None, created=None):
        self.db.execute("INSERT INTO messages (market, kind, title, body, signal_id, created) "
                        "VALUES (%s,%s,%s,%s,%s,coalesce(%s, now()))", (market, kind, title, body, signal_id, created))

    def messages(self, market):
        with self.db.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT kind, title, body, signal_id, created, sent, tries FROM messages WHERE market=%s ORDER BY id",
                        (market,))
            return cur.fetchall()

    def sent_today(self, market, kind, body):
        return self.db.execute(
            "SELECT 1 FROM messages WHERE market=%s AND kind=%s AND body=%s "
            "AND (created AT TIME ZONE 'Asia/Dhaka')::date = (now() AT TIME ZONE 'Asia/Dhaka')::date",
            (market, kind, body)).fetchone() is not None

    def lock_reminder(self, market):
        """Inside a transaction: two reminders of one market never run at once."""
        self.db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"tradebot-remind:{market}",))

    def unanswered(self, market, today, placed=False):
        """[(id, trade_date, mode)] of orders that need an answer, newest trade_date first. placed: those the client
        placed and has not yet reported a result for."""
        which = "state = 'placed'" if placed else "state = 'waiting' AND NOT low_balance AND news_result <> 'block'"
        rows = self.db.execute(f"SELECT id, trade_date, mode FROM signals WHERE market=%s AND {which} AND needs_confirm "
                               'AND trade_date <= %s ORDER BY trade_date DESC, id COLLATE "C"', (market, today))
        return [(i, d.isoformat(), mode) for i, d, mode in rows]

    def reminded(self, market, trade_date):
        """True when a reminder for waiting orders of this trade date exists."""
        return self.db.execute("SELECT 1 FROM messages m JOIN signals s ON s.id = m.signal_id "
                               "WHERE m.market=%s AND m.kind = 'answer_due' AND s.trade_date=%s AND strpos(m.title, 'ফল বাকি') = 0",
                               (market, trade_date)).fetchone() is not None

    def reminded_between(self, market, title, start, end):
        """True when a reminder with this title was written from start up to end."""
        return self.db.execute("SELECT 1 FROM messages WHERE market=%s AND kind = 'answer_due' AND strpos(title, %s) > 0 "
                               "AND created >= %s AND created < %s", (market, title, start, end)).fetchone() is not None

    # ---- the client's answers

    def signal_rows(self, market, modes, state=None):
        """Signal rows of a book, in one state or in all."""
        return self._rows("SELECT * FROM signals WHERE market=%s AND mode = ANY(%s) AND (%s::text IS NULL OR state = %s) "
                          'ORDER BY trade_date, id COLLATE "C"', (market, modes, state, state))

    @contextlib.contextmanager
    def run_lock(self, market):
        """Yields False when another daily run of this market holds the lock. Never waits."""
        key = f":tradebot-daily:{market}"
        got = self.db.execute("SELECT pg_try_advisory_lock(hashtext(current_schema() || %s))", (key,)).fetchone()[0]
        try:
            yield got
        finally:
            if got and not self.db.closed:  # a closed connection has given the lock back
                self.db.execute("SELECT pg_advisory_unlock(hashtext(current_schema() || %s))", (key,))

    # ---- the watchdog (core/watchdog.py)

    def lock_watchdog(self, market):
        """Inside a transaction: two watchdogs of one market never run at once."""
        self.db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"tradebot-watchdog:{market}",))

    def daily_run_done(self, market, start, end):
        """True when a daily run that finished from start up to end went well. A news run does not count."""
        return self.db.execute("SELECT 1 FROM runs WHERE market=%s AND command = 'daily' AND ok "
                               "AND finished >= %s AND finished < %s", (market, start, end)).fetchone() is not None

    def message_between(self, market, kind, body, start, end):
        return self.db.execute("SELECT 1 FROM messages WHERE market=%s AND kind=%s AND body=%s AND created >= %s "
                               "AND created < %s", (market, kind, body, start, end)).fetchone() is not None

    def start_run(self, command, market):
        return self.db.execute("INSERT INTO runs (command, market) VALUES (%s,%s) RETURNING id", (command, market)).fetchone()[0]

    def finish_run(self, run_id, ok, message=""):
        self.db.execute("UPDATE runs SET finished = now(), ok=%s, message=%s WHERE id=%s", (ok, message, run_id))

    def put_safety(self, row):
        values = dict(row, checks=Jsonb(row["checks"]))
        for k in ("daily_loss_limit_pct", "total_loss_limit_pct", "stop_value", "capital_used"):
            values[k] = None if values[k] is None else numeric(values[k])
        columns = [sql.Identifier(c) for c in values]
        self.db.execute(sql.SQL("INSERT INTO safety ({}, checked_at) VALUES ({}, now()) ON CONFLICT (market) DO UPDATE SET "
                                "{}, checked_at = now()").format(
            sql.SQL(", ").join(columns), sql.SQL(", ").join(sql.Placeholder() * len(columns)),
            sql.SQL(", ").join(sql.SQL("{0} = excluded.{0}").format(c) for c in columns)), list(values.values()))

    def safety(self, market):
        with self.db.cursor(row_factory=dict_row) as cur:
            cur.execute("SELECT market, currency, mode, requested_mode, checks, daily_loss_limit_pct, total_loss_limit_pct, "
                        "stop_value, capital_used, paper_days, paper_days_required, checked_at FROM safety WHERE market=%s",
                        (market,))
            row = cur.fetchone()
        return plain(row) if row else None

    # ---- news (core/news.py)

    def lock_book(self, market):
        """Inside a transaction: whoever changes the books of a market waits for the one before."""
        self.db.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (f"tradebot-book:{market}",))

    def save_news(self, market, symbol, item, now):
        """One row per market, share and link. Reading a link again never makes the saved item milder: the event and
        direction change only to a more severe pair, and the date only to a newer one. Returns the row's id."""
        severity = ("CASE WHEN {0}.direction <> 'bad' THEN 0 WHEN {0}.event = ANY(%(severe)s::text[]) THEN 2 ELSE 1 END")
        worse = f"{severity.format('excluded')} > {severity.format('news')}"
        keep = ", ".join(f"{c} = CASE WHEN {worse} THEN excluded.{c} ELSE news.{c} END"
                         for c in ("headline", "event", "direction"))
        return self.db.execute(
            "INSERT INTO news (market, symbol, headline, event, direction, url, published, checked_at) VALUES "
            "(%(market)s, %(symbol)s, %(headline)s, %(event)s, %(direction)s, %(url)s, %(published)s, %(now)s) "
            f"ON CONFLICT (market, symbol, url) DO UPDATE SET {keep}, "
            "published = GREATEST(news.published, excluded.published), checked_at = excluded.checked_at RETURNING id",
            dict(item, market=market, symbol=symbol, now=now, severe=list(SEVERE_EVENTS))).fetchone()[0]

    def recent_news(self, market, symbol, since):
        """symbol None is the news of the whole market."""
        return self._rows("SELECT id, headline, event, direction, url, published FROM news WHERE market=%s "
                          "AND symbol IS NOT DISTINCT FROM %s AND published >= %s ORDER BY id", (market, symbol, since))

    def news_for_app(self, market, symbol=None, limit=200):
        """Saved news of a market for the app, newest first, at most `limit` items. symbol None: every item of the
        market, shares and the whole market; a name: only that share."""
        where, values = ("", (market, limit)) if symbol is None else (" AND symbol = %s", (market, symbol, limit))
        return self._rows("SELECT symbol, headline, event, direction, url, published, checked_at FROM news WHERE market=%s"
                          f"{where} ORDER BY published DESC, id DESC LIMIT %s", values)

    def add_suggestion(self, market, symbol, signal_id, stance, text, urls):
        self.db.execute("INSERT INTO suggestions (market, symbol, signal_id, stance, text, urls) VALUES (%s,%s,%s,%s,%s,%s)",
                        (market, symbol, signal_id, stance, text, list(urls)))

    def put_decision(self, signal_id, result, reason, news_ids):
        self.db.execute("INSERT INTO decisions (signal_id, result, reason, news_ids) VALUES (%s,%s,%s,%s) "
                        "ON CONFLICT (signal_id) DO UPDATE SET result = excluded.result, reason = excluded.reason, "
                        "news_ids = excluded.news_ids, created = now()", (signal_id, result, reason or "", list(news_ids)))

    def set_news(self, signal_id, result, reason, checked):
        self.db.execute("UPDATE signals SET news_result=%s, news_reason=%s, news_checked=%s WHERE id=%s",
                        (result, reason, checked, signal_id))

    def open_buys(self, market, modes, from_date):
        """Buys that are waiting or placed and whose trade date is not over."""
        return self._rows("SELECT * FROM signals WHERE market=%s AND mode = ANY(%s) AND side = 'BUY' AND trade_date >= %s "
                          "AND state IN ('waiting', 'placed') ORDER BY id COLLATE \"C\"", (market, modes, from_date))

    # ---- orders that the bot sends to a broker itself (core/executor.py)

    def lock_market(self, market, wait=False):
        """One run at a time changes the books or the orders of a market: execute, daily, news and repair. The lock ends
        with unlock_market, or with the connection if the process dies. Returns False when it is taken and wait is off."""
        key = f":tradebot-market:{market}"
        if wait:
            self.db.execute("SELECT pg_advisory_lock(hashtext(current_schema() || %s))", (key,))
            return True
        return self.db.execute("SELECT pg_try_advisory_lock(hashtext(current_schema() || %s))", (key,)).fetchone()[0]

    def unlock_market(self, market):
        if not self.db.closed:  # a closed connection has given the lock back
            self.db.execute("SELECT pg_advisory_unlock(hashtext(current_schema() || %s))", (f":tradebot-market:{market}",))

    def _rows(self, query, values):
        with self.db.cursor(row_factory=dict_row) as cur:
            cur.execute(query, values)
            return [plain(r) for r in cur.fetchall()]

    # ---- Bonus shares (core/events.py). The server may read both tables and add an arrival, nothing else.

    def add_event(self, event):
        """event as core.events.check returns it. Returns its id, or None when this share has one of this kind that day."""
        row = self.db.execute(
            "INSERT INTO events (market, symbol, kind, ratio, first_day, credit_date, link) VALUES (%s,%s,%s,%s,%s,%s,%s) "
            "ON CONFLICT (market, symbol, first_day, kind) WHERE cancelled IS NULL DO NOTHING RETURNING id",
            (event["market"], event["symbol"], event["kind"], None if event["ratio"] is None else numeric(event["ratio"]),
             event["first_day"], event["credit_date"], event["link"])).fetchone()
        return row[0] if row else None

    def events(self, market, cancelled=False):
        """The events of a market by first day. Cancelled ones only when asked for."""
        return self._rows("SELECT * FROM events WHERE market=%s AND (%s OR cancelled IS NULL) ORDER BY first_day, id",
                          (market, cancelled))

    def cancel_event(self, event_id):
        return self.db.execute("UPDATE events SET cancelled = now() WHERE id=%s AND cancelled IS NULL",
                               (event_id,)).rowcount == 1

    def set_credit_date(self, event_id, day):
        return self.db.execute("UPDATE events SET credit_date=%s WHERE id=%s AND cancelled IS NULL",
                               (day, event_id)).rowcount == 1

    def add_arrival(self, event_id, book, qty):
        """qty is the total that has arrived for this event in the book "paper" or "real"."""
        self.db.execute("INSERT INTO event_arrivals (event_id, book, qty) VALUES (%s,%s,%s)", (event_id, book, numeric(qty)))

    def arrivals(self, market):
        return self._rows("SELECT a.* FROM event_arrivals a JOIN events e ON e.id = a.event_id WHERE e.market=%s "
                          "ORDER BY a.id", (market,))

    def unfinished_orders(self, market):
        return self._rows('SELECT * FROM broker_orders WHERE market=%s AND state = ANY(%s) ORDER BY created, client_order_id',
                          (market, list(UNFINISHED)))

    def broker_fills(self, market, mode):
        return self._rows("SELECT * FROM broker_orders WHERE market=%s AND mode=%s AND filled_qty > 0", (market, mode))

    def broker_rows(self, market, modes):
        """What the broker has filled, as the signal rows that a book takes (Book.take)."""
        return self._rows("SELECT s.id, s.symbol, s.side, s.trade_date, s.reason, s.mode, 'filled' AS state, "
                          "b.filled_qty, b.filled_price FROM broker_orders b JOIN signals s ON s.id = b.client_order_id "
                          'WHERE b.market=%s AND b.mode = ANY(%s) AND b.filled_qty > 0 ORDER BY s.trade_date, s.id COLLATE "C"',
                          (market, modes))

    def add_broker_order(self, client_order_id, market, mode, symbol, side, qty, limit_price):
        """Save an order before it is sent. Returns it, or None when this signal already has one."""
        rows = self._rows("INSERT INTO broker_orders (client_order_id, market, mode, symbol, side, qty, limit_price, state) "
                          "VALUES (%s,%s,%s,%s,%s,%s,%s,'sending') ON CONFLICT (client_order_id) DO NOTHING RETURNING *",
                          (client_order_id, market, mode, symbol, side, numeric(qty), numeric(limit_price)))
        return rows[0] if rows else None

    def update_broker_order(self, client_order_id, state, filled_qty, filled_price, acknowledged):
        self.db.execute("UPDATE broker_orders SET state=%s, filled_qty=%s, filled_price=%s, acknowledged=%s, updated=now() "
                        "WHERE client_order_id=%s", (state, numeric(filled_qty),
                        None if filled_price is None else numeric(filled_price), acknowledged, client_order_id))

    def signal(self, signal_id):
        rows = self._rows("SELECT * FROM signals WHERE id=%s", (signal_id,))
        return rows[0] if rows else None

    def set_signal(self, signal_id, state, filled_qty, filled_price):
        """For an order the bot sends itself: the broker's word is what happened."""
        self.db.execute("UPDATE signals SET state=%s, filled_qty=%s, filled_price=%s WHERE id=%s",
                        (state, numeric(filled_qty), None if filled_price is None else numeric(filled_price), signal_id))

    def sendable_signals(self, market, mode, trade_date):
        """Waiting rows of this trading day that the bot may send, sells first. A blocked buy is never sent."""
        return self._rows("SELECT * FROM signals WHERE market=%s AND mode=%s AND trade_date=%s AND state = 'waiting' "
                          "AND NOT needs_confirm AND NOT low_balance AND (side = 'SELL' OR news_result <> 'block') "
                          'ORDER BY side DESC, id COLLATE "C"', (market, mode, trade_date))

    def block(self, market, kind):
        """The shares that stop the executor for this reason; empty when it is not blocked."""
        row = self.db.execute("SELECT symbols FROM broker_blocks WHERE market=%s AND kind=%s", (market, kind)).fetchone()
        return row[0] if row else []

    def put_block(self, market, kind, symbols):
        self.db.execute("INSERT INTO broker_blocks (market, kind, symbols) VALUES (%s,%s,%s) "
                        "ON CONFLICT (market, kind) DO UPDATE SET symbols = excluded.symbols, since = "
                        "CASE WHEN broker_blocks.symbols = '{}' THEN now() ELSE broker_blocks.since END",
                        (market, kind, list(symbols)))

    # ---- For the app's server (task P5). It connects as tradebot_server and may only do what docs/DATA.md allows.

    def last_daily_run(self, market):
        """The newest `daily` run of a market, or None. A news check is not a run with new prices, so it never counts.
        A run that has not finished is not ok."""
        rows = self._rows("SELECT started, finished, ok, message FROM runs WHERE market=%s AND command = 'daily' "
                          "ORDER BY id DESC LIMIT 1", (market,))
        if not rows:
            return None
        return dict(rows[0], ok=bool(rows[0]["ok"]))

    def decision(self, signal_id):
        """{result, reason, news_ids} of a signal, or None."""
        rows = self._rows("SELECT result, reason, news_ids FROM decisions WHERE signal_id=%s", (signal_id,))
        return rows[0] if rows else None

    def newest_suggestion(self, signal_id):
        """Claude's newest opinion on a signal, {stance, text, urls}, or None."""
        rows = self._rows("SELECT stance, text, urls FROM suggestions WHERE signal_id=%s ORDER BY id DESC LIMIT 1",
                          (signal_id,))
        return rows[0] if rows else None

    def news_by_ids(self, ids):
        return self._rows("SELECT id, symbol, headline, event, direction, url, published FROM news WHERE id = ANY(%s) "
                          "ORDER BY id", (list(ids),))

    def latest_skip(self, signal_id):
        """The reason the client gave with the newest skip of this signal, or None."""
        row = self.db.execute("SELECT reason FROM confirmations WHERE signal_id=%s AND answer = 'skipped' "
                              "ORDER BY id DESC LIMIT 1", (signal_id,)).fetchone()
        return row[0] if row else None

    def answer(self, signal_id, answer, qty=None, price=None, reason=None, check=None):
        """The client's answer ('placed', 'filled' or 'skipped'). The signal row is locked first, because the bot may
        expire a waiting order at this very moment. check(row) sees the locked row and may raise to refuse. The answer
        and the change of the signal are saved together, or not at all. A skip clears quantity and price, also after
        a fill ('I did not buy it after all'). Returns the signal row, or None when there is no such signal."""
        with self.db.transaction():
            rows = self._rows("SELECT * FROM signals WHERE id=%s FOR UPDATE", (signal_id,))
            if not rows:
                return None
            if check is not None:
                check(rows[0])
            filled = answer == "filled"
            self.db.execute("INSERT INTO confirmations (signal_id, answer, qty, price, reason) VALUES (%s,%s,%s,%s,%s)",
                            (signal_id, answer, numeric(qty) if filled else None, numeric(price) if filled else None,
                             reason))
            self.db.execute("UPDATE signals SET state=%s, filled_qty=%s, filled_price=%s WHERE id=%s",
                            (answer, numeric(qty) if filled else 0, numeric(price) if filled else None, signal_id))
            return self.signal(signal_id)

    def register_device(self, installation_id, platform):
        """A phone for notifications. The same phone again changes nothing but its time, and a removed one is alive again."""
        self.db.execute("INSERT INTO devices (installation_id, platform) VALUES (%s,%s) ON CONFLICT (installation_id) "
                        "DO UPDATE SET platform = excluded.platform, last_seen = now(), removed_at = NULL",
                        (installation_id, platform))
        return True

    @staticmethod
    def _token_hash(token):
        return hashlib.sha256(token.encode("utf-8")).hexdigest()  # lowercase hex; the token itself is never saved

    def revoke_token(self, token, expires_at):
        self.db.execute("INSERT INTO revoked_tokens (token_hash, expires_at) VALUES (%s,%s) ON CONFLICT DO NOTHING",
                        (self._token_hash(token), expires_at))

    def token_revoked(self, token):
        return self.db.execute("SELECT 1 FROM revoked_tokens WHERE token_hash=%s",
                               (self._token_hash(token),)).fetchone() is not None

    # ---- For the notification sender (task P6). It also connects as tradebot_server.

    @contextlib.contextmanager
    def claim_message(self, since, max_tries, skip=()):
        """The oldest unsent message as {id, kind, title, body, signal_id}, or None. A `report` holds amounts and is
        never given; nor is one created before `since`, one tried `max_tries` times, or an id in `skip`.

        The row stays locked while the block is open, and a second sender passes over it (SKIP LOCKED). What the block
        writes is saved when it ends; if it breaks off, nothing is saved and the message is free again. A sender that
        dies after sending but before this save sends it once more: better than losing an order notice."""
        with self.db.transaction():
            rows = self._rows("SELECT id, kind, title, body, signal_id FROM messages WHERE sent IS NULL "
                              "AND kind <> 'report' AND created >= %s AND tries < %s AND NOT (id = ANY(%s::bigint[])) "
                              "ORDER BY id LIMIT 1 FOR UPDATE SKIP LOCKED", (since, max_tries, list(skip)))
            yield rows[0] if rows else None

    def message_sent(self, message_id, sent_at):
        self.db.execute("UPDATE messages SET sent=%s WHERE id=%s", (sent_at, message_id))

    def message_tried(self, message_id):
        self.db.execute("UPDATE messages SET tries = tries + 1 WHERE id=%s", (message_id,))

    def phones(self):
        """The installation ids of the phones that are still registered."""
        return [r[0] for r in self.db.execute("SELECT installation_id FROM devices WHERE removed_at IS NULL "
                                              "ORDER BY installation_id").fetchall()]

    def remove_phone(self, installation_id):
        """The row stays; registering again brings the phone back."""
        self.db.execute("UPDATE devices SET removed_at = now() WHERE installation_id=%s", (installation_id,))
