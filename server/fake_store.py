"""FakeStore: invented data so the server can be built and tested before the real database exists.

Every symbol (DEMOA, DEMOB, ...), price, headline and link here is made up. There is no real data.
It holds every order state and every case the contract describes: a normal buy, a low balance buy,
a sell, a blocked buy, an order the bot sends itself, and a Claude suggestion that is present or null.
"""
import threading
from datetime import datetime, timedelta
from typing import Callable, Optional

from .auth import iso
from .store import Invalid, NotAllowed, PasswordNeeded, Store

UNDO_WINDOW = timedelta(seconds=30)  # after Stop the client may undo without the password
_FEE = 1.004  # invented fee, only to make one_share_cost differ from last_close
_NEWS_1 = {
    "headline": "Example headline: quarterly result",
    "event": "earnings",
    "direction": "bad",
    "url": "https://example.com/news/1",
    "published": "2026-12-27",
}
_NEWS_HALT = {
    "headline": "Example headline: trading halted",
    "event": "trading_halt",
    "direction": "bad",
    "url": "https://example.com/news/2",
    "published": "2026-12-28",
}


def _order(market, currency, trade_date, symbol, side, *, state="waiting", qty=0, close, low=False, available=None,
           news="buy", needs_confirm=True, filled_qty=0, filled_price=None, reason="Example rule fired",
           news_reason=None, news_items=(), suggestion=None):
    buy = side == "BUY"
    one_share = round(close * _FEE, 2) if buy else None
    return {
        "id": f"{market}-{trade_date}-{symbol}-{side}",
        "market": market,
        "currency": currency,
        "trade_date": trade_date,
        "symbol": symbol,
        "side": side,
        "suggested_qty": qty,
        "last_close": close,
        "low_balance": low,
        "available": available if buy else None,
        "one_share_cost": one_share,
        "state": state,
        "filled_qty": filled_qty,
        "filled_price": filled_price,
        "news_result": news,
        "needs_confirm": needs_confirm,
        "reason": reason,
        "news_reason": news_reason,
        "news_checked": True,
        "news": list(news_items),
        "claude_suggestion": suggestion,
    }


def _orders() -> list[dict]:
    return [
        # Normal buy, waiting, with bad earnings news (warn) and a Claude opinion
        _order("dse", "BDT", "2026-12-29", "DEMOA", "BUY", qty=30, close=330.0, available=10000.0, news="warn",
               reason="20-day average crossed above 50-day", news_reason=_NEWS_1["headline"], news_items=[_NEWS_1],
               suggestion={"stance": "caution", "text": "Example text: the result was weak.", "urls": [_NEWS_1["url"]]}),
        # Low balance buy: not enough room for one share, so suggested_qty is 0
        _order("dse", "BDT", "2026-12-29", "DEMOB", "BUY", qty=0, close=538.0, low=True, available=200.0,
               reason="20-day average crossed above 50-day"),
        # Sell: no available amount and no one-share cost
        _order("dse", "BDT", "2026-12-29", "DEMOC", "SELL", qty=15, close=120.0, news="sell",
               reason="Stop loss rule fired"),
        # Blocked buy: listed for information only
        _order("dse", "BDT", "2026-12-29", "DEMOD", "BUY", qty=10, close=75.0, available=5000.0, news="block",
               reason="20-day average crossed above 50-day", news_reason=_NEWS_HALT["headline"],
               news_items=[_NEWS_HALT]),
        # The other states
        _order("dse", "BDT", "2026-12-28", "DEMOE", "BUY", state="placed", qty=40, close=88.5, available=4000.0,
               news="warn"),
        _order("dse", "BDT", "2026-12-28", "DEMOF", "BUY", state="filled", qty=20, close=150.0, available=3000.0,
               filled_qty=20, filled_price=150.5),
        _order("dse", "BDT", "2026-12-28", "DEMOG", "SELL", state="skipped", qty=8, close=210.0, news="sell"),
        _order("dse", "BDT", "2026-12-27", "DEMOH", "BUY", state="expired", qty=12, close=64.0, available=2000.0),
        # The bot sends these itself (global market), so there is no confirm button
        _order("us", "USD", "2026-12-28", "DEMOI", "BUY", state="rejected", qty=5, close=100.0, available=900.0,
               needs_confirm=False),
        _order("us", "USD", "2026-12-29", "DEMOL", "BUY", qty=4, close=60.0, available=500.0, needs_confirm=False),
        _order("us", "USD", "2026-12-28", "DEMOK", "BUY", state="filled", qty=3, close=50.0, available=400.0,
               needs_confirm=False, filled_qty=3, filled_price=50.1),
    ]


