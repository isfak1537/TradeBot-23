import copy
import json
import math
import os
import time
from datetime import date, datetime, timedelta, timezone
from types import SimpleNamespace

from core import broker as br
from core import events as corporate
from core import executor, gate, holdings, holidays, news as newsdesk, notify, quantity, signals
from core.book import Book, owned, price_text
from core.config import path
from core.records import BOOK_MODES

HISTORY_DAYS = 200
MIN_PAST_DATES = 60  # loaded price dates up to the last processed one, so the 50-day average is there when catching up
BROKER_PROBLEM = "Broker-এর সাথে হিসাব মেলানো যায়নি, তাই কিছু বদলানো হয়নি"
CHECK_IDS = {"backtest passed": "backtest", "paper run": "paper_run", "client approval": "client_approval",
             "legal opinion": "legal_opinion", "order route and keys": "order_route", "limits armed": "limits_armed"}


def money_down(x):
    """Two decimals, rounded down, so a shown amount is never more than the bot allows."""
    return f"{math.floor(x * 100 + 1e-6) / 100:,.2f}"


def order_line(o, currency):
    amount = f" (up to {currency} {money_down(o['amount'])})" if "amount" in o else ""
    return f"  {o['side']} {o['sym']}{amount}: {o['why']}"


def fund(state, limit):
    """The real book's money follows the client's limit upwards only. Added money is neither profit nor loss.
    limit_funded is the part of `funded` that came from the limit; the rest the client added by buying."""
    if state is None:
        return {"cash": limit, "peak": limit, "equity": limit, "funded": limit, "limit_funded": limit}
    state = dict({"limit_funded": state["funded"]}, **state)
    extra = limit - state["limit_funded"]
    if extra <= 0:
        return state
    state.update({k: state[k] + extra for k in ("cash", "peak", "equity", "funded")}, limit_funded=limit)
    if "log" in state:
        state["log"] = state["log"] + [{"fund": extra}]
    return state


def on_the_way(p):
    return f" · {p['coming']} on the way, cannot be sold yet" if p.get("coming") else ""


def unwatched(cfg, records):
    """(symbols, warning text) when the real book holds shares, for a run that does not use that book."""
    view = holdings.view(cfg, records, "real")  # with answers no run has taken yet
    held = view and view["positions"]
    if not held:
        return None
    return list(held), "\n".join([f"[{cfg['name'].upper()}] WARNING: the real book holds shares that this run does not watch.",
                      "The bot gives NO sell signal for them:"]
                                  + [f"  {s}: {p['qty']}{on_the_way(p)}" for s, p in held.items()])


def catch_up(book, todo, frames, universe, strategy, real, missed, valued, quiet=(), restart=False, answers=None,
             prices=None):
    """Run the book over each date in order. In the real book an order the client never received does not fill:
    signals from missed days are only listed, and kill switch sells wait until this report has shown them.
    missed(date, orders, low_balance) gets those signals, and valued(date) is called after every date.
    Dates in `quiet` give no signal (Stop). restart: the client resumed a halted book, so the loss limit is measured from
    the value before the newest date. Returns whether the loss limit was hit in these dates, too.
    With confirmations, answers(date) takes the client's answers in before each date is valued, and no order is carried
    from one date to the next. prices: the real prices per share, when frames holds prices adjusted for signals."""
    received = [] if book.fed else list(book.pending)
    fills, events, unsent, held_back = [], [], [], []
    hit = False
    for d in todo:
        if restart and d == todo[-1]:
            book.restart_peak()
        if answers:
            answers(d)
        was_halted = book.halted
        rows = frames if prices is None else prices
        bars = {s: rows[s].loc[d] for s in universe if s in rows and d in rows[s].index}
        day_fills, _, day_events = book.step(d, bars, frames, universe, strategy, quiet=d in quiet)
        hit = hit or (book.halted and not was_halted)
        fills += day_fills
        events += [(d, e) for e in day_events]
        valued(d)
        if not (real or book.fed) or d == todo[-1]:
            continue
        new = [o for o in book.pending if all(o is not r for r in received)]
        # A received sell stays until it fills, also when the kill switch has just replaced the waiting orders.
        received = [o for o in received if o["side"] == "SELL" and book.positions.get(o["sym"], {}).get("qty")]
        for o in new:
            if o["why"] != "kill switch":
                unsent.append((d, o["side"], o["sym"], o["why"]))
            elif not book.fed and o["sym"] not in {r["sym"] for r in received}:
                held_back.append(o)
        unsent += [(d, "BUY", x["sym"], x["why"]) for x in book.low_balance]
        missed(d, [o for o in new if o["why"] != "kill switch"], book.low_balance)
        book.pending = list(received)
    book.pending += [o for o in held_back if book.positions.get(o["sym"], {}).get("qty")]
    # Hit on a date without signals, and Stop is off now: the sell list is still due.
    if hit and todo[-1] not in quiet and not any(o["why"] == "kill switch" for o in book.pending):
        selling = {o["sym"] for o in book.pending if o["side"] == "SELL"}
        book.pending += [o for o in book.kill_orders() if o["sym"] not in selling]
    return fills, events, unsent, hit


