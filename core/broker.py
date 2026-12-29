"""What a broker must do for the executor. No real broker is written here; see docs/BROKER.md."""
from dataclasses import dataclass, replace

OPEN = ("open", "partially_filled")  # the order can still fill
STATES = OPEN + ("filled", "cancelled", "rejected", "expired")


@dataclass(frozen=True)
class OrderStatus:
    client_order_id: str
    symbol: str
    side: str          # "BUY" or "SELL"
    qty: float         # as ordered
    state: str         # one of STATES; an adapter maps the broker's own words onto these
    filled_qty: float = 0          # the total filled so far
    avg_price: float | None = None  # its average price; None while nothing is filled


class BrokerError(Exception):
    """The call failed. Whether the broker acted on it is not known."""


class NotConnectedError(BrokerError):
    """This market has no broker connection."""


class Broker:
    is_paper = False  # True only for an account with fake money

    def place_order(self, client_order_id, symbol, side, qty, limit_price):
        """Returns OrderStatus. An id the broker already knows must never create a second order."""
        raise NotImplementedError

    def order_status(self, client_order_id):
        """Returns OrderStatus, or None when the broker does not know the order. Raises BrokerError if it cannot tell."""
        raise NotImplementedError

    def cancel_order(self, client_order_id):
        """Asks to cancel. Returns OrderStatus after the request (it may still be open, or filled), or None."""
        raise NotImplementedError

    def positions(self):
        """{symbol: shares held}"""
        raise NotImplementedError

    def cash(self):
        """Money that can be spent without borrowing."""
        raise NotImplementedError


class NotConnected(Broker):
    """The default for every market."""

    def __init__(self, market):
        self.market = market

    def _refuse(self, *args):
        raise NotConnectedError(f"No broker is connected for {self.market}")

    place_order = order_status = cancel_order = positions = cash = _refuse


class FakeBroker(Broker):
    """A broker in memory, for tests."""
    is_paper = True

    def __init__(self, cash):
        self.money, self.held, self.orders = cash, {}, {}
        self.sent, self.calls = [], []  # ids of accepted orders; names of the calls made
        self.on_place = "open"          # or "reject"
        self.drop = 0                   # this many sends fail and never arrive
        self.lose_reply = 0             # this many sends arrive, and the reply is lost
        self.unreadable = False         # order_status fails
        self.fill_on_cancel = 0         # shares that fill while a cancel is on its way

    def place_order(self, client_order_id, symbol, side, qty, limit_price):
        self.calls.append("place")
        if self.drop:
            self.drop -= 1
            raise BrokerError("the order did not arrive")
        if client_order_id not in self.orders:
            state = "rejected" if self.on_place == "reject" else "open"
            self.orders[client_order_id] = OrderStatus(client_order_id, symbol, side, qty, state)
            self.sent.append(client_order_id)
        if self.lose_reply:
            self.lose_reply -= 1
            raise BrokerError("the reply was lost")
        return self.orders[client_order_id]

    def order_status(self, client_order_id):
        self.calls.append("status")
        if self.unreadable:
            raise BrokerError("the status cannot be read")
        return self.orders.get(client_order_id)

    def cancel_order(self, client_order_id):
        self.calls.append("cancel")
        order = self.orders.get(client_order_id)
        if order is None or order.state not in OPEN:
            return order
        if self.fill_on_cancel:
            self.fill(client_order_id, self.fill_on_cancel, 100.0)
        if self.orders[client_order_id].state in OPEN:
            self.end(client_order_id, "cancelled")
        return self.orders[client_order_id]

    def positions(self):
        self.calls.append("positions")
        return {s: q for s, q in self.held.items() if q}

    def cash(self):
        self.calls.append("cash")
        return self.money

    def fill(self, client_order_id, total, price):
        """The order is now filled for `total` shares at the average `price`."""
        o = self.orders[client_order_id]
        sign = 1 if o.side == "BUY" else -1
        self.held[o.symbol] = self.held.get(o.symbol, 0) + sign * (total - o.filled_qty)
        self.money -= sign * (total * price - o.filled_qty * (o.avg_price or 0))
        self.orders[client_order_id] = replace(o, filled_qty=total, avg_price=price,
                                               state="filled" if total >= o.qty else "partially_filled")

    def end(self, client_order_id, state):
        self.orders[client_order_id] = replace(self.orders[client_order_id], state=state)
