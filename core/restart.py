"""run.py restart: after a gap that is too long, the lead enters the shares the client really holds, and the real book
continues from the newest date."""
import json
from datetime import date, timedelta

from core import daily, events, holdings
from core.book import Book, owned
from core.config import path
from core.records import BOOK_MODES

SETTLED = 10  # entered shares count as bought this many steps ago


def load(cfg, plugin, records, entries):
    """The price history of the universe, the shares held and the shares entered."""
    with open(path("records", cfg["name"], "universe.json"), encoding="utf-8") as f:
        symbols = json.load(f)
    view = holdings.view(cfg, records, "real")
    symbols = list(dict.fromkeys(symbols + list(view["positions"] if view else []) + [s for s, _, _ in entries]))
    today = date.today()
    return plugin.load_history((today - timedelta(days=daily.HISTORY_DAYS)).isoformat(), today.isoformat(),
                               symbols=symbols, use_cache=False)


def _plan(cfg, plugin, records, data, entries):
    """(new state, newest date, text of before and after). Reads only."""
    market, fee = cfg["name"], cfg["fee"]
    state = records.get_state(market, "real")
    if state is None or not state.get("confirm"):
        raise SystemExit(f"[{market.upper()}] There is no real book that waits for answers. Nothing was done.")
    limit = records.capital_limit(market)
    state = daily.fund(state, limit) if limit else state
    found, arrived = events.bonuses(records, market), events.totals(records.arrivals(market), "real")
    book = Book(cfg, plugin, state, confirm=True, events=found, arrivals=arrived)
    dates = sorted({d for df in data.values() for d in df["date"]})
    latest = dates[-1] if dates else ""
    if latest <= book.last_date or sum(d <= book.last_date for d in dates) >= daily.MIN_PAST_DATES:
        raise SystemExit(f"[{market.upper()}] restart is only for a gap that is too long for the daily run. Nothing was done.")
    ignore = set(book.kept.get("ignore", []))
    rows = records.signal_rows(market, BOOK_MODES["real"])
    book.take([r for r in rows if r["id"] not in ignore])
    # Bonuses of the missed days count for what was held, before the entered shares replace it.
    book.reach(latest, {s for s, df in data.items() if len(df)}, book.last_date)
    closes = dict(book.last_close)
    for sym, df in data.items():
        if len(df):
            closes[sym] = float(df["close"].iloc[-1])
    target = {s: (qty, price) for s, qty, price in entries}
    unknown = [s for s in target if s not in data]
    if unknown:
        raise SystemExit(f"[{market.upper()}] No price for {', '.join(unknown)}. Nothing was done.")
    held = {s: p["qty"] for s, p in book.positions.items()}
    cash, added = book.cash, 0.0
    for sym, qty in held.items():  # sales first, so their money pays for the buys
        sold = qty - target.get(sym, (0, 0))[0]
        if sold > 0:
            cash += sold * closes.get(sym, book.positions[sym]["px"]) * (1 - fee)
    for sym, (qty, price) in target.items():
        bought = qty - held.get(sym, 0)
        if bought > 0:
            cost = bought * price * (1 + fee)
            added += max(0.0, cost - cash)
            cash = max(0.0, cash - cost)
    k = book.k + 1
    positions = {s: {"qty": qty, "px": price, "d": latest, "k": k - SETTLED} for s, (qty, price) in target.items()}
    for sym, p in book.positions.items():  # shares on the way are kept; the lead enters only those that can be sold
        coming = p.get("coming", 0)
        if not coming:
            continue
        if sym in positions:
            mine = positions[sym]
            mine.update(px=mine["px"] * mine["qty"] / (mine["qty"] + coming), coming=coming)
        else:
            positions[sym] = {"qty": 0, "coming": coming, "px": p["px"], "d": latest, "k": k - SETTLED}
    value = cash + sum(owned(p) * closes.get(s, p["px"]) for s, p in positions.items())
    applied = {**book.kept.get("applied", {}), **{key: t["qty"] for key, t in book.taken.items()},
               **{r["id"]: r["filled_qty"] for r in rows if r["state"] == "filled"}}
    new = {"cash": cash, "funded": book.funded + added, "peak": book.peak + added, "equity": value,
           "halted": book.halted, "positions": positions, "pending": [], "last_close": closes, "k": k, "last_date": latest,
           "limit_funded": state.get("limit_funded", book.funded), "applied": applied,
           "ignore": sorted(ignore | {r["id"] for r in rows}), "seen_resume": state.get("seen_resume")}
    if book.reached:
        new.update(reached=book.reached, bonus=book.bonus)
    new = dict(Book(cfg, plugin, new, confirm=True, events=found, arrivals=arrived).state(),
               seen_resume=state.get("seen_resume"))

    def side(title, shares, money):
        lines = [f"  {s}: {p['qty']} @ {p['px']:.2f}{daily.on_the_way(p)}" for s, p in shares.items()] or ["  no shares"]
        return [title] + lines + [f"  cash {cfg['currency']} {money:,.2f}"]

    text = "\n".join([f"[{market.upper()}] Restart from the prices of {latest}"] + side("Before:", book.positions, book.cash)
                     + side("After:", positions, cash) + [f"Counted as money the client added: {added:,.2f}",
                                                           "Later changes to earlier answers will not reach the book."])
    return new, latest, text


def restart(cfg, plugin, records, data, entries, agree):
    """entries: [(symbol, shares, average price)]. agree(text) is asked with before and after. True when saved."""
    market = cfg["name"]
    new, latest, text = _plan(cfg, plugin, records, data, entries)
    if not agree(text):
        return False
    with records.transaction():
        records.lock_book(market)  # as daily and news do
        records.lock_flags()
        if _plan(cfg, plugin, records, data, entries)[2] != text:  # an answer or a run came in while asking
            raise SystemExit(f"[{market.upper()}] The book changed while you answered. Run it again. Nothing was done.")
        records.put_state(market, new, "real")
        records.expire_signals(market, "real")
        records.put_equity(market, "real", "alert", latest, new["equity"], new["cash"], new["funded"])
    return True
