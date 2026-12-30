"""run.py repair: the lead makes the paper book of a broker market agree with the broker again, after a split or when
the two differ. Nothing is sent to the broker, and nothing is saved before the lead types yes."""
import copy
from datetime import datetime, timedelta, timezone

from core import broker as br
from core import daily, executor, notify
from core.book import Book

LOOKBACK = 30  # days of prices that are loaded to find the newest close


def run(cfg, plugin, records, ask, now=None):
    """ask(prompt) gives what the lead types. Returns True when something was saved."""
    market, name = cfg["name"], cfg["name"].upper()
    if not plugin.has_broker:
        raise SystemExit(f"[{name}] this market has no broker; there is nothing to repair. Nothing was done.")
    broker = plugin.broker()
    if isinstance(broker, br.NotConnected):
        raise SystemExit(f"[{name}] the broker is not connected. Nothing was done.")
    if broker.is_paper is not True:
        raise SystemExit(f"[{name}] the broker is not marked is_paper. Nothing was done.")
    if not records.lock_market(market):
        raise SystemExit(f"[{name}] another run of this market is already running. Nothing was done.")
    try:
        return _repair(cfg, plugin, records, broker, ask, now or datetime.now(timezone.utc))
    finally:
        records.unlock_market(market)


def _newest_closes(cfg, plugin, symbols, now):
    """(date, {symbol: close}) of the newest finished day."""
    today = notify.local_time(cfg, now).date()
    data = plugin.load_history((today - timedelta(days=LOOKBACK)).isoformat(), today.isoformat(), symbols=symbols,
                               use_cache=False)
    session = plugin.session(today.isoformat())
    before = today.isoformat() if not session or now < session[1] else (today + timedelta(days=1)).isoformat()
    closes, newest = {}, ""
    for symbol, df in data.items():
        df = df[df["date"] < before]
        if len(df):
            closes[symbol] = float(df["close"].iloc[-1])
            newest = max(newest, df["date"].iloc[-1])
    return newest, closes


