"""The only place where tests clear a database. It refuses every name that is not clearly a tradebot test database."""
import os
import sys
import unittest

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from core import records  # noqa: E402

URL = os.environ.get("TEST_DATABASE_URL", "")
WINDOWS = os.name == "nt"
SKIPPED = "TEST_DATABASE_URL is not set: tests that need PostgreSQL are skipped on Windows"


def allowed(name):
    return name.startswith("tradebot") and name.endswith("_test")


def check_name(url):
    """The name must be written in the URL itself, so no default or service file can pick another database."""
    params = conninfo_to_dict(url)
    if "service" in params or not allowed(params.get("dbname", "")):
        raise RuntimeError(f"Tests refuse the database '{params.get('dbname', '(not named)')}': "
                           "the name must start with 'tradebot' and end with '_test'")


def need():
    """Call before a test that needs the database."""
    if URL:
        return
    if WINDOWS:
        raise unittest.SkipTest(SKIPPED)
    raise RuntimeError("TEST_DATABASE_URL is not set. See docs/DATABASE_SETUP.md")


def connect(url):
    """A connection that has been checked before and after connecting."""
    check_name(url)
    conn = psycopg.connect(url, autocommit=True)
    name = conn.execute("SELECT current_database()").fetchone()[0]
    if not allowed(name):
        conn.close()
        raise RuntimeError(f"Tests refuse the database '{name}'")
    return conn


def as_user(user, url=None):
    return make_conninfo(url or URL, user=user)


def reset(schema=records.SCHEMA, url=None):
    """Drop the schema, so the database is empty for this schema."""
    with connect(url or URL) as conn:
        conn.execute(sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
        # Migrations run as the owner user, as they do on a real database.
        conn.execute(sql.SQL("GRANT CREATE ON DATABASE {} TO tradebot_owner").format(sql.Identifier(conn.info.dbname)))


def fresh(schema=records.SCHEMA):
    """An empty, migrated store, used as the bot user."""
    need()
    reset(schema)
    records.migrate(as_user("tradebot_owner"), schema=schema)
    return records.Records(as_user("tradebot_bot"), schema=schema)


def other_database(name):
    """The URL of a second test database on the same server, made when it is missing. Its name obeys the same rule."""
    if not allowed(name):
        raise RuntimeError(f"Tests refuse the database '{name}'")
    with connect(URL) as conn:
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (name,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return make_conninfo(URL, dbname=name)
