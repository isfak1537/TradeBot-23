"""A dump of the schema tradebot into backups/, restored into a separate check database and compared row by row.

No address and no password is ever printed, and what pg_dump and pg_restore say is not printed either."""
import contextlib
import os
import re
import subprocess
import tempfile
from datetime import datetime

import psycopg
from psycopg.conninfo import conninfo_to_dict, make_conninfo

from core import config, notify, records

CHECK_NAME = "tradebot_restore_check"
KEEP = 14
MADE_HERE = re.compile(r"tradebot-\d{8}-\d{6}-\d{6}\.dump")  # prune() deletes no other file
FAILED = "Backup হয়নি। দলনেতাকে জানান।"


def check_refusal(url, name):
    """Why this address may not be the check database, or None. The name must be written in the address itself, so no
    default and no service file can pick another database."""
    try:
        params = conninfo_to_dict(url)
    except psycopg.Error:
        params = {}
    if "service" in params or params.get("dbname") != name:
        return f"BACKUP_CHECK_DATABASE_URL must name the database {name}. Nothing was done."
    return None


def tool_address(url, env):
    """(address without the password, environment with it): a command line can be read by every user of the machine."""
    params = conninfo_to_dict(url)
    env = dict(env)
    password = params.pop("password", None)
    if password:
        env["PGPASSWORD"] = password
    return make_conninfo(**params), env


def tool(name, url, env, *args):
    address, env = tool_address(url, env)
    done = subprocess.run([name, "--no-password", f"--dbname={address}", *args], env=env, capture_output=True, timeout=3600)
    if done.returncode:
        raise SystemExit(f"{name} failed with exit code {done.returncode}.")


def prune(folder, new):
    """Keep `new` and the newest of the others that this command made, KEEP in all."""
    old = sorted(f.path for f in os.scandir(folder) if MADE_HERE.fullmatch(f.name) and f.is_file(follow_symlinks=False)
                 and f.name != os.path.basename(new))
    for file in old[:max(0, len(old) - (KEEP - 1))]:
        os.remove(file)


def make(env, folder, check_name):
    source, check = env.get("BACKUP_DATABASE_URL"), env.get("BACKUP_CHECK_DATABASE_URL")
    refused = check_refusal(check or "", check_name)
    if refused:
        raise SystemExit(refused)
    with contextlib.closing(records.connect(source, "BACKUP_DATABASE_URL")) as src:
        if src.info.dbname == check_name:
            raise SystemExit("BACKUP_DATABASE_URL names the check database. Nothing was done.")
        os.makedirs(folder, mode=0o700, exist_ok=True)
        handle, temporary = tempfile.mkstemp(dir=folder, prefix=".tradebot-", suffix=".tmp")  # mode 600
        os.close(handle)
        try:
            with records.snapshot(src) as (snapshot, counts):
                if not counts:
                    raise SystemExit("There is no table to back up.")
                tool("pg_dump", source, env, "--format=custom", f"--schema={records.SCHEMA}", f"--snapshot={snapshot}",
                     f"--file={temporary}")
            with contextlib.closing(records.connect(check, "BACKUP_CHECK_DATABASE_URL")) as target:
                records.empty_check_database(target, check_name)
                tool("pg_restore", check, env, "--exit-on-error", "--single-transaction", "--no-owner", "--no-privileges",
                     temporary)
                restored = records.table_counts(target)
            different = sorted(t for t in counts.keys() | restored.keys() if counts.get(t) != restored.get(t))
            if different:
                raise SystemExit(f"The restored copy has other row counts in: {', '.join(different)}.")
            path = os.path.join(folder, f"tradebot-{datetime.now():%Y%m%d-%H%M%S-%f}.dump")
            os.replace(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.remove(temporary)
    return path


def report(url):
    """One message to the client. It belongs to the first market, because every message has one."""
    try:
        with contextlib.closing(records.Records(url)) as rec:
            rec.add_message(config.markets()[0], "run_failed", "Backup হয়নি", FAILED)
    except (Exception, SystemExit) as e:
        print(f"(The failure could not be recorded: {type(e).__name__})")


def run(env, folder, check_name=CHECK_NAME):
    """Returns the path of the new backup. On a failure no earlier backup is deleted."""
    try:
        path = make(env, folder, check_name)
    except (Exception, SystemExit) as e:
        report(env.get("DATABASE_URL"))
        why = str(e) if isinstance(e, SystemExit) else f"({type(e).__name__})"
        raise SystemExit(f"Backup failed: {why}") from None
    notify.show(f"Backup made and checked: {path}")
    try:
        prune(folder, path)
    except OSError as e:  # the backup is good; only the tidying failed
        raise SystemExit(f"The backup is good, but old ones could not be deleted ({type(e).__name__}).") from None
    return path
