import math


class Book:
    """Portfolio state and one-day step. Backtest and daily runs share this code."""

    def __init__(self, cfg, plugin, state=None, limit=None):
        """limit is the client's capital limit, used in alert and live only. None means no limit."""
        s = state or {}
        self.cfg, self.plugin = cfg, plugin
        self.limit = limit
        self.low_balance = []  # buy signals of the last step with too little room; not part of the state
        self.cash = s.get("cash", float(cfg["start_cash"]))
        self.peak = s.get("peak", self.cash)
        self.halted = s.get("halted", False)
        self.positions = s.get("positions", {})
        self.pending = s.get("pending", [])
        self.last_close = s.get("last_close", {})
        self.equity_prev = s.get("equity", self.cash)
        self.k = s.get("k", -1)
        self.last_date = s.get("last_date", "")

    def state(self):
        return {"cash": self.cash, "peak": self.peak, "halted": self.halted, "positions": self.positions,
                "pending": self.pending, "last_close": self.last_close, "equity": self.equity_prev,
                "k": self.k, "last_date": self.last_date}

    def equity(self):
        return self.cash + sum(p["qty"] * self.last_close.get(s, p["px"]) for s, p in self.positions.items())

    def kill_orders(self):
        return [{"sym": s, "side": "SELL", "why": "kill switch"} for s in self.positions]

    def money_in(self):
        """What the open shares cost, including the fee."""
        return sum(p["qty"] * p["px"] for p in self.positions.values()) * (1 + self.cfg["fee"])

    def room(self, waiting=0.0):
        """The most one new buy may cost under the limit. waiting is what the buys not yet filled may cost."""
        size = self.cfg["slot"] * min(self.equity_prev, self.limit)
        return max(0.0, min(size, self.cash - waiting, self.limit - self.money_in() - waiting))

    def step(self, d, bars, frames, universe, strategy, quiet=False):
        """quiet: the client pressed Stop. The book is valued as usual, but gives no signal of any kind."""
        fee, cfg, pl = self.cfg["fee"], self.cfg, self.plugin
        self.k += 1
        self.last_date = d
        self.low_balance = []
        fills, trades, events = [], [], []
        still = []
        for o in self.pending:
            sym = o["sym"]
            r = bars.get(sym)
            if r is None:
                if o["side"] == "SELL":
                    still.append(o)
                continue
            prev = self.last_close.get(sym)
            if o["side"] == "BUY":
                if self.halted:
                    continue
                if pl.locked(r, prev, "up"):
                    events.append(f"Skipped BUY {sym}: price locked at upper limit")
                    continue
                if self.limit is None:
                    budget = min(cfg["slot"] * self.equity_prev, self.cash)
                else:
                    budget = min(self.room(), o.get("amount", math.inf))
                qty = math.floor(budget / (r["open"] * (1 + fee)))
                if qty == 0 and self.limit is not None:
                    cost = r["open"] * (1 + fee)
                    lowered = o["amount"] >= cost if "amount" in o else self.limit - self.money_in() < cost
                    why = "capital limit was lowered" if lowered else "price jumped above the order amount"
                    events.append(f"Skipped BUY {sym}: {why}")
                if qty > 0:
                    self.cash -= qty * r["open"] * (1 + fee)
                    self.positions[sym] = {"qty": qty, "px": float(r["open"]), "d": d, "k": self.k}
                    fills.append({"date": d, "symbol": sym, "side": "BUY", "qty": qty, "price": float(r["open"]), "reason": o["why"]})
                    events.append(f"Bought {sym}: {qty} @ {r['open']:.2f}")
            else:
                p = self.positions.get(sym)
                if p is None:
                    continue
                if self.k - p["k"] < pl.settle_days(p["d"]):
                    still.append(o)
                    events.append(f"Waiting to sell {sym}: shares not settled yet")
                    continue
                if pl.locked(r, prev, "down"):
                    still.append(o)
                    events.append(f"Waiting to sell {sym}: price locked at lower limit")
                    continue
                proceeds = p["qty"] * r["open"] * (1 - fee)
                self.cash += proceeds
                ret = (r["open"] * (1 - fee)) / (p["px"] * (1 + fee)) - 1
                fills.append({"date": d, "symbol": sym, "side": "SELL", "qty": p["qty"], "price": float(r["open"]), "reason": o["why"],
                              "ret": float(ret)})
                trades.append({"symbol": sym, "entry": p["d"], "exit": d, "entry_px": p["px"], "exit_px": float(r["open"]), "ret": ret, "reason": o["why"]})
                events.append(f"Sold {sym}: {p['qty']} @ {r['open']:.2f} ({ret * 100:+.1f}%)")
                del self.positions[sym]
        self.pending = still
        for s in universe:
            if s in bars:
                self.last_close[s] = float(bars[s]["close"])
        equity = self.equity()
        day_change = equity / self.equity_prev - 1 if self.equity_prev else 0.0
        self.peak = max(self.peak, equity)
        if not self.halted and equity <= self.peak * (1 - cfg["kill_drawdown"]):
            self.halted = True
            text = f"KILL SWITCH: value {equity:,.0f} is {cfg['kill_drawdown'] * 100:.0f}% below peak"
            if quiet:
                events.append(f"{text}; no sell order, because Stop is on")
            else:
                self.pending = self.kill_orders()
                events.append(f"{text}; all shares are now on the sell list")
        self.equity_prev = equity
        if self.halted or quiet:
            return fills, trades, events
        block_buys = day_change <= -cfg["daily_loss_limit"]
        if block_buys:
            events.append(f"Daily loss limit hit ({day_change * 100:.1f}%): no new buys today")
        waiting = {o["sym"] for o in self.pending}
        n_open = len(self.positions) + sum(1 for o in self.pending if o["side"] == "BUY")
        for s in universe:
            df = frames.get(s)
            if df is None or d not in df.index or s in waiting:
                continue
            sig = strategy.signal(df, df.index.get_loc(d), s in self.positions)
            if not sig:
                continue
            side, why = sig
            if side == "BUY" and s not in self.positions and n_open < cfg["max_positions"] and not block_buys:
                order = {"sym": s, "side": "BUY", "why": why}
                if self.limit is not None:
                    available = self.room(sum(o.get("amount", 0.0) for o in self.pending if o["side"] == "BUY"))
                    cost = self.last_close[s] * (1 + fee)
                    if available < cost:
                        available = available if available >= 0.01 else 0.0
                        self.low_balance.append({"sym": s, "why": why, "cost": cost, "available": available})
                        continue
                    order["amount"] = available
                self.pending.append(order)
                n_open += 1
            elif side == "SELL" and s in self.positions:
                self.pending.append({"sym": s, "side": "SELL", "why": why})
        return fills, trades, events
