import math

from core import quantity

LEDGER = ("cash", "funded", "peak", "equity")  # the money of a book; with its positions, what an answer can change
KEPT = ("since", "ignore", "applied", "counted", "limit_funded")  # keys of the state that a run only has to keep


class Refused(Exception):
    """An answer that cannot be true: it sells shares that the book does not hold."""


def replay(base, log, taken, floors=None):
    """Build the ledger of a book from its start: `base`, then `log` in order, with every answer as it reads now.
    So a corrected answer gives the book that had the right answer from the start. Each answer keeps the fee it was first
    taken in with. Returns (ledger, {id: facts}).

    A "floor" in the log stands for the peak of the book in which one answer still had its earlier, smaller total. It is
    worked out again here, from the answers that count now, so nothing of an answer that is gone stays in it. floors
    is for that inner pass only: it holds the floors before this one, and there a sale takes no more than is held."""
    inner = floors is not None
    floors = {} if floors is None else floors
    money = {k: base[k] for k in LEDGER}
    positions = {s: dict(p) for s, p in base["positions"].items()}
    closes, last_day, facts = dict(base["close"]), base["last_date"], {}
    for i, e in enumerate(log):
        if "take" in e:
            t = taken.get(e["take"])
            if t is None:  # refused: its place in the log waits for a corrected answer
                continue
            sym, qty, price, fee = t["sym"], t["qty"], t["price"], t["fee"]
            late = t["date"] <= last_day  # that date is already valued, so the previous value moves too
            p = positions.get(sym)
            paid = p.get("paid", p["px"] * (1 + base["fee"])) if p else 0.0  # per share, with the fee of that time
            if t["side"] == "BUY":
                cost = qty * price * (1 + fee)
                added = max(0.0, cost - money["cash"])  # money the client added: neither profit nor loss
                money["cash"] = max(0.0, money["cash"] - cost)
                for k in ("funded", "peak", "equity"):
                    money[k] += added
                if late:
                    money["equity"] += qty * t["close"] - cost
                held = p["qty"] if p else 0
                total = quantity.add(qty, held)
                positions[sym] = {"qty": total, "px": (held * p["px"] + qty * price) / total if p else price,
                                  "paid": (held * paid + cost) / total, "d": t["date"], "k": t["k"]}
                facts[e["take"]] = {"added": added, "ret": None}
            else:
                if inner:
                    qty = min(qty, p["qty"] if p else 0)
                    if not qty:
                        continue
                elif p is None or qty > p["qty"]:
                    raise Refused(f"sell of {quantity.text(qty)} {sym}, but the book holds {quantity.text(p['qty']) if p else 0}")
                proceeds = qty * price * (1 - fee)
                money["cash"] += proceeds
                if late:
                    money["equity"] += proceeds - qty * t["close"]
                facts[e["take"]] = {"added": 0.0, "ret": float((price * (1 - fee)) / paid - 1), "bought": (p["d"], p["k"])}
                if qty == p["qty"]:
                    del positions[sym]
                else:
                    positions[sym] = dict(p, qty=quantity.sub(p["qty"], qty))
        elif "day" in e:
            last_day = e["day"]
            closes.update(e["c"])
            money["equity"] = money["cash"] + sum(p["qty"] * closes.get(s, p["px"]) for s, p in positions.items())
            money["peak"] = max(money["peak"], money["equity"])
        elif "fund" in e:
            for k in LEDGER:
                money[k] += e["fund"]
        elif "restart" in e:
            money["peak"] = money["equity"]
        elif "floor" in e and e["floor"] in taken:
            if i not in floors:
                earlier = {**taken, e["floor"]: {**taken[e["floor"]], **e["was"]}}
                other, _ = replay(base, log[:i], earlier, dict(floors))
                floors[i] = other["peak"] - other["funded"]
            money["peak"] = max(money["peak"], floors[i] + money["funded"])
    return dict(money, positions=positions), facts


def decimals(cfg):
    """How many decimals a quantity of this market may have; 0 means whole shares."""
    return cfg.get("qty_decimals", 0)


def min_cost(cfg, price):
    """The least one buy costs with the fee: one share, or the minimum order where fractions are traded."""
    return (cfg["min_order"] if decimals(cfg) else price) * (1 + cfg["fee"])


