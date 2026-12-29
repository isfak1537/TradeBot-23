import copy
import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from core import gate, news as newsdesk, notify, signals
from core.book import Book
from core.config import path

HISTORY_DAYS = 200
MIN_PAST_DATES = 60  # loaded price dates up to the last processed one, so the 50-day average is there when catching up
CHECK_IDS = {"backtest passed": "backtest", "paper run": "paper_run", "client approval": "client_approval",
             "legal opinion": "legal_opinion", "order route and keys": "order_route", "limits armed": "limits_armed"}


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
    """(symbols, warning text) when the real book holds shares, for a run that does not use that book."""
    held = (records.get_state(market, "real") or {}).get("positions")
    if not held:
        return None
    return list(held), "\n".join([f"[{market.upper()}] WARNING: the real book holds shares that this run does not watch.",
                      "The bot gives NO sell signal for them:"] + [f"  {s}: {p['qty']}" for s, p in held.items()])


def catch_up(book, todo, frames, universe, strategy, real, missed, valued, quiet=(), restart=False):
    """Run the book over each date in order. In the real book an order the client never received does not fill:
    signals from missed days are only listed, and kill switch sells wait until this report has shown them.
    missed(date, orders, low_balance) gets those signals, and valued(date) is called after every date.
    Dates in `quiet` give no signal (Stop). restart: the client resumed a halted book, so the loss limit is measured from
    the value before the newest date. Returns whether the loss limit was hit in these dates, too."""
    received = list(book.pending)
    fills, events, unsent, held_back = [], [], [], []
    hit = False
    for d in todo:
        if restart and d == todo[-1]:
            book.halted, book.peak = False, book.equity_prev
        was_halted = book.halted
        bars = {s: frames[s].loc[d] for s in universe if s in frames and d in frames[s].index}
        day_fills, _, day_events = book.step(d, bars, frames, universe, strategy, quiet=d in quiet)
        hit = hit or (book.halted and not was_halted)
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
    # Hit on a date without signals, and Stop is off now: the sell list is still due.
    if hit and todo[-1] not in quiet and not any(o["why"] == "kill switch" for o in book.pending):
        selling = {o["sym"] for o in book.pending if o["side"] == "SELL"}
        book.pending += [o for o in book.kill_orders() if o["sym"] not in selling]
    return fills, events, unsent, hit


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


def run(cfg, appr, plugin, strategy, h, records, today=None, now=None, sleep=time.sleep, news=None):
    """One daily run with everything already loaded."""
    return start(cfg, records, lambda: (appr, plugin, strategy, h), today, now, sleep, news)


def start(cfg, records, load, today=None, now=None, sleep=time.sleep, news=None):
    """One daily run with its row in `runs`. The row is saved first, so that also a failure while loading is recorded.
    load() returns (approvals, plug-in, strategy, strategy hash). now stands in for the clock in tests; the trade date
    is worked out when the run is saved, after the news step. news is a core.news_client.Claude, or None without a key."""
    run_id = records.start_run("daily", cfg["name"])
    try:
        appr, plugin, strategy, h = load()
        text, problem = _run(cfg, appr, plugin, strategy, h, records, today, now, sleep, news)
    except BaseException as e:
        _failed(cfg, records, run_id, e)
        raise
    records.finish_run(run_id, problem is None, problem or "")
    return text


def _failed(cfg, records, run_id, error):
    """The run was rolled back. Record that in a transaction of its own. Only the kind of error is stored: its text
    could hold a password."""
    try:
        box = notify.Outbox(records, cfg, paper=cfg.get("mode") == "paper")
        with records.transaction():
            records.finish_run(run_id, False, f"হিসাব হয়নি ({type(error).__name__})")
            box.run_failed()
        box.flush()
    except Exception as e:  # for example the database is gone; the row then stays without a finish time
        print(f"(The failure could not be recorded: {type(e).__name__})")


