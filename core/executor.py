"""Sends the bot's own orders to a broker. DSE and CSE have no broker, so this never runs for them.

The rules: an order is saved before it is sent, and its id is the id of the signal, so one signal never makes two
orders. When something is not known, nothing is sent. This file never changes the book."""
import math
import time
from datetime import datetime, timezone

from core import broker as br
from core import gate, notify
from core.book import Book

SAME = 1e-9  # two share counts closer than this are the same


def run(cfg, appr, plugin, strategy, h, records, broker, limit_price, today, sleep=time.sleep):
    """One pass for one market. limit_price(signal row) gives the price of a new order; today is the market's date.
    Returns the lines it printed."""
    market = cfg["name"]
    out = []

    def say(text):
        out.append(f"[{market.upper()}] {text}")
        notify.show(out[-1])

    if isinstance(broker, br.NotConnected):
        say("The broker is not connected. Nothing was done.")
        return out
    if not records.try_lock_executor(market):
        say("Another executor is already running for this market. Nothing was done.")
        return out
    try:
        mode, _ = gate.resolve_mode(cfg, appr, records, strategy.name, h, plugin)
        if mode not in ("paper", "live"):
            say(f"Mode {mode}: the bot sends no orders. Nothing was done.")
        elif mode == "paper" and broker.is_paper is not True:
            say("Paper mode, but the broker is not marked is_paper. Nothing was done.")
        else:
            Pass(cfg, plugin, records, broker, limit_price, today, mode, say, sleep).go()
    finally:
        records.unlock_executor(market)
    return out


def row_state(order_state, filled):
    """The state of the signal row for an order at the broker."""
    if order_state in br.OPEN:
        return "placed"
    if filled > 0:
        return "filled"  # what filled stays, however the order ended
    return "rejected" if order_state == "rejected" else "expired"