_MARKETS = {  # invented figures
    "dse": {"currency": "BDT", "value": 100450.0, "cash": 80250.0, "change_pct": 0.45, "max_capital": 5000.0,
            "start_value": 100000.0, "paper_days": 6, "stop_value": 82675.0},
    "us": {"currency": "USD", "value": 10120.0, "cash": 8000.0, "change_pct": 1.2, "max_capital": None,
           "start_value": 10000.0, "paper_days": 3, "stop_value": 8250.0},
}
_POSITIONS = [
    {"market": "dse", "currency": "BDT", "symbol": "DEMOF", "qty": 20, "avg_price": 150.5, "last_close": 152.0,
     "bought_on": "2026-12-29", "profit": 30.0, "sell_signal": False},
    {"market": "dse", "currency": "BDT", "symbol": "DEMOC", "qty": 15, "avg_price": 118.0, "last_close": 120.0,
     "bought_on": "2026-12-22", "profit": 30.0, "sell_signal": True},
    {"market": "us", "currency": "USD", "symbol": "DEMOK", "qty": 3, "avg_price": 50.1, "last_close": 51.0,
     "bought_on": "2026-12-29", "profit": 2.7, "sell_signal": False},
]
_CHECKED = "2026-12-28T15:01:00+06:00"
_NEWS = [
    {"market": "dse", "symbol": "DEMOA", **_NEWS_1, "checked_at": _CHECKED},
    {"market": "dse", "symbol": "DEMOD", **_NEWS_HALT, "checked_at": _CHECKED},
    {"market": "dse", "symbol": None, "headline": "Example headline: policy rate unchanged", "event": "policy_or_economy",
     "direction": "neutral", "url": "https://example.com/news/3", "published": "2026-12-28", "checked_at": _CHECKED},
    {"market": "us", "symbol": "DEMOI", "headline": "Example headline: new dividend", "event": "dividend",
     "direction": "good", "url": "https://example.com/news/4", "published": "2026-12-27", "checked_at": _CHECKED},
]
_LIST_KEYS = (
    "id", "market", "currency", "trade_date", "symbol", "side", "suggested_qty", "last_close", "low_balance",
    "available", "one_share_cost", "state", "filled_qty", "filled_price", "news_result", "needs_confirm",
)


def _whole(x):
    return int(x) if float(x).is_integer() else float(x)


