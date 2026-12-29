"""RealStore (task P5): the Store that reads and writes the bot's PostgreSQL database.

It holds no SQL. Every read and write goes through core/records.py (and core/holdings.py for holdings), the same
functions the bot uses, so the app and the bot cannot disagree. The database user is tradebot_server (see
config.py): the database itself refuses anything that user may not do.

One short-lived connection is opened for every call and closed again. Nothing is kept between calls, so a
database restart or a second server process cannot leave this store with old data.
"""
import contextlib
from datetime import datetime, timedelta
from typing import Callable, Optional

from core import config, holdings, quantity
from core.records import BOOK_MODES

from .auth import DHAKA, iso
from .store import Invalid, NotAllowed, PasswordNeeded, Store

CLIENT = "client"  # who the database sees: this is also what the bot reads as "the client changed it"
# The ids of the six safety checks, in the order the bot writes them. A test compares this with core/daily.py.
CHECK_IDS = ("backtest", "paper_run", "client_approval", "legal_opinion", "order_route", "limits_armed")
PAPER_DAYS_REQUIRED = 20
_LIST_KEYS = (
    "id", "market", "currency", "trade_date", "symbol", "side", "suggested_qty", "last_close", "low_balance",
    "available", "one_share_cost", "state", "filled_qty", "filled_price", "news_result", "needs_confirm",
)


def _when(t) -> Optional[str]:
    return None if t is None else iso(t)


def _book(mode: str) -> str:
    return "real" if mode in BOOK_MODES["real"] else "paper"