class Pass:
    def __init__(self, cfg, plugin, records, broker, limit_price, today, mode, say, sleep):
        self.cfg, self.plugin, self.records, self.broker = cfg, plugin, records, broker
        self.limit_price, self.today, self.mode, self.say, self.sleep = limit_price, today, mode, say, sleep
        self.market = cfg["name"]
        self.book_name = "real" if mode == "live" else "paper"
        self.box = notify.Outbox(records, cfg, paper=mode == "paper")

    def go(self):
        missing = [o for o in self.records.unfinished_orders(self.market) if self.check(o) == "missing"]
        if self.stopped():
            self.cancel_all()
            return
        unknown = self.note_unknown()
        if unknown:
            self.say(f"Nothing is sent: the state of an order is not known ({', '.join(unknown)})")
            return
        try:
            if not self.positions_match():
                return
            if all(self.send_again(order) for order in missing):  # stops at the first that returns False
                self.send_new()
        except br.BrokerError as e:
            self.say(f"Nothing more is sent: the broker cannot be read ({e})")
        if self.stopped():  # pressed while sending
            self.cancel_all()

    # ---- what the broker says

    def check(self, order):
        """Ask for the status and save it. Returns "saved", "missing" (never arrived) or "unknown"."""
        try:
            status = self.broker.order_status(order["client_order_id"])
            if status is not None:
                self.validate(order, status)
        except Exception as e:
            self.mark(order, "unknown", type(e).__name__)
            return "unknown"
        if status is None:
            if order["acknowledged"]:  # the broker had it, so "never heard of it" is not an answer
                self.mark(order, "unknown", "the broker no longer knows it")
                return "unknown"
            if order["state"] == "unknown":
                self.mark(order, "sending")
            return "missing"
        self.save(order, status)
        return "saved"

    def ask(self, question):
        """A question to the broker. Any failure is a BrokerError, and only its kind is shown."""
        try:
            return question()
        except Exception as e:
            raise br.BrokerError(type(e).__name__) from None

    def validate(self, order, s):
        ok = (s.client_order_id == order["client_order_id"] and (s.symbol, s.side) == (order["symbol"], order["side"])
              and s.state in br.STATES
              and order["filled_qty"] <= s.filled_qty <= order["qty"]
              and (s.filled_qty == 0 or (s.avg_price is not None and 0 < s.avg_price < math.inf))
              and (s.state != "filled" or s.filled_qty > 0))
        if not ok:
            raise br.BrokerError("the answer makes no sense")

    def save(self, order, status):
        price = status.avg_price if status.filled_qty else None
        with self.records.transaction():
            self.records.update_broker_order(order["client_order_id"], status.state, status.filled_qty, price, True)
            self.records.set_signal(order["client_order_id"], row_state(status.state, status.filled_qty),
                                    status.filled_qty, price)
            if status.state == "rejected" and order["side"] == "SELL" and order["state"] != "rejected":
                self.box.sell_rejected(order["symbol"])
        order.update(state=status.state, filled_qty=status.filled_qty, filled_price=price, acknowledged=True)
        self.box.flush()

    def mark(self, order, state, why=""):
        self.records.update_broker_order(order["client_order_id"], state, order["filled_qty"], order["filled_price"],
                                         order["acknowledged"])
        order["state"] = state
        if why:
            self.say(f"The state of the order for {order['symbol']} cannot be read: {why}")

    def close(self, order, why):
        """An order that never reached the broker and will not be sent."""
        with self.records.transaction():
            self.records.update_broker_order(order["client_order_id"], "not_sent", 0, None, False)
            self.records.set_signal(order["client_order_id"], "expired", 0, None)
        self.say(f"{order['side']} {order['symbol']} was not sent: {why}")

    # ---- blocks

    def block(self, kind, symbols):
        """Remember why nothing is sent. A message is written when a share is new in it, and never twice while it stays."""
        with self.records.transaction():
            before = self.records.block(self.market, kind)
            self.records.put_block(self.market, kind, symbols)
            if set(symbols) - set(before):
                (self.box.broker_unknown if kind == "unknown" else self.box.broker_mismatch)(symbols)
        self.box.flush()

    def note_unknown(self):
        unknown = sorted({o["symbol"] for o in self.records.unfinished_orders(self.market) if o["state"] == "unknown"})
        self.block("unknown", unknown)
        return unknown

    # ---- the book and the broker

    def book(self):
        return self.records.get_state(self.market, self.book_name)

    def unapplied(self):
        """[(symbol, side, shares, price)] the broker has filled and the book has not taken in yet."""
        applied = (self.book() or {}).get("applied", {})
        fills = self.records.broker_fills(self.market, self.mode)
        return [(f["symbol"], f["side"], f["filled_qty"] - applied.get(f["client_order_id"], 0), f["filled_price"])
                for f in fills if f["filled_qty"] > applied.get(f["client_order_id"], 0)]

    def expected(self):
        held = {s: p["qty"] for s, p in (self.book() or {}).get("positions", {}).items()}
        for symbol, side, shares, _ in self.unapplied():
            held[symbol] = held.get(symbol, 0) + (shares if side == "BUY" else -shares)
        return held

    def differences(self):
        expected, actual = self.expected(), self.ask(self.broker.positions)
        return sorted(s for s in set(expected) | set(actual) if abs(expected.get(s, 0) - actual.get(s, 0)) > SAME)

    def positions_match(self):
        different = self.differences()
        if different:  # an order may have filled between the two questions, so ask once more
            for order in self.records.unfinished_orders(self.market):
                self.check(order)
            if self.note_unknown():
                return False
            different = self.differences()
        self.block("mismatch", different)
        if different:
            self.say(f"Nothing is sent: the broker and the book differ for {', '.join(different)}")
        return not different

    # ---- stop

    def stop_is_on(self):
        flag = self.records.flags(self.market)
        return bool(flag and flag["stopped"])

    def stopped(self):
        """True while Stop is on. While it can still be undone, wait."""
        while True:
            flag = self.records.flags(self.market)
            if not flag or not flag["stopped"]:
                return False
            wait = (flag["undo_until"] - datetime.now(timezone.utc)).total_seconds()
            if wait <= 0:
                return True
            self.say("Stop was just pressed; waiting until it can no longer be undone")
            self.sleep(wait + 0.1)

    def cancel_all(self):
        self.say("Stop is on: nothing is sent. Open orders are cancelled; what already filled stays.")
        for order in self.records.unfinished_orders(self.market):
            try:
                self.broker.cancel_order(order["client_order_id"])
            except Exception as e:
                self.say(f"Cancel of {order['symbol']} failed ({type(e).__name__}); it is tried again in the next run")
            if self.check(order) == "missing":
                self.close(order, "Stop is on")
        self.note_unknown()

    # ---- sending

    def room(self, row, price, skip=None):
        """(shares that may be ordered at this price, what limits them). Never more than suggested."""
        fee = self.cfg["fee"]
        others = [o for o in self.records.unfinished_orders(self.market) if o["client_order_id"] != skip]
        if row["side"] == "SELL":
            waiting = sum(o["qty"] - o["filled_qty"] for o in others if o["side"] == "SELL" and o["symbol"] == row["symbol"])
            held = min(self.expected().get(row["symbol"], 0),
                       self.ask(self.broker.positions).get(row["symbol"], 0)) - waiting
            return max(0, math.floor(min(row["suggested_qty"], held))), "the shares held"
        state = self.book()
        reserved = sum((o["qty"] - o["filled_qty"]) * o["limit_price"] * (1 + fee) for o in others if o["side"] == "BUY")
        spent = sum(shares * p * (1 + fee) for _, side, shares, p in self.unapplied() if side == "BUY")
        caps = {"the amount available": row["available"] or 0,
                "the cash in the book": state["cash"] - reserved - spent,
                "the broker's cash": self.ask(self.broker.cash) - reserved}
        if self.mode == "live":
            limit = self.records.capital_limit(self.market) or 0
            caps["the capital limit"] = limit - Book(self.cfg, self.plugin, state).money_in() - reserved - spent
        name = min(caps, key=caps.get)
        return max(0, math.floor(min(row["suggested_qty"], caps[name] / (price * (1 + fee))))), name

    def halted(self):
        return self.records.halted(self.market, self.book_name)

    def send_again(self, order):
        """An order that was saved and never arrived. Same id, quantity and price. Returns False to end the pass."""
        row = self.records.signal(order["client_order_id"])
        if row["trade_date"] != self.today or row["mode"] != self.mode:
            self.close(order, "its trading day or mode has passed")
        elif order["side"] == "BUY" and self.halted():
            self.close(order, "the loss limit was reached")
        elif self.room(row, order["limit_price"], skip=order["client_order_id"])[0] < order["qty"]:
            self.close(order, "it no longer fits the money or the shares")
        else:
            return self.send(order)
        return True

    def send(self, order):
        """Send a saved order. After a lost reply, ask first; send once more only if the broker does not know it.
        Returns False when nothing more may be sent."""
        for _ in range(2):
            if self.stop_is_on():
                return False  # go() then closes or cancels it
            try:
                status = self.broker.place_order(order["client_order_id"], order["symbol"], order["side"], order["qty"],
                                                 order["limit_price"])
                self.validate(order, status)
            except Exception as e:
                self.say(f"No clear reply for {order['side']} {order['symbol']} ({type(e).__name__}); asking the broker")
                found = self.check(order)
                if found == "unknown":
                    self.note_unknown()
                    return False
                if found == "saved":
                    return True
                continue
            self.save(order, status)
            return True
        self.say(f"The broker does not know the order for {order['symbol']}. The next run tries again.")
        return False

    def send_new(self):
        if self.book() is None:
            self.say("There is no book yet, so nothing is sent")
            return
        halted = self.halted()
        for row in self.records.sendable_signals(self.market, self.mode, self.today):
            symbol, side = row["symbol"], row["side"]
            if side == "BUY" and halted:
                self.say(f"BUY {symbol} is not sent: the loss limit was reached")
                continue
            if any(o["symbol"] == symbol and o["side"] == side for o in self.records.unfinished_orders(self.market)):
                self.say(f"{side} {symbol} is not sent: an order for it is still open")
                continue
            price = float(self.limit_price(row))
            if not 0 < price < math.inf:
                self.say(f"{side} {symbol} is not sent: no usable limit price")
                continue
            qty, why = self.room(row, price)  # asks the broker, so before Stop is locked out
            with self.records.transaction():
                self.records.lock_flags()  # a stop from here on waits until the order is saved, and then cancels it
                if self.stop_is_on():
                    return
                if self.records.signal(row["id"])["state"] != "waiting":  # a stop or a run changed it meanwhile
                    continue
                if qty < 1:
                    self.records.set_signal(row["id"], "expired", 0, None)
                    self.say(f"{side} {symbol} is not sent: no room for one share under {why}")
                    continue
                order = self.records.add_broker_order(row["id"], self.market, self.mode, symbol, side, qty, price)
                if order is None:  # this signal already has its order
                    continue
                self.records.set_signal(row["id"], "placed", 0, None)
            if not self.send(order) or self.stop_is_on():
                return
