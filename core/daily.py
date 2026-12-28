import json
import math
import os
from datetime import date, timedelta

from core import alerts, gate
from core.book import Book
from core.config import path


def money_down(x):
    """Two decimals, rounded down, so a shown amount is never more than the bot allows."""
    return f"{math.floor(x * 100 + 1e-6) / 100:,.2f}"


def order_line(o, currency):
    amount = f" (up to {currency} {money_down(o['amount'])})" if "amount" in o else ""
    return f"  {o['side']} {o['sym']}{amount}: {o['why']}"


def fund(state, limit):
    """The real book's money follows the client's limit upwards only. Added money is neither profit nor loss."""
    if state is None:
        return {"cash": limit, "peak": limit, "equity": limit, "funded": limit}
    extra = limit - state["funded"]
    if extra <= 0:
        return state
    return dict(state, **{k: state[k] + extra for k in ("cash", "peak", "equity", "funded")})


def unwatched(records, market):
    """Warning text when the real book holds shares, for a run that does not use that book."""
    held = (records.get_state(market, "real") or {}).get("positions")
    if not held:
        return None
    return "\n".join([f"[{market.upper()}] WARNING: the real book holds shares that this run does not watch.",
                      "The bot gives NO sell signal for them:"] + [f"  {s}: {p['qty']}" for s, p in held.items()])


def run(cfg, appr, plugin, strategy, h, records, today=None):
    name = cfg["name"].upper()
    mode, fails = gate.resolve_mode(cfg, appr, records, strategy.name, h, plugin)
    real = mode in ("alert", "live")
    # Sent before anything that can stop the run, so the warning is never lost.
    warning = None if real else unwatched(records, cfg["name"])
    if warning:
        (print if mode == "off" else alerts.send)(warning)
    if mode == "off":
        print(f"[{name}] mode is off; nothing to do")
        return None
    uf = path("records", cfg["name"], "universe.json")
    if not os.path.exists(uf):
        raise SystemExit(f"[{name}] no universe yet: run the backtest first")
    with open(uf) as f:
        universe = json.load(f)
    today = today or date.today().isoformat()
    start = (date.fromisoformat(today) - timedelta(days=200)).isoformat()
    data = plugin.load_history(start, today, symbols=universe, use_cache=False)
    lines = [f"[{name}] Daily report · mode {mode.upper()}"]
    if fails:
        lines.append(f"{cfg['mode'].capitalize()} mode refused; running in {mode} mode because:")
        lines += [f"  - {c}: {why}" for c, _, why in fails]
    if not data:
        alerts.send("\n".join(lines + ["Data check FAILED: no data received. Bot did nothing today."]))
        return None
    latest = max(df["date"].iloc[-1] for df in data.values())
    have = sum(1 for df in data.values() if df["date"].iloc[-1] == latest)
    if have < cfg["min_data_ratio"] * len(universe):
        alerts.send("\n".join(lines + [f"Data check FAILED: only {have}/{len(universe)} shares have data for {latest}. Bot did nothing today."]))
        return None
    book_name = "real" if real else "paper"
    state = records.get_state(cfg["name"], book_name)
    # The client's limit applies to real money only. Paper and backtest run without it.
    limit = float(appr["max_capital"]) if real else None
    if real:
        state = fund(state, limit)
    book = Book(cfg, plugin, state, limit=limit)
    if latest <= book.last_date:
        print(f"[{name}] already processed {book.last_date}; run again after the next close")
        return None
    frames = {s: strategy.prepare(df).set_index("date") for s, df in data.items()}
    bars = {s: frames[s].loc[latest] for s in universe if s in frames and latest in frames[s].index}
    fills, trades, events = book.step(latest, bars, frames, universe, strategy)
    for fl in fills:
        if not records.add_order(cfg["name"], mode, fl):
            events.append(f"Duplicate order blocked: {fl['symbol']} {fl['side']} {fl['date']}")
    saved = book.state()
    if real:
        saved["funded"] = state["funded"]
    records.put_state(cfg["name"], saved, book_name)
    if mode == "paper":
        records.add_paper_day(cfg["name"], h, latest, book.equity_prev)
    lines.insert(1, f"Prices of {latest} · data check {have}/{len(universe)}")
    if events:
        lines += ["", "Today:"] + [f"  {e}" for e in events]
    action = "Place at the next open" if mode == "alert" else "Simulated at the next open"
    lines += ["", f"Orders for the next trading day ({action}):"]
    lines += [order_line(o, cfg["currency"]) for o in book.pending] or ["  none"]
    if book.low_balance:
        lines += ["", "Suggested, low balance:"]
        lines += [f"  {x['sym']}: {x['why']} · one share {cfg['currency']} {x['cost']:,.2f}, "
                  f"available {cfg['currency']} {money_down(x['available'])}" for x in book.low_balance]
    lines += ["", "Open positions:"]
    lines += [f"  {k}: {p['qty']} @ {p['px']:.2f} (now {book.last_close.get(k, p['px']):.2f})" for k, p in book.positions.items()] or ["  none"]
    eq = book.equity_prev
    start_value = state["funded"] if real else cfg["start_cash"]
    lines += ["", f"Value {cfg['currency']} {eq:,.0f} · cash {book.cash:,.0f} · change {(eq / start_value - 1) * 100:+.2f}%"]
    lines.append("Kill switch: STOPPED" if book.halted else f"Kill switch at {book.peak * (1 - cfg['kill_drawdown']):,.0f}")
    text = "\n".join(lines)
    alerts.send(text)
    return text