def record_taken(records, market, book, changed):
    """The fills that book.take applied (the client's answers or the broker's), also in the list of trades."""
    for key in changed:
        t, row = book.taken.get(key), records.signal(key)
        if t is None:  # taken back
            records.void_fill(key)
            continue
        records.put_fill(key, market, row["mode"], dict(t, symbol=t["sym"], reason=row["reason"]))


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
    is worked out when the run is saved, after the news step. news is a core.news_client.Claude, or None without a key.
    While another daily run of this market is going, this one changes nothing and returns None."""
    with records.run_lock(cfg["name"]) as free:
        if not free:
            notify.show(f"[{cfg['name'].upper()}] A daily run is already going; this one does nothing")
            return None
        records.lock_market(cfg["name"], wait=True)  # an execute or a repair finishes first
        try:
            return _locked(cfg, records, load, today, now, sleep, news)
        finally:
            records.unlock_market(cfg["name"])


def _locked(cfg, records, load, today, now, sleep, news):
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
            "capital_used": sum(owned(p) * p["px"] for p in positions.values()) * (1 + cfg["fee"]),
            "paper_days": gate.paper_days(cfg, records, h),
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
    warning = None if real else unwatched(cfg, records)
    if warning:
        box.warning(*warning)
        box.flush()
    holidays.closed(cfg)  # a broken list of closed days stops the run here, before anything else is saved
    if mode == "off":
        with records.transaction():
            for book_name in ("paper", "real"):
                records.expire_signals(cfg["name"], book_name)
            safety()
        print(f"[{name}] mode is off; nothing to do")
        return None, None
    given = now  # a test's clock; without one, the time is read again when it is used after a slow step
    now = given or datetime.now(timezone.utc)  # for the market's date and the question to the broker
    broker = None
    if plugin.has_broker:
        if cfg.get("paper_confirm"):
            raise SystemExit(f"[{name}] paper_confirm cannot be on: the bot sends the orders of this market itself. "
                             "Nothing was done.")
        broker = plugin.broker()
        if isinstance(broker, br.NotConnected):
            executor.note_trouble(records, box, cfg["name"], "not connected", True)
            print(f"[{name}] Not connected: there is no broker connection. Nothing was done.")
            safety()
            return None, BROKER_PROBLEM
        if broker.is_paper is not True:
            raise SystemExit(f"[{name}] the broker is not marked is_paper. Nothing was done.")
        executor.note_trouble(records, box, cfg["name"], "not connected", False)
    uf = path("records", cfg["name"], "universe.json")
    if not os.path.exists(uf):
        raise SystemExit(f"[{name}] no universe yet: run the backtest first")
    with open(uf, encoding="utf-8") as f:
        universe = json.load(f)
    today = today or plugin.today(now)
    first = (date.fromisoformat(today) - timedelta(days=HISTORY_DAYS)).isoformat()
    data = plugin.load_history(first, today, symbols=universe, use_cache=False)
    top = "PRACTICE STRATEGY · " if getattr(strategy, "practice", False) else ""
    lines = [f"{top}[{name}] Daily report · mode {mode.upper()}"]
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
    at_broker = None
    if broker is not None:  # before the book is stepped: what the broker says about the orders. Nothing is sent.
        at_broker = executor.sync(cfg, plugin, records, broker, "live" if real else "paper",
                                  lambda text: print(f"[{name}] {text}"), now)
        if not at_broker.ok:
            text = "\n".join(lines + at_broker.lines)
            with records.transaction():
                box.report(text)
                safety()
            box.flush()
            return text, BROKER_PROBLEM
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
                    # The trade date is decided now: after the news and any wait, the market may have opened.
                    now = given or datetime.now(timezone.utc)
                    text, problem = process(cfg, appr, plugin, strategy, h, records, universe, data, today, mode,
                                            lines, now, box, findings, at_broker)
                    safety()
                    break
            continue
        print(f"[{name}] Stop was just pressed; waiting until it can no longer be undone")
        sleep(wait + 0.1)
    box.flush()  # only now is everything saved
    return text, problem


def step_book(cfg, plugin, strategy, records, universe, data, mode, book_name, today=None):
    """One book over the dates it has not processed. It reads and computes, and writes nothing, so it can also tell
    before the news step which shares will need news. Returns None when the newest date is already processed."""
    name = cfg["name"].upper()
    real = mode in ("alert", "live")
    dates = sorted({d for df in data.values() for d in df["date"]})
    latest = dates[-1]
    state = records.get_state(cfg["name"], book_name)
    paper = records.get_state(cfg["name"])
    # A paper book made with the other paper_confirm setting ends here, and a new one starts.
    switched = not real and paper is not None and bool(paper.get("confirm")) != bool(cfg.get("paper_confirm"))
    old_date = None
    if book_name == "nonews":  # the paper book without news: a fresh copy whenever the two are not at the same date
        if switched or state is None or state.get("last_date") != (paper or {}).get("last_date"):
            state = None if switched else copy.deepcopy(paper)
    elif switched:
        old_date, state = paper.get("last_date", ""), None
    # The client's limit applies to real money only. Paper and backtest run without it.
    limit = records.capital_limit(cfg["name"]) if real else None
    if real and limit is None:  # the gate refuses real modes without one
        raise SystemExit(f"[{name}] no capital limit. Nothing was done.")
    if real:
        state = fund(state, limit)
    # With a broker the broker's fills feed the book. Without one, the real book has only the client's answers.
    broker = plugin.has_broker and book_name != "nonews"
    confirm = not plugin.has_broker and book_name != "nonews" and (real or bool(cfg.get("paper_confirm")))
    found = corporate.bonuses(records, cfg["name"])
    arrivals, history = None, None
    if found and book_name != "nonews":
        arrivals = corporate.totals(records.arrivals(cfg["name"]), book_name)
        if book_name == "paper" and not confirm:
            since = (state or {}).get("since", "")
            history = [(day, sym, qty if side == "BUY" else -qty)
                       for day, sym, side, qty, _, placed, _ in records.orders(cfg["name"]) if placed == "paper" and day >= since]
    book = Book(cfg, plugin, state, limit=limit, confirm=confirm, broker=broker, events=found, arrivals=arrivals,
                history=history)
    if latest <= book.last_date:
        return None
    s = SimpleNamespace(book=book, state=state, last_date=book.last_date, stuck=None, switched=switched)
    if switched and book_name == "paper":
        today = date.today().isoformat() if today is None else today
        # Its own first date; when the old book already had that date, the day of the switch, so that day is not counted.
        book.kept = {"since": today if old_date >= latest else latest,
                     "ignore": [r["id"] for r in records.signal_rows(cfg["name"], BOOK_MODES["paper"])]}
    ignore = set(book.kept.get("ignore", []))
    taken = {"changed": [], "refused": [], "notes_answers": []}
    answers = None
    if confirm or broker:
        counted = ignore | set(book.kept.get("counted", []))

        def rows(state):
            return [r for r in records.signal_rows(cfg["name"], BOOK_MODES[book_name], state) if r["id"] not in counted]

        for r in rows("placed"):
            if r["side"] == "BUY":
                money = r["one_share_cost"] if r["low_balance"] else r["available"]
                if broker:  # what has filled is paid for already
                    money = max(0.0, (money or 0.0) - (r["filled_qty"] or 0) * (r["filled_price"] or 0) * (1 + cfg["fee"]))
                book.reserved[r["symbol"]] = book.reserved.get(r["symbol"], 0.0) + (money or 0.0)
        # take uses the filled ones, and the skipped ones it had taken before
        answered = [r for r in records.broker_rows(cfg["name"], BOOK_MODES[book_name]) if r["id"] not in counted] \
            if broker else rows(None)

        def answers(d):
            changed, refused, notes = book.take([r for r in answered if r["trade_date"] <= d or d == good[-1]])
            taken["changed"] += [k for k in changed if k not in taken["changed"]]
            taken["refused"] += refused
            taken["notes_answers"] += notes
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
            held = [f"  {sym}: {p['qty']}{on_the_way(p)}" for sym, p in book.positions.items()]
            fix = [f"Then run: python run.py restart {cfg['name']}"] if book.confirm else []
            s.stuck = ([gap, "Bot changed nothing.", "The bot gives NO sell signal for these shares:"] + held + fix,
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
    # Signals see prices adjusted for bonuses; fills, price limits and everything shown use the real ones.
    frames = {sym: strategy.prepare(corporate.adjust(df, found, sym)).set_index("date") for sym, df in data.items()}
    prices = {sym: corporate.trading_days(df, found, sym).set_index("date") for sym, df in data.items()}
    missed_rows, values = [], []

    def missed(d, orders, low_balance):
        # Never shown as an order, so it must never look like a new one.
        missed_rows.extend(signals.rows(cfg, book, mode, d, orders, low_balance, state="expired"))

    def valued(d):
        values.append((d, book.equity_prev, book.cash, book.funded))

    # Stopped: no date gives a signal. Just resumed: only the newest date does.
    quiet = set(good) if stopped else set(good[:-1]) if resumed else set()
    fills, events, unsent, hit = catch_up(book, good, frames, universe, strategy, real, missed, valued,
                                          quiet=quiet, restart=resumed and book.halted, answers=answers,
                                          prices=prices)
    events = [f"{d}: {e}" if len(good) > 1 else e for d, e in events]
    taken["changed"] += [k for k in book.corrected if k not in taken["changed"]]
    s.__dict__.update(stopped=stopped, marker=marker, dropped_by_stop=dropped_by_stop, notes=notes, good=good, bad=bad,
                      have=have, last=last, frames=frames, fills=fills, events=events, unsent=unsent, hit=hit,
                      missed=missed_rows, values=values, **taken)
    return s


def look(cfg, plugin, strategy, records, universe, data, today, mode, claude):
    """The news step: find the shares with a dry run of the book, then ask Claude about them."""
    book_name = "real" if mode in ("alert", "live") else "paper"
    s = step_book(cfg, plugin, strategy, records, universe, data, mode, book_name, today)
    if s is None or s.stuck or s.stopped:
        return newsdesk.Findings(claude, today)
    buys = [o["sym"] for o in s.book.pending if o["side"] == "BUY"] + [x["sym"] for x in s.book.low_balance]
    return newsdesk.gather(claude, records, cfg["name"], buys, list(s.book.positions), today)


def process(cfg, appr, plugin, strategy, h, records, universe, data, today, mode, lines, now, box, findings,
            at_broker=None):
    """Run the book over the loaded data and save it. Returns (report, why the run failed)."""
    name = cfg["name"].upper()
    real = mode in ("alert", "live")
    book_name = "real" if real else "paper"
    # The paper book without news is stepped first: it starts as a copy of the paper book before this run.
    # With confirmations it does not run: nothing fills without the client, so it could not differ.
    rehearsal = not real and bool(cfg.get("paper_confirm"))
    twin = None if real or rehearsal or plugin.has_broker else step_book(cfg, plugin, strategy, records, universe, data, mode, "nonews")
    s = step_book(cfg, plugin, strategy, records, universe, data, mode, book_name, today)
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
    without = {d: value for d, value, _, _ in twin.values} if twin and not twin.stuck else {}
    for d, value, cash, funded in s.values:
        records.put_equity(cfg["name"], book_name, mode, d, value, cash, funded if real or book.fed else cfg["start_cash"],
                           without=without.get(d))
    if s.switched:
        records.expire_signals(cfg["name"], "paper")
    record_taken(records, cfg["name"], book, s.changed)
    for row, _ in s.refused:
        box.fill_refused(row["symbol"]) if book.broker else box.answer_refused(row["symbol"], row["id"])
    ignore = set(book.kept.get("ignore", []))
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
    if not real and not book.fed:  # with confirmations only the client's answer makes a row "filled"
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
        elif found[1] == "expired" or found[0] in ignore:  # a row of an earlier book does not count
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
        saved["funded"] = book.funded
    records.put_state(cfg["name"], saved, book_name)
    if twin and not twin.stuck:
        records.put_state(cfg["name"], dict(twin.book.state(), seen_resume=twin.marker), "nonews")
    lines.insert(1, f"Prices of {last} · data check {have[last]}/{len(universe)}")
    lines += notes
    if not plugin.has_broker:  # a broker market has the broker's calendar
        next_day = signals.trade_date(cfg, last, now)
        if not holidays.has_list(cfg, next_day):
            lines.append(f"No holiday list for {next_day[:4]} in config/holidays.json: weekdays only, so a holiday can "
                         "be taken for a trading day.")
    if plugin.report_note:
        lines.append(plugin.report_note)
    if s.switched:
        lines.append(f"A new paper book was started with {cfg['currency']} {cfg['start_cash']:,.0f}, because paper_confirm was "
                     f"switched {'on' if book.confirm else 'off'}. Waiting orders of the old book expired.")
    lines += ["News: no calls, Stop is on"] if stopped and findings.claude else findings.lines()
    if many:
        lines.append(f"Caught up {len(good)} dates: {', '.join(good)}")
    lines += [f"Data check FAILED for {d}: only {have[d]}/{len(universe)} shares have data. Date skipped." for d in bad]
    if stopped:
        lines.append("Stop is on: no buy and no sell signal. Nothing is sold; look after the shares yourself.")
    if dropped_by_stop:
        lines.append("Dropped because of Stop: " + ", ".join(f"{o['side']} {o['sym']}" for o in dropped_by_stop))
    if at_broker:
        lines.append(f"Broker cash {cfg['currency']} {at_broker.cash:,.2f} · book cash {cfg['currency']} {book.cash:,.2f}")
    if mode == "paper" and book.confirm:
        lines.append("Not counted as a paper day: paper_confirm is on (a rehearsal)")
    elif mode == "paper" and getattr(strategy, "practice", False):
        lines.append("Not counted as a paper day: practice strategy")
    elif mode == "paper":
        # Only a run on the price date itself counts. A caught-up date never does, nor a day with Stop on.
        if stopped:
            lines.append("Not counted as a paper day: Stop is on")
        elif at_broker and at_broker.unknown:
            lines.append("Not counted as a paper day: the state of an order at the broker is not known")
        elif last == plugin.counted_day(today):
            records.add_paper_day(cfg["name"], h, last, book.equity_prev)
            saved_count = records.paper_day_count(cfg["name"], h)
            lines.append(f"Paper day {saved_count} of {int(appr.get('paper_days_required', 20))}")
        else:
            lines.append(f"Not counted as a paper day: prices are of {last}")
    if s.notes_answers or s.refused:
        lines += ["", "Filled at the broker:" if book.broker else "Your answers:"] + [f"  {n}" for n in s.notes_answers]
        lines += [f"  {row['side']} {row['symbol']}: not taken, {why}" for row, why in s.refused]
    if events:
        lines += ["", "Since the last run:" if many else "Today:"] + [f"  {e}" for e in events]
    if unsent:
        lines += ["", "Not sent to you (signals from missed days):"] + unsent_lines(unsent, book, frames, last)
    if book.broker:
        action = "The bot sends these orders itself"
    else:
        action = ("Place at the next open" if real else "Answer in the app; nothing fills by itself" if book.confirm
                  else "Simulated at the next open")
    lines += ["", f"Orders for the next trading day ({action}):"]
    listed = [o for o in book.pending if (o["sym"], o["side"]) not in answered]
    lines += [order_line(o, cfg["currency"]) for o in listed] or ["  none"]
    if answered:
        lines.append("Already answered, not listed again: " + ", ".join(sorted(f"{side} {sym}" for sym, side in answered)))
    if book.fed:
        placed = [r for r in records.signal_rows(cfg["name"], BOOK_MODES[book_name], "placed") if r["id"] not in ignore]
        if placed:
            lines.append(("Open at the broker: " if book.broker else "Waiting for a result: ") + ", ".join(f"{r['side']} {r['symbol']}" for r in placed))
    short = [x for x in book.low_balance if x["sym"] not in blocked]
    if short:
        lines += ["", "Suggested, low balance:"]
        lines += [f"  {x['sym']}: {x['why']} · one share {cfg['currency']} {x['cost']:,.2f}, "
                  f"available {cfg['currency']} {money_down(x['available'])}" for x in short]
    if blocked:
        lines += ["", "Blocked by news, not ordered:"] + [f"  BUY {sym}: {why}" for sym, why in blocked.items()]
    lines += ["", "Open positions:"]
    lines += [f"  {k}: {quantity.text(p['qty'])} @ {price_text(cfg, p['px'])} "
              f"(now {price_text(cfg, book.last_close.get(k, p['px']))}){on_the_way(p)}"
              for k, p in book.positions.items()] or ["  none"]
    eq = book.equity_prev
    start_value = book.funded if real or book.fed else cfg["start_cash"]
    lines += ["", f"Value {cfg['currency']} {eq:,.0f} · cash {book.cash:,.0f} · change {(eq / start_value - 1) * 100:+.2f}%"]
    if without:
        lines.append(f"Without news: {cfg['currency']} {without[last]:,.0f}")
    lines.append("Kill switch: STOPPED" if book.halted else f"Kill switch at {book.peak * (1 - cfg['kill_drawdown']):,.0f}")
    text = "\n".join(lines)
    box.report(text)
    box.new_orders(count)
    if mode in ("paper", "live"):  # in alert the client fills, not the bot
        box.filled(len(s.changed) if book.broker else recorded)
    if hit:
        box.loss_limit(stopped)
    return text, None
