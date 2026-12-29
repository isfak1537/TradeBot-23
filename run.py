import argparse
import contextlib
import importlib
import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import backtest, config, daily, gate, strategy as strat  # noqa: E402
from core.records import Records, migrate  # noqa: E402


def setup(market):
    cfg = config.market(market)
    try:
        plugin = importlib.import_module(f"plugins.{cfg['plugin']}").PLUGIN(cfg)
    except ModuleNotFoundError:
        raise SystemExit(f"Plug-in '{cfg['plugin']}' for {market} is not built yet")
    name = cfg.get("strategy", "sma_20_50")
    return cfg, plugin, strat.load(name), strat.code_hash(name)


def set_limit(records, market, text):
    """The lead's way to set the capital limit before the app exists."""
    cfg = config.market(market)
    try:
        amount = float(text)
    except (TypeError, ValueError):
        amount = math.nan
    if not 0 < amount <= 1e12:  # also false for nan
        raise SystemExit("The limit must be a number above 0 and at most 1e12, for example: python run.py limit dse 5000")
    records.set_capital_limit(market, amount)
    print(f"Capital limit of {market}: {cfg.get('currency', '')} {amount:,.2f}. The next run uses it.")


def main():
    ap = argparse.ArgumentParser(description="Multi-market trading bot")
    ap.add_argument("command", choices=["backtest", "daily", "checks", "status", "migrate", "limit"])
    ap.add_argument("market", nargs="?")
    ap.add_argument("amount", nargs="?", help="for limit only")
    a = ap.parse_args()
    if a.command == "migrate":
        done = migrate()
        print(f"Applied migrations: {', '.join(map(str, done))}" if done else "The database is already up to date")
        return
    with contextlib.closing(Records()) as rec:
        command(a, rec)


def command(a, rec):
    """Every command that reads or writes the database."""
    if a.command == "status":
        for m in config.markets():
            cfg = config.market(m)
            rep = rec.latest_report(m, cfg.get("strategy", "sma_20_50"))
            res = "no backtest" if rep is None else ("PASS" if rep["passed"] else "FAIL") + f" ({rep['created']})"
            print(f"{m:8} mode={cfg.get('mode', 'off'):6} plug-in={cfg['plugin']:14} backtest={res}")
        return
    if not a.market:
        raise SystemExit("Name a market, for example: python run.py backtest dse")
    if a.command == "limit":
        set_limit(rec, a.market, a.amount)
        return
    cfg, plugin, st, h = setup(a.market)
    if a.command == "backtest":
        backtest.print_report(backtest.run(cfg, plugin, st, h, rec))
    elif a.command == "daily":
        daily.run(cfg, config.approvals(a.market), plugin, st, h, rec)
    elif a.command == "checks":
        for name, ok, why in gate.live_checks(cfg, config.approvals(a.market), rec, st.name, h, plugin):
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {why}")
        mode, _ = gate.resolve_mode(cfg, config.approvals(a.market), rec, st.name, h, plugin)
        print(f"Requested mode: {cfg.get('mode', 'off')} -> running mode: {mode}")


if __name__ == "__main__":
    main()