def buy_qty(cfg, budget, price):
    """The most shares that `budget` pays for at this price, the fee included. 0 when that is under the minimum."""
    fee, places = cfg["fee"], decimals(cfg)
    if not places:
        return math.floor(budget / (price * (1 + fee)))
    qty = quantity.down(max(0.0, budget) / (price * (1 + fee)), places)
    step = quantity.down(10 ** -places, places)
    while qty > 0 and qty * price * (1 + fee) > budget:  # the division may be above the true value by a hair
        # One step less. A very large float does not change by a step, so go at least to the float below it.
        qty = quantity.down(min(quantity.sub(qty, step), math.nextafter(qty, 0)), places)
    return qty if qty * price >= cfg["min_order"] else 0


def price_text(cfg, price):
    """Two decimals. A coin under 1 USD gets as many as it needs, up to eight."""
    if not decimals(cfg) or abs(price) >= 1:
        return f"{price:.2f}"
    whole, _, part = f"{price:.8f}".rstrip("0").partition(".")
    return f"{whole}.{part.ljust(2, '0')}"


class Book:
    """Portfolio state and one-day step. Backtest and daily runs share this code."""

    def __init__(self, cfg, plugin, state=None, limit=None, confirm=False, broker=False):
        """limit is the client's capital limit, used in alert and live only. None means no limit.
        confirm: nothing fills by itself; holdings and cash change only from the client's answers (take).
        broker: the same, but take gets the broker's fills, and a sell signal is kept until the shares are sold."""
        s = state or {}
        self.cfg, self.plugin = cfg, plugin
        self.limit = limit
        self.low_balance = []  # buy signals of the last step with too little room; not part of the state
        self.cash = s["cash"] if "cash" in s else float(cfg["start_cash"])
        self.peak = s.get("peak", self.cash)
        self.halted = s.get("halted", False)
        self.positions = s.get("positions", {})
        self.pending = s.get("pending", [])
        self.last_close = s.get("last_close", {})
        self.equity_prev = s.get("equity", self.cash)
        self.k = s.get("k", -1)
        self.last_date = s.get("last_date", "")
        self.funded = s.get("funded", self.cash)
        self.kept = {k: s[k] for k in KEPT if k in s}
        self.reserved = {}  # symbol -> money of a placed buy without a result; not part of the state
        self.confirm, self.broker = confirm, broker
        self.fed = confirm or broker  # nothing fills by itself
        self.selling = dict(s.get("selling", {}))  # broker only: symbol -> why, of the sell signals not yet done
        if not self.fed and s.get("taken"):  # a live run after alert: what was taken is in the holdings already
            self.kept["counted"] = sorted(set(self.kept.get("counted", [])) | set(s["taken"]))
        if self.fed:
            self.base = s.get("base") or {
                "cash": self.cash, "funded": self.funded, "peak": self.peak, "equity": self.equity_prev,
                "positions": {k: dict(p) for k, p in self.positions.items()}, "last_date": self.last_date,
                "close": {k: self.last_close[k] for k in self.positions if k in self.last_close}, "fee": cfg["fee"]}
            self.log = list(s.get("log", []))
            self.taken = {k: dict(v) for k, v in s.get("taken", {}).items()}
            self.refused = {k: dict(v) for k, v in s.get("refused", {}).items()}

    def state(self):
        out = {"cash": self.cash, "peak": self.peak, "halted": self.halted, "positions": self.positions,
               "pending": self.pending, "last_close": self.last_close, "equity": self.equity_prev,
               "k": self.k, "last_date": self.last_date, **self.kept}
        if self.confirm:
            out["confirm"] = True
        if self.broker:
            out.update(broker=True, selling=self.selling)
        if self.fed:
            out.update(funded=self.funded, base=self.base, log=self.log, taken=self.taken,
                       refused=self.refused,
                       applied={**self.kept.get("applied", {}), **{k: t["qty"] for k, t in self.taken.items()}})
        return out

    def restart_peak(self):
        """The client resumed a halted book: the loss limit is measured from here."""
        self.halted, self.peak = False, self.equity_prev
        if self.fed:
            self.log.append({"restart": True})

    def _place(self, row):
        """Where an answer stands the first time it is seen: its date, the step of that date, and the close then."""
        date = row["trade_date"]
        k = next((e["k"] for e in self.log if "day" in e and e["day"] >= date), None)
        if k is None:
            k = self.k if date <= self.last_date else self.k + 1
        return {"date": date, "k": k, "close": self.last_close.get(row["symbol"], row["filled_price"])}

    def take(self, rows):
        """Take the client's answers into the book: the fills of signal rows (filled_qty and filled_price are totals), and
        "I did not buy or sell" (state skipped) for an answer taken before. Only what differs from what was taken before
        changes anything. Returns (ids that changed, [(row, why)] newly refused, notes)."""
        changed, refused, notes = [], [], []

        def order(r):
            return (r["trade_date"], r["side"] != "BUY", r["id"])

        gone = [r for r in rows if r.get("state") == "skipped" and (r["id"] in self.taken or r["id"] in self.refused)]
        filled = sorted((r for r in rows if r.get("state", "filled") == "filled"), key=order)
        # A sale taken back only gives shares back, so it goes first. A buy taken back goes last, when every sale is
        # as the client now reports it.
        for row in [r for r in gone if r["side"] == "SELL"] + filled + [r for r in gone if r["side"] == "BUY"]:
            if row.get("state") == "skipped":
                self._take_back(row, changed, refused, notes)
            else:
                self._take_fill(row, changed, refused, notes)
        return changed, refused, notes

    def _apply(self, log, taken, ledger, facts, changed):
        before = {k: (v["qty"], v["price"], v.get("ret")) for k, v in self.taken.items()}
        self.log, self.taken = log, taken
        for k, f in facts.items():
            self.taken[k].update(added=f["added"], ret=f["ret"])
        self.cash, self.funded, self.peak = ledger["cash"], ledger["funded"], ledger["peak"]
        self.equity_prev, self.positions = ledger["equity"], ledger["positions"]
        after = {k: (v["qty"], v["price"], v.get("ret")) for k, v in self.taken.items()}
        changed += [k for k in {**before, **after} if before.get(k) != after.get(k) and k not in changed]

    def _refuse(self, row, place, tried, why, refused):
        """Keep the answer that could not be taken, so that the client is told once."""
        no = self.refused.get(row["id"])
        if not no or no["try"] != tried:
            refused.append((row, why))
        self.refused[row["id"]] = {"try": tried, **{k: place[k] for k in ("date", "k", "close")}}

    def _take_back(self, row, changed, refused, notes):
        """As if the answer had never been given: its money, what it added to the peak and its place in the log go."""
        key = row["id"]
        log = [e for e in self.log if e.get("take") != key and e.get("floor") != key]
        if key not in self.taken:  # it was refused, so the book has nothing of it
            self.log = log
            self.refused.pop(key)
            return
        taken = {k: v for k, v in self.taken.items() if k != key}
        try:
            ledger, facts = replay(self.base, log, taken)
        except Refused:
            self._refuse(row, self.taken[key], [0, None], "shares of this buy are already reported sold", refused)
            return
        self._apply(log, taken, ledger, facts, changed)
        self.refused.pop(key, None)
        self.kept.get("applied", {}).pop(key, None)
        notes.append(f"{row['side']} {row['symbol']}: taken back, as the client did not {row['side'].lower()}")

    def _take_fill(self, row, changed, refused, notes):
        key, sym, qty, price = row["id"], row["symbol"], row["filled_qty"], row["filled_price"]
        places = decimals(self.cfg)
        if places:
            qty = quantity.down(qty, places)
        prior, no = self.taken.get(key), self.refused.get(key)
        if prior and (prior["qty"], prior["price"]) == (qty, price):
            self.refused.pop(key, None)
            return
        place = prior or no or self._place(row)
        t = {"sym": sym, "side": row["side"], "qty": qty, "price": price, "fee": place.get("fee", self.cfg["fee"]),
             **{k: place[k] for k in ("date", "k", "close")}}
        log = self.log if prior or no else self.log + [{"take": key}]
        if prior and qty < prior["qty"]:  # a smaller total is a correction: nothing of the larger one stays
            log = [e for e in log if e.get("floor") != key]
        # A larger total may be a later part of the same order, which was true when it was smaller. So the peak does
        # not fall below that of the book with the smaller total.
        if prior and qty > prior["qty"]:
            log = log + [{"floor": key, "was": {"qty": prior["qty"], "price": prior["price"]}}]
        try:
            if not (qty > 0 and price > 0):
                raise Refused("the quantity and the price must be above 0")
            if not places and qty != int(qty):
                raise Refused(f"{qty} is not a whole number of shares")
            ledger, facts = replay(self.base, log, {**self.taken, key: t})
        except Refused as why:
            self._refuse(row, place, [qty, price], str(why), refused)
            if not prior:
                self.log = log
            return
        self._apply(log, {**self.taken, key: t}, ledger, facts, changed)
        self.refused.pop(key, None)
        amount = quantity.text(qty) if places else f"{qty:g}"
        notes.append(f"{row['side']} {sym}: {amount} @ {price_text(self.cfg, price)}")
        if facts[key]["added"] > 0:
            notes.append(f"BUY {sym} cost more than the cash: {facts[key]['added']:,.2f} counted as money the client added")
        bought = facts[key].get("bought")
        if bought and self.plugin and t["k"] - bought[1] < self.plugin.settle_days(bought[0]):
            notes.append(f"SELL {sym}: recorded, but the shares were not settled yet")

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
        for o in [] if self.fed else self.pending:  # with confirmations an unanswered order just ends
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
                qty = buy_qty(cfg, budget, float(r["open"]))
                if qty == 0 and self.limit is not None:
                    cost = min_cost(cfg, r["open"])
                    lowered = o["amount"] >= cost if "amount" in o else self.limit - self.money_in() < cost
                    why = "capital limit was lowered" if lowered else "price jumped above the order amount"
                    events.append(f"Skipped BUY {sym}: {why}")
                if qty > 0:
                    self.cash -= qty * r["open"] * (1 + fee)
                    self.positions[sym] = {"qty": qty, "px": float(r["open"]), "d": d, "k": self.k}
                    fills.append({"date": d, "symbol": sym, "side": "BUY", "qty": qty, "price": float(r["open"]), "reason": o["why"]})
                    events.append(f"Bought {sym}: {quantity.text(qty)} @ {price_text(cfg, r['open'])}")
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
                events.append(f"Sold {sym}: {quantity.text(p['qty'])} @ {price_text(cfg, r['open'])} ({ret * 100:+.1f}%)")
                del self.positions[sym]
        self.pending = still
        for s in universe:
            if s in bars:
                self.last_close[s] = float(bars[s]["close"])
        equity = self.equity()
        if self.fed:
            tracked = set(self.base["positions"]) | {t["sym"] for t in self.taken.values()}
            self.log.append({"day": d, "k": self.k, "c": {s: self.last_close[s] for s in sorted(tracked) if s in self.last_close}})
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
        if quiet:
            self.selling = {}  # what Stop silenced does not come back
        if self.fed and self.halted and not quiet:  # shown again every trading day until reported sold
            self.pending = self.kill_orders()
        if self.halted or quiet:
            return fills, trades, events
        block_buys = day_change <= -cfg["daily_loss_limit"]
        if block_buys:
            events.append(f"Daily loss limit hit ({day_change * 100:.1f}%): no new buys today")
        waiting = {o["sym"] for o in self.pending}
        if self.broker:  # a sell that did not fill is signalled again, whatever the rule says today
            self.selling = {s: why for s, why in self.selling.items() if s in self.positions}
            for s, why in self.selling.items():
                if s not in waiting:
                    self.pending.append({"sym": s, "side": "SELL", "why": why})
                    waiting.add(s)
        n_open = len(self.positions) + sum(1 for o in self.pending if o["side"] == "BUY")
        n_open += len(set(self.reserved) - set(self.positions))
        held_money = sum(self.reserved.values())
        for s in universe:
            df = frames.get(s)
            if df is None or d not in df.index or s in waiting:
                continue
            sig = strategy.signal(df, df.index.get_loc(d), s in self.positions)
            if not sig:
                continue
            side, why = sig
            if side == "BUY" and s not in self.positions and s not in self.reserved and n_open < cfg["max_positions"] and not block_buys:
                order = {"sym": s, "side": "BUY", "why": why}
                if self.limit is not None:
                    available = self.room(held_money + sum(o.get("amount", 0.0) for o in self.pending if o["side"] == "BUY"))
                    cost = min_cost(cfg, self.last_close[s])
                    if available < cost:
                        available = available if available >= 0.01 else 0.0
                        self.low_balance.append({"sym": s, "why": why, "cost": cost, "available": available})
                        continue
                    order["amount"] = available
                self.pending.append(order)
                n_open += 1
            elif side == "SELL" and s in self.positions:
                self.pending.append({"sym": s, "side": "SELL", "why": why})
                if self.broker:
                    self.selling[s] = why
        return fills, trades, events
