import json
import math
import os
from datetime import date, datetime, timedelta, timezone

from core import alerts, gate, signals
from core.book import Book
from core.config import path

HISTORY_DAYS = 200
MIN_PAST_DATES = 60  # loaded price dates up to the last processed one, so the 50-day average is there when catching up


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


def catch_up(book, todo, frames, universe, strategy, real, missed, valued):
    """Run the book over each date in order. In the real book an order the client never received does not fill:
    signals from missed days are only listed, and kill switch sells wait until this report has shown them.
    missed(date, orders, low_balance) gets those signals, and valued(date) is called after every date."""
    received = list(book.pending)
    fills, events, unsent, held_back = [], [], [], []
    for d in todo:
        bars = {s: frames[s].loc[d] for s in universe if s in frames and d in frames[s].index}
        day_fills, _, day_events = book.step(d, bars, frames, universe, strategy)
        fills += day_fills
        events += [(d, e) for e in day_events]
        valued(d)
        if not real or d == todo[-1]:
            continue
        new = [o for o in book.pending if all(o is not r for r in received)]
        # A received sell stays until it fills, also when the kill switch has just replaced the waiting orders.
        received = [o for o in received if o["side"] == "SELL" and o["sym"] in book.positions]
        for o in new:
            if o["why"] != "kill switch":
                unsent.append((d, o["side"], o["sym"], o["why"]))
            elif o["sym"] not in {r["sym"] for r in received}:
                held_back.append(o)
        unsent += [(d, "BUY", x["sym"], x["why"]) for x in book.low_balance]
        missed(d, [o for o in new if o["why"] != "kill switch"], book.low_balance)
        book.pending = list(received)
    book.pending += [o for o in held_back if o["sym"] in book.positions]
    return fills, events, unsent


def unsent_lines(unsent, book, frames, last):
    again = {o["sym"] for o in book.pending if o["side"] == "SELL"}
    lines = []
    for d, side, sym, why in unsent:
        note = ""
        if side == "SELL":
            if sym in again:
                note = " · signalled again below"
            elif sym in frames and last in frames[sym].index:
                note = " · its rule no longer holds"
            else:
                note = f" · not checked again, no price on {last}"
        lines.append(f"  {d} {side} {sym}: {why}{note}")
    return lines


def run(cfg, appr, plugin, strategy, h, records, today=None, now=None):
    """now is when the run started; it decides the trade date shown for each order."""
    now = now or datetime.now(timezone.utc)
    name = cfg["name"].upper()
    mode, fails = gate.resolve_mode(cfg, appr, records, strategy.name, h, plugin)
    real = mode in ("alert", "live")
    # Sent before anything that can stop the run, so the warning is never lost.
    warning = None if real else unwatched(records, cfg["name"])
    if warning:
        (print if mode == "off" else alerts.send)(warning)
    if mode == "off":
        with records.transaction():
            for book_name in ("paper", "real"):
                records.expire_signals(cfg["name"], book_name)
        print(f"[{name}] mode is off; nothing to do")
        return None
    uf = path("records", cfg["name"], "universe.json")
    if not os.path.exists(uf):
        raise SystemExit(f"[{name}] no universe yet: run the backtest first")
    with open(uf) as f:
        universe = json.load(f)
    today = today or date.today().isoformat()
    start = (date.fromisoformat(today) - timedelta(days=HISTORY_DAYS)).isoformat()
    data = plugin.load_history(start, today, symbols=universe, use_cache=False)
    lines = [f"[{name}] Daily report · mode {mode.upper()}"]
    if fails:
        lines.append(f"{cfg['mode'].capitalize()} mode refused; running in {mode} mode because:")
        lines += [f"  - {c}: {why}" for c, _, why in fails]
    if not data:
        alerts.send("\n".join(lines + ["Data check FAILED: no data received. Bot did nothing today."]))
        return None
    with records.transaction():
        records.expire_signals(cfg["name"], "paper" if real else "real")  # the book this run does not use
        text, message = process(cfg, appr, plugin, strategy, h, records, universe, data, today, mode, lines, now)
    if message:  # only now is everything saved
        alerts.send(message)
    return text


