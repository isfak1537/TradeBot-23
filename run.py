import argparse
import contextlib
import importlib
import math
import os
import sys
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from core import backtest, backup, config, daily, executor, gate, news, notify, repair, restart, watchdog  # noqa: E402
from core import strategy as strat  # noqa: E402
from core.records import Records, migrate  # noqa: E402
from plugins import alpaca_check, global_stocks  # noqa: E402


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


def stop(records, market):
    """market is one market or "all". Every market is stopped first; then open broker orders are cancelled."""
    names = config.markets() if market == "all" else [config.market(market)["name"]]
    for name in names:
        now = datetime.now(timezone.utc)
        undo = records.stop(name, "lead", now) > now  # not so when it was stopped long ago
        print(f"{name}: {'stopped' if undo else 'already stopped'}. No buy and no sell signal. "
              "Nothing is sold: look after the shares held.")
        if undo:
            print(f"  Undo within 30 seconds: python run.py resume {name}")
    for name in names:
        if records.unfinished_orders(name):
            cancel_open(records, name)


def cancel_open(records, market):
    """After the 30 seconds in which a stop can be undone, the executor cancels what is open at the broker."""
    print(f"{market}: orders are open at the broker; they are cancelled after the 30 seconds. Do not close this.")
    try:
        cfg, plugin, st, h = setup(market)
        executor.run(cfg, config.approvals(market), plugin, st, h, records, plugin.broker(), wait=True)
    except (Exception, SystemExit) as e:  # the other markets still get their turn
        print(f"{market}: the open orders could not be cancelled now ({type(e).__name__}). "
              "The next `run.py execute` tries again; look at the broker.")


def resume(records, market):
    name = config.market(market)["name"]
    result = records.resume(name, "lead", datetime.now(timezone.utc), password_ok=True)
    print(f"{name}: " + {"undone": "the stop is undone; its expired orders are waiting again.",
                         "resumed": "resumed. Orders that expired stay expired; the next run with new prices gives new ones.",
                         "not_stopped": "not stopped and not halted; nothing changed."}[result])


def parse_holdings(lines):
    """[(symbol, shares, average price)] from lines like "GP 10 250.5", up to the first empty line."""
    out = []
    for line in lines:
        if not line.strip():
            break
        try:
            symbol, shares, price = line.split()
            shares, price = int(shares), float(price)
        except ValueError:
            raise SystemExit(f"Not understood: '{line}'. Write: SYMBOL SHARES PRICE. Nothing was done.") from None
        symbol = symbol.upper()
        if shares <= 0 or not 0 < price < math.inf or any(symbol == s for s, _, _ in out):
            raise SystemExit(f"Refused: '{line}'. Shares and price must be above 0, each share once. Nothing was done.")
        out.append((symbol, shares, price))
    return out


def restart_market(records, market):
    cfg, plugin, _, _ = setup(market)
    if plugin.has_broker:
        raise SystemExit(f"[{market.upper()}] the broker's fills feed this book. Use: python run.py repair {market}")
    print("Enter the shares the client really holds, one per line: SYMBOL SHARES AVERAGE_PRICE. An empty line ends.")
    entries = parse_holdings(iter(input, ""))

    def agree(text):
        print(text)
        return input("Type yes to save this: ").strip() == "yes"

    data = restart.load(cfg, plugin, records, entries)
    print("Saved." if restart.restart(cfg, plugin, records, data, entries, agree) else "Nothing was changed.")


def broker_check(market):
    """The human tries the broker's paper account. It touches no book and no database."""
    cfg = config.market(market)
    if cfg["plugin"] != "global_stocks":
        raise SystemExit(f"[{market.upper()}] broker-check is for the Alpaca paper account: run.py broker-check us")
    alpaca_check.run(global_stocks.PLUGIN(cfg), input)


def main():
    ap = argparse.ArgumentParser(description="Multi-market trading bot")
    ap.add_argument("command", choices=["backtest", "daily", "checks", "status", "migrate", "limit",
                                        "stop", "resume", "remind", "news", "restart",
                                        "watchdog", "backup", "execute", "repair", "broker-check"])
    ap.add_argument("market", nargs="?")
    ap.add_argument("amount", nargs="?", help="for limit only")
    a = ap.parse_args()
    if a.command == "migrate":
        done = migrate()
        print(f"Applied migrations: {', '.join(map(str, done))}" if done else "The database is already up to date")
        return
    if a.command == "backup":  # it connects by itself, so that a database that is gone is still reported
        backup.run(os.environ, config.path("backups"))
        return
    if a.command == "broker-check":
        if not a.market:
            raise SystemExit("Name a market: python run.py broker-check us")
        broker_check(a.market)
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
    if a.command == "stop":
        stop(rec, a.market)
        return
    if a.command == "resume":
        resume(rec, a.market)
        return
    if a.command == "remind":
        if not notify.remind(rec, config.market(a.market), datetime.now(timezone.utc)):
            print(f"{a.market}: No reminder is due.")
        return
    if a.command == "watchdog":
        if not watchdog.check(config.market(a.market), rec, datetime.now(timezone.utc)):
            print(f"{a.market}: The watchdog has nothing to report.")
        return
    if a.command == "restart":
        restart_market(rec, a.market)
        return
    if a.command == "daily":
        def load():
            _, plugin, st, h = setup(a.market)
            return config.approvals(a.market), plugin, st, h

        cfg = config.market(a.market)
        daily.start(cfg, rec, load, news=news.connect(cfg["name"]))
        return
    if a.command == "execute":
        cfg = config.market(a.market)
        if cfg.get("mode", "off") == "off" and not rec.unfinished_orders(cfg["name"]):
            return  # cron calls this every few minutes
    cfg, plugin, st, h = setup(a.market)
    if a.command == "execute":
        executor.run(cfg, config.approvals(a.market), plugin, st, h, rec, plugin.broker())
    elif a.command == "repair":
        repair.run(cfg, plugin, rec, input)
    elif a.command == "backtest":
        backtest.print_report(backtest.run(cfg, plugin, st, h, rec))
    elif a.command == "news":
        news.recheck(cfg, config.approvals(a.market), plugin, st, h, rec, news.connect(cfg["name"]))
    elif a.command == "checks":
        for name, ok, why in gate.live_checks(cfg, config.approvals(a.market), rec, st.name, h, plugin):
            print(f"[{'PASS' if ok else 'FAIL'}] {name}: {why}")
        mode, _ = gate.resolve_mode(cfg, config.approvals(a.market), rec, st.name, h, plugin)
        print(f"Requested mode: {cfg.get('mode', 'off')} -> running mode: {mode}")


if __name__ == "__main__":
    main()
