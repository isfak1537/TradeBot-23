import json
import os
import sqlite3
from datetime import datetime

from core.config import path

SCHEMA = """
CREATE TABLE IF NOT EXISTS reports (id INTEGER PRIMARY KEY, market TEXT, strategy TEXT, strategy_hash TEXT,
  created TEXT, passed INTEGER, summary TEXT);
CREATE TABLE IF NOT EXISTS state (market TEXT PRIMARY KEY, json TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS paper_days (market TEXT, strategy_hash TEXT, date TEXT, equity REAL,
  PRIMARY KEY (market, strategy_hash, date));
CREATE TABLE IF NOT EXISTS orders (key TEXT PRIMARY KEY, market TEXT, date TEXT, symbol TEXT, side TEXT,
  qty INTEGER, price REAL, mode TEXT, reason TEXT, created TEXT);
"""


class Records:
    def __init__(self, db=None):
        db = db or os.environ.get("TRADEBOT_DB") or path("records", "tradebot.db")
        os.makedirs(os.path.dirname(db), exist_ok=True)
        self.db = sqlite3.connect(db)
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def now(self):
        return datetime.now().isoformat(timespec="seconds")

    def save_report(self, market, strategy, h, passed, summary):
        self.db.execute("INSERT INTO reports (market, strategy, strategy_hash, created, passed, summary) VALUES (?,?,?,?,?,?)",
                        (market, strategy, h, self.now(), int(passed), json.dumps(summary)))
        self.db.commit()

    def latest_report(self, market, strategy):
        row = self.db.execute("SELECT strategy_hash, passed, summary, created FROM reports WHERE market=? AND strategy=? ORDER BY id DESC LIMIT 1",
                              (market, strategy)).fetchone()
        if not row:
            return None
        return {"strategy_hash": row[0], "passed": bool(row[1]), "summary": json.loads(row[2]), "created": row[3]}

    def state_row(self, market, book):
        """Each market has a paper book and a real book. Rows saved before the split are paper rows."""
        return market if book == "paper" else f"{market}:{book}"

    def get_state(self, market, book="paper"):
        row = self.db.execute("SELECT json FROM state WHERE market=?", (self.state_row(market, book),)).fetchone()
        return json.loads(row[0]) if row else None

    def put_state(self, market, state, book="paper"):
        self.db.execute("INSERT OR REPLACE INTO state (market, json, updated) VALUES (?,?,?)",
                        (self.state_row(market, book), json.dumps(state), self.now()))
        self.db.commit()

    def add_paper_day(self, market, h, date, equity):
        self.db.execute("INSERT OR REPLACE INTO paper_days VALUES (?,?,?,?)", (market, h, date, equity))
        self.db.commit()

    def paper_day_count(self, market, h):
        return self.db.execute("SELECT COUNT(*) FROM paper_days WHERE market=? AND strategy_hash=?", (market, h)).fetchone()[0]

    def add_order(self, market, mode, fill):
        # alert and live share the real book, so they share one key: an order is recorded once across both.
        mark = "" if mode == "paper" else "real:"
        key = f"{market}:{mark}{fill['date']}:{fill['symbol']}:{fill['side']}"
        try:
            self.db.execute("INSERT INTO orders VALUES (?,?,?,?,?,?,?,?,?,?)",
                            (key, market, fill["date"], fill["symbol"], fill["side"], fill["qty"], fill["price"], mode, fill["reason"], self.now()))
            self.db.commit()
            return True
        except sqlite3.IntegrityError:
            return False