class RealStore(Store):
    def __init__(self, open_records: Callable, now: Callable[[], datetime]):
        """open_records() returns a new records.Records connection. It may raise SystemExit (Records does when it
        cannot connect); that is turned into a plain error here, so the server answers 500 and keeps running."""
        self._open = open_records
        self._now = now

    @contextlib.contextmanager
    def _records(self):
        try:
            rec = self._open()
        except SystemExit:
            raise RuntimeError("the database is not reachable") from None  # no URL, no password in the message
        try:
            yield rec
        finally:
            rec.close()

    # ---- helpers

    @staticmethod
    def _text_ok(value, longest: int) -> bool:
        """PostgreSQL text cannot hold a NUL byte (it would be an error, so a 500). Such text matches nothing."""
        return value is None or (len(value) <= longest and "\x00" not in value)

    @staticmethod
    def _cfg(market: str) -> dict:
        return config.market(market)

    def _currency(self, rec, market: str) -> Optional[str]:
        """The bot's own word first; else the config. None when neither says (the market is not set up yet), and then
        the store shows nothing for it rather than guess a currency."""
        row = rec.safety(market)
        return (row or {}).get("currency") or self._cfg(market).get("currency")

    def _mode(self, rec, market: str) -> str:
        row = rec.safety(market)
        return row["mode"] if row else self._cfg(market).get("mode", "off")

    # ---- reading

    def home(self) -> list[dict]:
        out = []
        with self._records() as rec:
            for name in config.markets():
                safety = rec.safety(name)
                if safety is None:  # the bot has never run for this market: there is nothing to show yet
                    continue
                book = _book(safety["mode"])
                curve = rec.equity(name, book)
                last = curve[-1] if curve else None
                value = float(last["with_news"]) if last else 0.0
                start = float(last["start_value"]) if last else 0.0
                run = rec.last_daily_run(name)
                waiting = sum(1 for s in rec.signals(name)
                              if s["state"] == "waiting" and not s["low_balance"] and s["news_result"] != "block"
                              and s["needs_confirm"])
                flag = rec.flags(name)
                out.append({
                    "market": name, "currency": safety["currency"], "mode": safety["mode"],
                    "stopped": bool(flag and flag["stopped"]), "halted": bool(rec.halted(name)),
                    "prices_date": last["date"] if last else "",
                    "value": value, "cash": float(last["cash"]) if last else 0.0,
                    "change_pct": round((value / start - 1) * 100, 2) if start else 0.0,
                    "orders_waiting": waiting,
                    "last_run": {"ok": bool(run and run["ok"]), "finished_at": _when(run["finished"]) if run and run["finished"] else "",
                                 "message": run["message"] if run and run["message"] else ("" if run else "The bot has not run yet")},
                })
        return out

    def _order(self, rec, row: dict, detail: bool) -> dict:
        out = {k: row[k] for k in _LIST_KEYS}
        if not detail:
            return out
        decision = rec.decision(row["id"])
        news = rec.news_by_ids(decision["news_ids"]) if decision and decision["news_ids"] else []
        suggestion = rec.newest_suggestion(row["id"])
        out.update(
            reason=row["reason"], news_reason=row["news_reason"], news_checked=bool(row["news_checked"]),
            news=[{k: n[k] for k in ("headline", "event", "direction", "url", "published")} for n in news],
            claude_suggestion=None if suggestion is None else
            {"stance": suggestion["stance"], "text": suggestion["text"], "urls": list(suggestion["urls"] or [])},
        )
        return out

    def list_orders(self, market=None, date=None, state=None) -> list[dict]:
        with self._records() as rec:
            rows = []
            for name in ([market] if market else config.markets()):
                rows += rec.signals(name)
            rows = [r for r in rows if (not date or r["trade_date"] == date) and (not state or r["state"] == state)]
            rows.sort(key=lambda r: (r["trade_date"], r["id"]), reverse=True)
            return [self._order(rec, r, False) for r in rows]

    def get_order(self, order_id: str) -> Optional[dict]:
        if not self._text_ok(order_id, 200):
            return None
        with self._records() as rec:
            row = rec.signal(order_id)
            return None if row is None else self._order(rec, row, True)

    # ---- the client's answers

    def _decimals(self, market: str) -> int:
        return int(self._cfg(market).get("qty_decimals", 0))

    def confirm(self, order_id, state, qty, price):
        if not self._text_ok(order_id, 200):
            return None
        with self._records() as rec:
            def check(row):
                if row["needs_confirm"] is False or row["state"] == "rejected":
                    raise NotAllowed("This order cannot be confirmed")
                if state == "placed":
                    if row["news_result"] == "block":
                        raise NotAllowed("This order is blocked by news")
                    if row["state"] in ("filled", "skipped", "expired"):
                        raise NotAllowed("This order is already closed")
                    return
                decimals = self._decimals(row["market"])
                if quantity.down(qty, decimals) != qty:  # a share is whole; a coin has its own number of decimals
                    raise Invalid("qty")
                if row["side"] == "SELL":
                    cfg = self._cfg(row["market"])
                    held = (holdings.view(cfg, rec, _book(row["mode"])) or {"positions": {}})["positions"]
                    have = held.get(row["symbol"], {}).get("qty", 0)
                    book_state = rec.get_state(row["market"], _book(row["mode"])) or {}
                    if row["state"] == "filled" and book_state.get("confirm"):
                        have = quantity.add(have, row["filled_qty"])  # a correction: the book already counts the first answer
                    if qty > have:
                        raise NotAllowed("More than the bot holds")

            row = rec.answer(order_id, state, qty=qty, price=price, check=check)
            return None if row is None else self._order(rec, row, True)

    def skip(self, order_id, reason):
        if not self._text_ok(order_id, 200):
            return None
        if not self._text_ok(reason, 500):
            raise Invalid("reason")
        with self._records() as rec:
            def check(row):
                if row["needs_confirm"] is False or row["state"] == "rejected":
                    raise NotAllowed("This order cannot be skipped")
                # Skip on a filled order means "I did not buy or sell after all": allowed, it clears the fill.

            row = rec.answer(order_id, "skipped", reason=reason, check=check)
            return None if row is None else self._order(rec, row, True)

    def _names(self, market: str):
        return config.markets() if market == "all" else [market]

    def stop(self, market):
        names = self._names(market)
        if any(m not in config.markets() for m in names):
            return None
        with self._records() as rec:
            until = max(rec.stop(m, CLIENT, self._now()) for m in names)
        return {"market": market, "stopped": True, "undo_until": iso(until)}

    def resume(self, market, password_ok):
        if market not in config.markets():
            return None
        with self._records() as rec:
            result = rec.resume(market, CLIENT, self._now(), password_ok)
            if result == "not_stopped":
                raise NotAllowed("This market is not stopped")
            if result == "password_needed":
                raise PasswordNeeded()
            return {"market": market, "stopped": False, "halted": bool(rec.halted(market))}

    # ---- safety and the capital limit

    def safety(self, market):
        if market not in config.markets():
            return None
        cfg = self._cfg(market)
        with self._records() as rec:
            row = rec.safety(market)
            limit = rec.capital_limit(market)
        if row is None:  # before the first run: every check is false and the times are empty
            mode = cfg.get("mode", "off")
            if not cfg.get("currency"):
                return None
            return {"market": market, "currency": cfg["currency"], "mode": mode, "requested_mode": mode,
                    "max_capital": limit, "capital_used": 0.0,
                    "daily_loss_limit_pct": round(cfg.get("daily_loss_limit", 0.05) * 100, 4),
                    "total_loss_limit_pct": round(cfg.get("kill_drawdown", 0.2) * 100, 4), "stop_value": None, "paper_days": 0,
                    "paper_days_required": PAPER_DAYS_REQUIRED, "checks": [{"id": i, "ok": False} for i in CHECK_IDS],
                    "checked_at": None}
        return {"market": market, "currency": row["currency"], "mode": row["mode"],
                "requested_mode": row["requested_mode"], "max_capital": limit,
                "capital_used": float(row["capital_used"] or 0),
                "daily_loss_limit_pct": float(row["daily_loss_limit_pct"]),
                "total_loss_limit_pct": float(row["total_loss_limit_pct"]),
                "stop_value": None if row["stop_value"] is None else float(row["stop_value"]),
                "paper_days": int(row["paper_days"]), "paper_days_required": int(row["paper_days_required"]),
                "checks": row["checks"], "checked_at": _when(row["checked_at"])}

    def set_capital_limit(self, market, max_capital):
        if market not in config.markets():
            return None
        with self._records() as rec:
            if rec.safety(market) is None:  # never run: nothing to limit yet
                return None
            at = self._now()  # the table stamps its own time; the answer gives this server's clock, a moment apart at most
            rec.set_capital_limit(market, max_capital, set_by=CLIENT)
            currency = self._currency(rec, market)
        return {"market": market, "currency": currency, "max_capital": float(max_capital),
                "changed_at": iso(at)}

    # ---- read only lists

    def positions(self, market=None):
        out = []
        with self._records() as rec:
            for name in ([market] if market else config.markets()):
                cfg = self._cfg(name)
                currency = self._currency(rec, name)
                book = _book(self._mode(rec, name))
                view = holdings.view(cfg, rec, book) if currency else None
                if not view:
                    continue
                state = rec.get_state(name, book) or {}
                closes = state.get("last_close", {})
                selling = {s["symbol"] for s in rec.signals(name) if s["state"] == "waiting" and s["side"] == "SELL"}
                for symbol, p in sorted(view["positions"].items()):
                    last = float(closes.get(symbol, p["px"]))
                    out.append({"market": name, "currency": currency, "symbol": symbol, "qty": p["qty"],
                                "avg_price": float(p["px"]), "last_close": last, "bought_on": p["d"],
                                "profit": round((last - float(p["px"])) * p["qty"], 2), "sell_signal": symbol in selling})
        return out

    def news(self, market=None, symbol=None):
        if not self._text_ok(symbol, 32):
            return []
        out = []
        with self._records() as rec:
            for name in ([market] if market else config.markets()):
                for n in rec.news_for_app(name, symbol):
                    out.append({"market": name, "symbol": n["symbol"], "headline": n["headline"], "event": n["event"],
                                "direction": n["direction"], "url": n["url"], "published": n["published"],
                                "checked_at": iso(n["checked_at"])})
        return out

    def results(self, market):
        if market not in config.markets():
            return None
        cfg = self._cfg(market)
        with self._records() as rec:
            safety = rec.safety(market)
            if safety is None:  # the bot has never run for this market: zeros would look like a real result
                return None
            currency, mode = safety["currency"], safety["mode"]
            book = _book(mode)
            curve = rec.equity(market, book)
            report = rec.latest_report(market, cfg.get("strategy", ""))
            state = rec.get_state(market, book) or {}
            since = state.get("since")
            trades = [o for o in rec.orders(market) if o[5] in BOOK_MODES[book] and o[3] > 0 and (not since or o[0] >= since)]
        start = float(curve[0]["start_value"]) if curve else 0.0
        value = float(curve[-1]["with_news"]) if curve else 0.0
        peak, worst = 0.0, 0.0
        for p in curve:
            peak = max(peak, float(p["with_news"]))
            if peak:
                worst = min(worst, (float(p["with_news"]) / peak - 1) * 100)
        sells = [t for t in trades if t[2] == "SELL"]
        return {"market": market, "currency": currency, "mode": mode, "start_value": start, "value": value,
                "change_pct": round((value / start - 1) * 100, 2) if start else 0.0,
                "trades": len(sells), "wins": self._wins(trades, cfg.get("fee", 0.0)),
                "max_drawdown_pct": round(worst, 2),
                "paper_days": int(safety["paper_days"]),
                "paper_days_required": int(safety["paper_days_required"]),
                "backtest_passed": bool(report and report["passed"]),
                "curve": [{"date": p["date"], "with_news": float(p["with_news"]), "without_news": float(p["without_news"])}
                          for p in curve]}

    @staticmethod
    def _wins(trades, fee: float) -> int:
        """A sale wins when, after the fee on both sides, it sold for more than the average cost of that share."""
        held: dict[str, list[float]] = {}  # symbol -> [qty, total cost]
        wins = 0
        for _, symbol, side, qty, price, _, _ in trades:  # already in date order
            have = held.setdefault(symbol, [0.0, 0.0])
            if side == "BUY":
                have[0] += qty
                have[1] += qty * price * (1 + fee)
            elif have[0] > 0:
                cost = have[1] / have[0]
                if price * (1 - fee) > cost:
                    wins += 1
                have[1] -= cost * min(qty, have[0])
                have[0] -= min(qty, have[0])
        return wins

    def register_device(self, installation_id, platform):
        if not self._text_ok(installation_id, 256):
            raise Invalid("installation_id")
        with self._records() as rec:
            return bool(rec.register_device(installation_id, platform))
