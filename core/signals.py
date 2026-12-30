"""One row per order shown to the client: its dates and amounts. It reads the book and never changes it."""
import math
from datetime import date, datetime, time, timedelta, timezone

from core import holidays, quantity
from core.book import decimals, min_cost

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


def trade_date(cfg, signal_date, now=None):
    """The first trading weekday after signal_date on which the client can still act at the time `now`.
    Today counts only before the market opens; a market that trades round the clock always counts today, in UTC.
    Without `now` it is simply the next trading day. A closed day of config/holidays.json is never one."""
    days = cfg.get("trading_days")
    if not days:
        raise SystemExit(f"[{cfg['name']}] trading_days is not set in config/markets.json")
    day = date.fromisoformat(signal_date) + timedelta(days=1)
    if now is not None and cfg.get("round_the_clock"):
        day = max(day, now.astimezone(timezone.utc).date())
    elif now is not None:
        opens = time.fromisoformat(cfg["opens"]) if "opens" in cfg else None
        local = now.astimezone(opens.tzinfo if opens else timezone.utc)
        before_open = opens is not None and local.time() < opens.replace(tzinfo=None)
        day = max(day, local.date() + timedelta(days=0 if before_open else 1))
    shut = holidays.closed(cfg)
    while WEEKDAYS[day.weekday()] not in days or day.isoformat() in shut:
        day += timedelta(days=1)
    return day.isoformat()


def _down(x):
    return math.floor(x * 100 + 1e-6) / 100


def _up(x):
    return math.ceil(x * 100 - 1e-6) / 100


def rows(cfg, book, mode, signal_date, orders, low_balance, now=None, state="waiting"):
    """Rows for the orders and low balance suggestions that the book holds after the close of signal_date."""
    # A market with a broker has its own calendar, with its holidays.
    day = book.plugin.trade_date(signal_date, now) if book.broker else trade_date(cfg, signal_date, now)
    fee = cfg["fee"]
    mark = "paper-" if mode == "paper" else ""
    # In paper, what is left for the waiting buys; money from sales not yet filled is not counted.
    cash = book.cash - sum(book.reserved.values())

    def row(sym, side, why, qty, close, low=False, available=None, cost=None):
        return {"id": f"{cfg['name']}-{mark}{day}-{sym}-{side}", "market": cfg["name"], "currency": cfg["currency"],
                "mode": mode, "signal_date": signal_date, "trade_date": day, "symbol": sym, "side": side,
                "suggested_qty": qty, "last_close": close, "low_balance": low,
                "available": None if available is None else _down(available),
                "one_share_cost": None if cost is None else _up(cost), "state": state,
                "news_result": "buy" if side == "BUY" else "sell", "needs_confirm": not book.broker and (mode == "alert" or book.confirm),
                "reason": why, "news_reason": None, "news_checked": False}

    out = []
    for o in orders:
        sym = o["sym"]
        if o["side"] == "SELL":
            held = book.positions[sym]
            why = o["why"]
            if book.confirm and book.k + 1 - held["k"] < book.plugin.settle_days(held["d"]):
                why += " · shares not settled yet"
            out.append(row(sym, "SELL", why, held["qty"], book.last_close.get(sym, held["px"])))
            continue
        close = book.last_close[sym]
        unit, cost = close * (1 + fee), min_cost(cfg, close)
        if "amount" in o:  # real book: the book has already reserved this much under the limit
            available = o["amount"]
        else:
            available = max(0.0, min(cfg["slot"] * book.equity_prev, cash))
        low = available < cost
        if not low and "amount" not in o:
            cash -= available
        places = decimals(cfg)
        qty = 0 if low else quantity.down(available / unit, places) if places else math.floor(available / unit)
        out.append(row(sym, "BUY", o["why"], qty, close, low, available, cost))
    for x in low_balance:
        out.append(row(x["sym"], "BUY", x["why"], 0, book.last_close[x["sym"]], True, x["available"], x["cost"]))
    return out