def safety_row(cfg, appr, records, checks, mode, h):
    book = records.get_state(cfg["name"], "real" if mode in ("alert", "live") else "paper")
    positions = (book or {}).get("positions", {})
    return {"market": cfg["name"], "currency": cfg["currency"], "mode": mode, "requested_mode": cfg.get("mode", "off"),
            "checks": [{"id": CHECK_IDS[name], "ok": bool(ok)} for name, ok, _ in checks],
            "daily_loss_limit_pct": round(cfg["daily_loss_limit"] * 100, 4),
            "total_loss_limit_pct": round(cfg["kill_drawdown"] * 100, 4),
            "stop_value": book["peak"] * (1 - cfg["kill_drawdown"]) if book else None,
            "capital_used": sum(p["qty"] * p["px"] for p in positions.values()) * (1 + cfg["fee"]),
            "paper_days": records.paper_day_count(cfg["name"], h),
            "paper_days_required": int(appr.get("paper_days_required", 20))}


def _undo_wait(records, market):
    """Seconds until a stop can no longer be undone, or 0."""
    flag = records.flags(market)
    if not flag or not flag["stopped"]:
        return 0
    return max(0.0, (flag["undo_until"] - datetime.now(timezone.utc)).total_seconds())


def _run(cfg, appr, plugin, strategy, h, records, today, now, sleep, news):
    """Returns (report or None, why the run failed or None)."""
    name = cfg["name"].upper()
    mode, fails = gate.resolve_mode(cfg, appr, records, strategy.name, h, plugin)
    real = mode in ("alert", "live")
    checks = gate.live_checks(cfg, appr, records, strategy.name, h, plugin)  # for the safety row only

    def safety():
        records.put_safety(safety_row(cfg, appr, records, checks, mode, h))

    box = notify.Outbox(records, cfg, paper=mode == "paper")
    # Saved and printed before anything that can stop the run, so the warning is never lost.
    warning = None if real else unwatched(records, cfg["name"])
    if warning:
        box.warning(*warning)
        box.flush()
    if mode == "off":
        with records.transaction():
            for book_name in ("paper", "real"):
                records.expire_signals(cfg["name"], book_name)
            safety()
        print(f"[{name}] mode is off; nothing to do")
        return None, None
    uf = path("records", cfg["name"], "universe.json")
    if not os.path.exists(uf):
        raise SystemExit(f"[{name}] no universe yet: run the backtest first")
    with open(uf, encoding="utf-8") as f:
        universe = json.load(f)
    today = today or date.today().isoformat()
    first = (date.fromisoformat(today) - timedelta(days=HISTORY_DAYS)).isoformat()
    data = plugin.load_history(first, today, symbols=universe, use_cache=False)
    lines = [f"[{name}] Daily report · mode {mode.upper()}"]
    if fails:
        lines.append(f"{cfg['mode'].capitalize()} mode refused; running in {mode} mode because:")
        lines += [f"  - {c}: {why}" for c, _, why in fails]
    if not data:
        with records.transaction():
            box.report("\n".join(lines + ["Data check FAILED: no data received. Bot did nothing today."]))
            box.run_failed()
            safety()
        box.flush()
        return None, "আজকের দাম পাওয়া যায়নি, তাই কিছু করা হয়নি"
    findings = None
    while True:
        wait = _undo_wait(records, cfg["name"])
        if not wait:
            if findings is None:  # no transaction is open while Claude is asked
                findings = look(cfg, plugin, strategy, records, universe, data, today, mode, news)
            with records.transaction():
                records.lock_book(cfg["name"])
                records.lock_flags()  # a stop pressed from here on is applied after this run is saved
                if not _undo_wait(records, cfg["name"]):
                    records.expire_signals(cfg["name"], "paper" if real else "real")  # the book this run does not use
                    text, problem = process(cfg, appr, plugin, strategy, h, records, universe, data, today, mode,
                                            lines, now or datetime.now(timezone.utc), box, findings)
                    safety()
                    break
            continue
        print(f"[{name}] Stop was just pressed; waiting until it can no longer be undone")
        sleep(wait + 0.1)
    box.flush()  # only now is everything saved
    return text, problem