def _repair(cfg, plugin, records, broker, ask, now):
    market, name, fee = cfg["name"], cfg["name"].upper(), cfg["fee"]
    say = notify.show

    def refuse(why):
        raise SystemExit(f"[{name}] {why}. Nothing was changed.")

    p = executor.Pass(cfg, plugin, records, broker, None, None, "paper", lambda t: say(f"[{name}] {t}"), None)
    p.settle(now)
    if records.unfinished_orders(market):
        refuse("an order is still open at the broker; run the repair after it has ended")
    state = records.get_state(market)
    if not state or not state.get("broker"):
        refuse("there is no paper book that takes broker fills")
    book = Book(cfg, plugin, state, broker=True)
    skip = set(book.kept.get("ignore", [])) | set(book.kept.get("counted", []))
    rows = [r for r in records.broker_rows(market, ["paper"]) if r["id"] not in skip]
    # A fill that a daily run has already refused is taken again, so that it is named here with its reason too.
    told = {key: no["try"] for key, no in book.refused.items()}
    for no in book.refused.values():
        no["try"] = None
    changed, refused, _ = book.take(rows)
    unsaid = [row for row, _ in refused if book.refused[row["id"]]["try"] != told.get(row["id"])]  # no message yet

    def show_refused():
        if refused:
            say("The book cannot take these fills; they are not in the book and not in the list of trades:")
            for row, why in refused:
                say(f"  {row['side']} {row['symbol']}: {why}")

    try:
        theirs = p.ask(broker.positions)
    except br.BrokerError as e:
        refuse(f"the broker cannot be read ({e})")
    ours = {s: pos["qty"] for s, pos in book.positions.items()}
    different = [s for s in sorted(set(ours) | set(theirs)) if abs(ours.get(s, 0) - theirs.get(s, 0)) > executor.SAME]
    if not different:
        records.put_block(market, "mismatch", [])
        show_refused()
        say(f"[{name}] The broker and the book hold the same shares. Nothing was changed.")
        return False
    newest, closes = _newest_closes(cfg, plugin, different, now)

    say(f"[{name}] Repair of the paper book. Shares that differ:")
    for s in different:
        say(f"  {s}: ours {ours.get(s, 0):g}, broker {theirs.get(s, 0):g}")
    say("split: the total cost stays; only the number of shares and the average price change.")
    say(f"trade: missing shares count as sold, extra shares as bought, at the close of {newest}, from the book's cash.")
    how = {}
    for s in different:
        how[s] = ask(f"{s}: split or trade? ").strip()
        if how[s] not in ("split", "trade"):
            refuse(f"'{how[s]}' is neither split nor trade")
        if how[s] == "split" and not (ours.get(s, 0) > 0 and theirs.get(s, 0) > 0):
            refuse(f"{s} cannot be a split: it needs shares in the book and at the broker")
        if s not in closes:
            refuse(f"there is no price for {s}")

    positions = copy.deepcopy(book.positions)
    cash, trades = book.cash, []
    # Sales first, so their money can pay for the buys.
    for s in sorted(different, key=lambda s: (theirs.get(s, 0) > ours.get(s, 0), s)):
        old, new = ours.get(s, 0), theirs.get(s, 0)
        if how[s] == "split":
            pos = positions[s]
            pos["px"] = pos["px"] * old / new
            if "paid" in pos:
                pos["paid"] = pos["paid"] * old / new
            pos["qty"] = new
            continue
        price = closes[s]
        if new < old:
            cash += (old - new) * price * (1 - fee)
            trades.append({"date": newest, "symbol": s, "side": "SELL", "qty": old - new, "price": price, "reason": "repair",
                           "ret": price * (1 - fee) / (positions[s]["px"] * (1 + fee)) - 1})
            if new:
                positions[s]["qty"] = new
            else:
                del positions[s]
        else:
            cost = (new - old) * price * (1 + fee)
            if cost > cash + 1e-9:
                refuse(f"the cash in the book is not enough: {s} needs {cost:,.2f} and the book has {cash:,.2f}")
            cash = max(0.0, cash - cost)
            pos = positions.get(s) or {"qty": 0, "px": price, "d": newest, "k": book.k}
            pos["px"] = (pos["qty"] * pos["px"] + (new - old) * price) / new
            pos.pop("paid", None)
            pos["qty"] = new
            positions[s] = pos
            trades.append({"date": newest, "symbol": s, "side": "BUY", "qty": new - old, "price": price, "reason": "repair"})

    def show(title, shares, money):
        say(title)
        for s, pos in shares.items():
            say(f"  {s}: {pos['qty']:g} @ {pos['px']:.2f}")
        say(f"  cash {cfg['currency']} {money:,.2f}")

    show("Before:", book.positions, book.cash)
    show("After:", positions, cash)
    show_refused()
    if ask("Type yes to save this: ").strip() != "yes":
        say(f"[{name}] Nothing was changed.")
        return False

    # The book starts again from here: a later run must not work the old fills out once more.
    saved = book.state()
    applied, counted = saved["applied"], sorted(set(book.kept.get("counted", [])) | {r["id"] for r in rows})
    for key in ("base", "log", "taken", "refused"):
        saved.pop(key)
    saved.update(cash=cash, positions=positions, applied=applied, counted=counted,
                 pending=[o for o in book.pending if o["sym"] in positions or o["side"] == "BUY"],
                 selling={s: why for s, why in book.selling.items() if s in positions},
                 last_close={**book.last_close, **{s: closes[s] for s in different}})
    saved = dict(Book(cfg, plugin, saved, broker=True).state(), seen_resume=state.get("seen_resume"))
    stamp = now.strftime("%Y%m%d%H%M%S%f")
    box = notify.Outbox(records, cfg, paper=True)
    with records.transaction():
        records.lock_book(market)
        records.put_state(market, saved)
        daily.record_taken(records, market, book, changed)  # no later run takes these fills: they are counted now
        records.expire_signals(market, "paper")  # their quantities are of the old book; the next daily run gives new ones
        for t in trades:
            records.put_fill(f"repair:{stamp}:{t['symbol']}", market, "paper", t)
        for row in unsaid:  # no later run sees these fills again
            box.fill_refused(row["symbol"])
        records.put_block(market, "mismatch", [])
    box.flush()
    say(f"[{name}] Saved.")
    return True