class FakeStore(Store):
    """Everything is kept in memory and guarded by one lock, so two requests never write at the same time.

    The answers the client sends (confirm, skip, stop, resume, capital limit) really change this data, so the
    tests can check them. They are lost when the server stops. TRADEBOT_DATA=real uses RealStore (the database) instead.
    """

    def __init__(self, now: Callable[[], datetime], halted=()):
        self._now = now
        self._lock = threading.RLock()
        self._orders = _orders()
        self._market = {m: dict(v, stopped=False, halted=m in halted, undo_until=None, expired_by_stop=[])
                        for m, v in _MARKETS.items()}
        self._changes: list[dict] = []
        self._devices: set[tuple[str, str]] = set()

    # ---- reading

    def home(self) -> list[dict]:
        with self._lock:
            t = self._now()
            today, finished = t.date().isoformat(), iso(t)
            waiting = {}
            for o in self._orders:
                # Only orders the client can answer: not low balance, not blocked, not sent by the bot itself
                if o["state"] == "waiting" and not o["low_balance"] and o["news_result"] != "block" and o["needs_confirm"]:
                    waiting[o["market"]] = waiting.get(o["market"], 0) + 1
            base = {"mode": "paper", "prices_date": today, "last_run": {"ok": True, "finished_at": finished, "message": ""}}
            return [
                {**base, "market": m, "currency": v["currency"], "stopped": v["stopped"], "halted": v["halted"],
                 "value": v["value"], "cash": v["cash"], "change_pct": v["change_pct"],
                 "orders_waiting": waiting.get(m, 0)}
                for m, v in self._market.items()
            ]

    def list_orders(self, market: Optional[str] = None, date: Optional[str] = None, state: Optional[str] = None) -> list[dict]:
        with self._lock:
            out = []
            for o in self._orders:
                if market and o["market"] != market:
                    continue
                if date and o["trade_date"] != date:
                    continue
                if state and o["state"] != state:
                    continue
                out.append({k: o[k] for k in _LIST_KEYS})
            return out

    def _find(self, order_id: str) -> Optional[dict]:
        return next((o for o in self._orders if o["id"] == order_id), None)

    def get_order(self, order_id: str) -> Optional[dict]:
        with self._lock:
            o = self._find(order_id)
            return dict(o) if o else None

    # ---- the client's answers

    def confirm(self, order_id, state, qty, price):
        with self._lock:
            o = self._find(order_id)
            if o is None:
                return None
            if not o["needs_confirm"] or o["state"] == "rejected":
                raise NotAllowed("This order cannot be confirmed")
            if state == "placed":
                if o["news_result"] == "block":
                    raise NotAllowed("This order is blocked by news and cannot be placed")  # `filled` is still allowed
                if o["state"] in ("filled", "skipped", "expired"):
                    raise NotAllowed("This order is already closed")
                o["state"] = "placed"
            else:
                # A share is whole. Only crypto may be a fraction.
                if o["market"] != "binance" and not float(qty).is_integer():
                    raise Invalid("qty")
                o.update(state="filled", filled_qty=_whole(qty), filled_price=float(price))  # replaces, never adds
            return dict(o)

    def skip(self, order_id, reason):
        with self._lock:
            o = self._find(order_id)
            if o is None:
                return None
            if not o["needs_confirm"] or o["state"] == "rejected":
                raise NotAllowed("This order cannot be skipped")
            # On a filled order this means "I did not buy or sell": nothing is filled any more.
            o.update(state="skipped", filled_qty=0, filled_price=None, skip_reason=reason)
            return dict(o)

    def stop(self, market):
        with self._lock:
            names = list(self._market) if market == "all" else [market]
            if any(m not in self._market for m in names):
                return None
            t = self._now()
            for m in names:
                st = self._market[m]
                if st["stopped"]:
                    continue  # already stopped: keep the first undo time
                st["stopped"] = True
                st["undo_until"] = t + UNDO_WINDOW
                st["expired_by_stop"] = []
                for o in self._orders:
                    if o["market"] == m and o["state"] == "waiting":
                        o["state"] = "expired"
                        st["expired_by_stop"].append(o["id"])
            until = max(self._market[m]["undo_until"] for m in names)
            return {"market": market, "stopped": True, "undo_until": iso(until)}

    def resume(self, market, password_ok):
        with self._lock:
            st = self._market.get(market)
            if st is None:
                return None
            if not st["stopped"] and not st["halted"]:
                raise NotAllowed("This market is not stopped")
            undo = st["stopped"] and not st["halted"] and self._now() < st["undo_until"]
            if not undo and not password_ok:
                raise PasswordNeeded()
            if undo:  # bring back only the orders this stop expired and nobody answered since
                for o in self._orders:
                    if o["id"] in st["expired_by_stop"] and o["state"] == "expired":
                        o["state"] = "waiting"
            st.update(stopped=False, halted=False, undo_until=None, expired_by_stop=[])
            return {"market": market, "stopped": False, "halted": False}

    def safety(self, market):
        with self._lock:
            v = self._market.get(market)
            if v is None:
                return None
            ok = {"backtest": False, "paper_run": False, "client_approval": False, "legal_opinion": False,
                  "order_route": False, "limits_armed": True}
            return {"market": market, "currency": v["currency"], "mode": "paper", "requested_mode": "paper",
                    "max_capital": v["max_capital"], "capital_used": 0.0, "daily_loss_limit_pct": 5.0,
                    "total_loss_limit_pct": 20.0, "stop_value": v["stop_value"], "paper_days": v["paper_days"],
                    "paper_days_required": 20, "checks": [{"id": k, "ok": b} for k, b in ok.items()],
                    "checked_at": iso(self._now())}

    def set_capital_limit(self, market, max_capital):
        with self._lock:
            v = self._market.get(market)
            if v is None:
                return None
            at = iso(self._now())
            self._changes.append({"market": market, "old": v["max_capital"], "new": float(max_capital), "at": at})
            v["max_capital"] = float(max_capital)
            return {"market": market, "currency": v["currency"], "max_capital": float(max_capital), "changed_at": at}

    def capital_changes(self) -> list[dict]:
        """Every change with its time (the contract says each one is kept)."""
        with self._lock:
            return [dict(c) for c in self._changes]

    # ---- read only lists

    def positions(self, market=None):
        with self._lock:
            return [dict(p) for p in _POSITIONS if not market or p["market"] == market]

    def news(self, market=None, symbol=None):
        with self._lock:
            return [dict(n) for n in _NEWS if (not market or n["market"] == market) and (not symbol or n["symbol"] == symbol)]

    def results(self, market):
        with self._lock:
            v = self._market.get(market)
            if v is None:
                return None
            return {"market": market, "currency": v["currency"], "mode": "paper", "start_value": v["start_value"],
                    "value": v["value"], "change_pct": v["change_pct"], "trades": 4, "wins": 1, "max_drawdown_pct": -1.2,
                    "paper_days": v["paper_days"], "paper_days_required": 20, "backtest_passed": False,
                    "curve": [{"date": "2026-12-27", "with_news": v["start_value"] * 1.002, "without_news": v["start_value"] * 1.0015},
                              {"date": "2026-12-28", "with_news": v["value"], "without_news": v["value"] - 150.0}]}

    def register_device(self, installation_id, platform):
        with self._lock:
            self._devices.add((installation_id, platform))
            return True

    def remove_device(self, installation_id):
        with self._lock:
            self._devices = {d for d in self._devices if d[0] != installation_id}