def step_book(cfg, plugin, strategy, records, universe, data, mode, book_name):
    """One book over the dates it has not processed. It reads and computes, and writes nothing, so it can also tell
    before the news step which shares will need news. Returns None when the newest date is already processed."""
    name = cfg["name"].upper()
    real = mode in ("alert", "live")
    dates = sorted({d for df in data.values() for d in df["date"]})
    latest = dates[-1]
    state = records.get_state(cfg["name"], book_name)
    if book_name == "nonews":  # the paper book without news: a fresh copy whenever the two are not at the same date
        paper = records.get_state(cfg["name"])
        if state is None or state.get("last_date") != (paper or {}).get("last_date"):
            state = copy.deepcopy(paper)
    # The client's limit applies to real money only. Paper and backtest run without it.
    limit = records.capital_limit(cfg["name"]) if real else None
    if real and limit is None:  # the gate refuses real modes without one
        raise SystemExit(f"[{name}] no capital limit. Nothing was done.")
    if real:
        state = fund(state, limit)
    book = Book(cfg, plugin, state, limit=limit)
    if latest <= book.last_date:
        return None
    s = SimpleNamespace(book=book, state=state, last_date=book.last_date, stuck=None)
    flag = records.flags(cfg["name"])
    stopped = bool(flag and flag["stopped"])
    marker = flag["resumed_at"] if flag else None
    resumed = state is not None and state.get("seen_resume") != marker  # a resume this book has not acted on yet
    dropped_by_stop = []
    if stopped or resumed:  # orders that a stop expired never fill; what the client placed stays
        kept = [o for o in book.pending if real and records.answered(cfg["name"], book_name, o["sym"], o["side"])]
        dropped_by_stop = [o for o in book.pending if o not in kept]
        book.pending = kept
    # A new book starts at the newest date. Otherwise every date since the last one is processed, oldest first.
    todo = [d for d in dates if d > book.last_date] if book.last_date else [latest]
    notes = []
    if book.last_date and sum(d <= book.last_date for d in dates) < MIN_PAST_DATES:
        gap = f"The gap is too long: the last processed date is {book.last_date} and the loaded history cannot cover it."
        if real and book.positions:
            held = [f"  {sym}: {p['qty']}" for sym, p in book.positions.items()]
            s.stuck = ([gap, "Bot changed nothing.", "The bot gives NO sell signal for these shares:"] + held,
                       "অনেক দিন চালু ছিল না, তাই bot কিছু বদলায়নি")
            return s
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
        s.stuck = ([f"Data check FAILED: only {have[d]}/{len(universe)} shares have data for {d}. Bot did nothing today."
                    for d in bad], "আজকের দাম পাওয়া যায়নি, তাই কিছু করা হয়নি")
        return s
    last = good[-1]
    frames = {sym: strategy.prepare(df).set_index("date") for sym, df in data.items()}
    missed_rows, values = [], []

    def missed(d, orders, low_balance):
        # Never shown as an order, so it must never look like a new one.
        missed_rows.extend(signals.rows(cfg, book, mode, d, orders, low_balance, state="expired"))

    def valued(d):
        values.append((d, book.equity_prev, book.cash))

    # Stopped: no date gives a signal. Just resumed: only the newest date does.
    quiet = set(good) if stopped else set(good[:-1]) if resumed else set()
    fills, events, unsent, hit = catch_up(book, good, frames, universe, strategy, real, missed, valued,
                                          quiet=quiet, restart=resumed and book.halted)
    events = [f"{d}: {e}" if len(good) > 1 else e for d, e in events]
    s.__dict__.update(stopped=stopped, marker=marker, dropped_by_stop=dropped_by_stop, notes=notes, good=good, bad=bad,
                      have=have, last=last, frames=frames, fills=fills, events=events, unsent=unsent, hit=hit,
                      missed=missed_rows, values=values)
    return s