def process(cfg, appr, plugin, strategy, h, records, universe, data, today, mode, lines, now):
    """Run the book over the loaded data and save it. Returns (report, message to send once saved)."""
    name = cfg["name"].upper()
    real = mode in ("alert", "live")
    dates = sorted({d for df in data.values() for d in df["date"]})
    latest = dates[-1]
    book_name = "real" if real else "paper"
    state = records.get_state(cfg["name"], book_name)
    # The client's limit applies to real money only. Paper and backtest run without it.
    limit = records.capital_limit(cfg["name"]) if real else None
    if real and limit is None:  # the gate refuses real modes without one
        raise SystemExit(f"[{name}] no capital limit. Nothing was done.")
    if real:
        state = fund(state, limit)
    book = Book(cfg, plugin, state, limit=limit)
    if latest <= book.last_date:
        print(f"[{name}] already processed {book.last_date}; run again after the next close")
        return None, None
    # A new book starts at the newest date. Otherwise every date since the last one is processed, oldest first.
    todo = [d for d in dates if d > book.last_date] if book.last_date else [latest]
    notes = []
    if book.last_date and sum(d <= book.last_date for d in dates) < MIN_PAST_DATES:
        gap = f"The gap is too long: the last processed date is {book.last_date} and the loaded history cannot cover it."
        if real and book.positions:
            held = [f"  {s}: {p['qty']}" for s, p in book.positions.items()]
            return None, "\n".join(lines + [gap, "Bot changed nothing.", "The bot gives NO sell signal for these shares:"] + held)
        dropped = [o["sym"] for o in book.pending if o["side"] == "BUY"]
        book.pending = [o for o in book.pending if o["side"] == "SELL"]
        book.k += len(todo) - 1  # those trading days have passed, so held shares are settled
        todo = [latest]
        notes.append(f"{gap} Waiting buys were dropped. Cash, shares and waiting sells are kept, and the bot continues from {latest}.")
        if real:  # the client has seen these orders and may have placed them
            notes += [f"  BUY {s}: sent before the pause. The bot does not count it as bought. If you did buy it, tell the lead."
                      for s in dropped]
    have = {d: sum(1 for df in data.values() if d in set(df["date"])) for d in todo}
    good = [d for d in todo if have[d] >= cfg["min_data_ratio"] * len(universe)]
    bad = [d for d in todo if d not in good]
    if not good:
        return None, "\n".join(lines + [f"Data check FAILED: only {have[d]}/{len(universe)} shares have data for {d}. Bot did nothing today." for d in bad])
    last = good[-1]
    frames = {s: strategy.prepare(df).set_index("date") for s, df in data.items()}
    missed_rows = []

    def missed(d, orders, low_balance):
        # Never shown as an order, so it must never look like a new one.
        missed_rows.extend(signals.rows(cfg, book, mode, d, orders, low_balance, state="expired"))

    def valued(d):
        start = state["funded"] if real else cfg["start_cash"]
        records.put_equity(cfg["name"], book_name, mode, d, book.equity_prev, book.cash, start)

    fills, events, unsent = catch_up(book, good, frames, universe, strategy, real, missed, valued)
    many = len(good) > 1
    events = [f"{d}: {e}" if many else e for d, e in events]
    for fl in fills:
        if not records.add_order(cfg["name"], mode, fl):
            events.append(f"Duplicate order blocked: {fl['symbol']} {fl['side']} {fl['date']}")
    current = signals.rows(cfg, book, mode, last, book.pending, book.low_balance, now)
    if not real:  # in the real book only the client's answer makes a row "filled"
        for fl in fills:
            # A buy is tried only at the first open after its signal; a sell waits until it can be done.
            if fl["side"] == "SELL" or fl["date"] == good[0]:
                records.fill_signal(cfg["name"], fl)
    # A row that is issued again with the same id stays open: closing it would hide an order that is still waiting.
    records.close_signals(cfg["name"], book_name, last, keep=[r["id"] for r in current])
    for row in current + missed_rows:
        records.add_signal(row)
    saved = book.state()
    if real:
        saved["funded"] = state["funded"]
    records.put_state(cfg["name"], saved, book_name)
    lines.insert(1, f"Prices of {last} · data check {have[last]}/{len(universe)}")
    lines += notes
    if many:
        lines.append(f"Caught up {len(good)} dates: {', '.join(good)}")
    lines += [f"Data check FAILED for {d}: only {have[d]}/{len(universe)} shares have data. Date skipped." for d in bad]
    if mode == "paper":
        # Only a run on the price date itself counts. A caught-up date never does.
        if last == today:
            records.add_paper_day(cfg["name"], h, last, book.equity_prev)
            lines.append(f"Paper day {records.paper_day_count(cfg['name'], h)} of {int(appr.get('paper_days_required', 20))}")
        else:
            lines.append(f"Not counted as a paper day: prices are of {last}")
    if events:
        lines += ["", "Since the last run:" if many else "Today:"] + [f"  {e}" for e in events]
    if unsent:
        lines += ["", "Not sent to you (signals from missed days):"] + unsent_lines(unsent, book, frames, last)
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
    return text, text
