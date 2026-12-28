"""FakeStore: invented data so the server can be built and tested before the real database exists.

Every symbol (DEMOA, DEMOB, ...), price, headline and link here is made up. There is no real data.
It holds every order state and every case the contract describes: a normal buy, a low balance buy,
a sell, a blocked buy, an order the bot sends itself, and a Claude suggestion that is present or null.
"""
from datetime import datetime
from typing import Callable, Optional

from .auth import iso
from .store import Store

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


_LIST_KEYS = (
    "id", "market", "currency", "trade_date", "symbol", "side", "suggested_qty", "last_close", "low_balance",
    "available", "one_share_cost", "state", "filled_qty", "filled_price", "news_result", "needs_confirm",
)


class FakeStore(Store):
    def __init__(self, now: Callable[[], datetime]):
        self._now = now
        self._orders = _orders()

    def home(self) -> list[dict]:
        t = self._now()
        today, finished = t.date().isoformat(), iso(t)
        waiting = {}
        for o in self._orders:
            # Only orders the client can answer: not low balance, not blocked, not sent by the bot itself
            if o["state"] == "waiting" and not o["low_balance"] and o["news_result"] != "block" and o["needs_confirm"]:
                waiting[o["market"]] = waiting.get(o["market"], 0) + 1
        base = {"mode": "paper", "stopped": False, "halted": False, "prices_date": today,
                "last_run": {"ok": True, "finished_at": finished, "message": ""}}
        return [
            {**base, "market": "dse", "currency": "BDT", "value": 100450.0, "cash": 80250.0, "change_pct": 0.45,
             "orders_waiting": waiting.get("dse", 0)},
            {**base, "market": "us", "currency": "USD", "value": 10120.0, "cash": 8000.0, "change_pct": 1.2,
             "orders_waiting": waiting.get("us", 0)},
        ]

    def list_orders(self, market: Optional[str] = None, date: Optional[str] = None, state: Optional[str] = None) -> list[dict]:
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

    def get_order(self, order_id: str) -> Optional[dict]:
        for o in self._orders:
            if o["id"] == order_id:
                return dict(o)
        return None