def look(cfg, plugin, strategy, records, universe, data, today, mode, claude):
    """The news step: find the shares with a dry run of the book, then ask Claude about them."""
    s = step_book(cfg, plugin, strategy, records, universe, data, mode, "real" if mode in ("alert", "live") else "paper")
    if s is None or s.stuck or s.stopped:
        return newsdesk.Findings(claude, today)
    buys = [o["sym"] for o in s.book.pending if o["side"] == "BUY"] + [x["sym"] for x in s.book.low_balance]
    return newsdesk.gather(claude, records, cfg["name"], buys, list(s.book.positions), today)


def process(cfg, appr, plugin, strategy, h, records, universe, data, today, mode, lines, now, box, findings):
    """Run the book over the loaded data and save it. Returns (report, why the run failed)."""
    name = cfg["name"].upper()
    real = mode in ("alert", "live")
    book_name = "real" if real else "paper"
    # The paper book without news is stepped first: it starts as a copy of the paper book before this run.
    twin = None if real else step_book(cfg, plugin, strategy, records, universe, data, mode, "nonews")
    s = step_book(cfg, plugin, strategy, records, universe, data, mode, book_name)
    if s is None:
        print(f"[{name}] already processed {records.get_state(cfg['name'], book_name)['last_date']}; "
              "run again after the next close")
        return None, None
    if s.stuck:
        text, problem = s.stuck
        box.report("\n".join(lines + text))
        box.run_failed()
        return None, problem
    book, state, stopped, good, bad, have, last = s.book, s.state, s.stopped, s.good, s.bad, s.have, s.last
    frames, fills, events, unsent, hit, notes = s.frames, s.fills, s.events, s.unsent, s.hit, s.notes
    marker, dropped_by_stop, missed_rows = s.marker, s.dropped_by_stop, s.missed
    many = len(good) > 1
    without = {d: value for d, value, _ in twin.values} if twin and not twin.stuck else {}
    for d, value, cash in s.values:
        records.put_equity(cfg["name"], book_name, mode, d, value, cash, state["funded"] if real else cfg["start_cash"],
                           without=without.get(d))
    recorded = 0
    for fl in fills:
        if records.add_order(cfg["name"], mode, fl):
            recorded += 1
        else:
            events.append(f"Duplicate order blocked: {fl['symbol']} {fl['side']} {fl['date']}")
    current = [] if stopped else signals.rows(cfg, book, mode, last, book.pending, book.low_balance, now)
    newsdesk.save_found(records, cfg["name"], findings, now)
    behind = {row["id"]: newsdesk.mark(records, cfg, findings, row, mode) for row in current}
    for row in missed_rows:  # never checked
        row["news_result"], row["news_reason"] = newsdesk.decide(cfg, row["side"], mode, False, [])
    if not real:  # in the real book only the client's answer makes a row "filled"
        for fl in fills:
            # A buy is tried only at the first open after its signal; a sell waits until it can be done.
            if fl["side"] == "SELL" or fl["date"] == good[0]:
                records.fill_signal(cfg["name"], fl)
    # An id may be taken. Waiting: the row stays as it is. Expired: the order is new, so it gets -2, -3 and so on.
    # Answered by the client: it is not issued again.
    new, keep, answered = [], [], set()
    blocked = {}  # symbol -> reason, from the result each row ends up with
    for row in current:
        found = records.latest_issue(row["id"])
        if found is None:
            new.append(row)
        elif found[1] == "expired":
            new.append(dict(row, id=f"{row['id']}-{found[2] + 1}"))
            behind[new[-1]["id"]] = behind[row["id"]]
        elif found[1] == "waiting":  # the row is kept; only a stricter news result reaches it
            keep.append(found[0])
            row = newsdesk.stricter(records, box, records.signal(found[0]), row, behind[row["id"]])
        else:
            answered.add((row["symbol"], row["side"]))
            row = records.signal(found[0])
        if row["side"] == "BUY" and row["news_result"] == "block":
            blocked[row["symbol"]] = row["news_reason"]
    book.pending = [o for o in book.pending if not (o["side"] == "BUY" and o["sym"] in blocked)]
    records.close_signals(cfg["name"], book_name, last, keep=keep)
    count = 0
    for row in new:
        if records.add_signal(row):
            count += not row["low_balance"] and row["news_result"] != "block"
            records.put_decision(row["id"], row["news_result"], row["news_reason"], behind[row["id"]])
    if not stopped:
        newsdesk.save_suggestions(records, cfg["name"], findings, new, book.positions)
    for row in missed_rows:
        records.add_signal(row)
    saved = book.state()
    saved["seen_resume"] = marker
    if real:
        saved["funded"] = state["funded"]
    records.put_state(cfg["name"], saved, book_name)
    if twin and not twin.stuck:
        records.put_state(cfg["name"], dict(twin.book.state(), seen_resume=twin.marker), "nonews")
    lines.insert(1, f"Prices of {last} · data check {have[last]}/{len(universe)}")
    lines += notes
    lines += ["News: no calls, Stop is on"] if stopped and findings.claude else findings.lines()
    if many:
        lines.append(f"Caught up {len(good)} dates: {', '.join(good)}")
    lines += [f"Data check FAILED for {d}: only {have[d]}/{len(universe)} shares have data. Date skipped." for d in bad]
    if stopped:
        lines.append("Stop is on: no buy and no sell signal. Nothing is sold; look after the shares yourself.")
    if dropped_by_stop:
        lines.append("Dropped because of Stop: " + ", ".join(f"{o['side']} {o['sym']}" for o in dropped_by_stop))
    if mode == "paper":
        # Only a run on the price date itself counts. A caught-up date never does, nor a day with Stop on.
        if stopped:
            lines.append("Not counted as a paper day: Stop is on")
        elif last == today:
            records.add_paper_day(cfg["name"], h, last, book.equity_prev)
            lines.append(f"Paper day {records.paper_day_count(cfg['name'], h)} of {int(appr.get('paper_days_required', 20))}")
        else:
            lines.append(f"Not counted as a paper day: prices are of {last}")
    if events:
        lines += ["", "Since the last run:" if many else "Today:"] + [f"  {e}" for e in events]
    if unsent:
        lines += ["", "Not sent to you (signals from missed days):"] + unsent_lines(unsent, book, frames, last)
    action = {"alert": "Place at the next open", "live": "The bot sends these orders itself"}.get(mode, "Simulated at the next open")
    lines += ["", f"Orders for the next trading day ({action}):"]
    listed = [o for o in book.pending if (o["sym"], o["side"]) not in answered]
    lines += [order_line(o, cfg["currency"]) for o in listed] or ["  none"]
    if answered:
        lines.append("Already answered, not listed again: " + ", ".join(sorted(f"{side} {sym}" for sym, side in answered)))
    short = [x for x in book.low_balance if x["sym"] not in blocked]
    if short:
        lines += ["", "Suggested, low balance:"]
        lines += [f"  {x['sym']}: {x['why']} · one share {cfg['currency']} {x['cost']:,.2f}, "
                  f"available {cfg['currency']} {money_down(x['available'])}" for x in short]
    if blocked:
        lines += ["", "Blocked by news, not ordered:"] + [f"  BUY {sym}: {why}" for sym, why in blocked.items()]
    lines += ["", "Open positions:"]
    lines += [f"  {k}: {p['qty']} @ {p['px']:.2f} (now {book.last_close.get(k, p['px']):.2f})" for k, p in book.positions.items()] or ["  none"]
    eq = book.equity_prev
    start_value = state["funded"] if real else cfg["start_cash"]
    lines += ["", f"Value {cfg['currency']} {eq:,.0f} · cash {book.cash:,.0f} · change {(eq / start_value - 1) * 100:+.2f}%"]
    if without:
        lines.append(f"Without news: {cfg['currency']} {without[last]:,.0f}")
    lines.append("Kill switch: STOPPED" if book.halted else f"Kill switch at {book.peak * (1 - cfg['kill_drawdown']):,.0f}")
    text = "\n".join(lines)
    box.report(text)
    box.new_orders(count)
    if mode in ("paper", "live"):  # in alert the client fills, not the bot
        box.filled(recorded)
    if hit:
        box.loss_limit(stopped)
    return text, None
