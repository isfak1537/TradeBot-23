"""Orders on an Alpaca paper account (fake money). The only trading address here is the paper one: any other raises.
No error text of Alpaca and no key is ever printed or saved: only the HTTP status and our own words.

API: https://docs.alpaca.markets/reference (orders, positions, account, account configurations)"""
import time

import httpx

from core import broker as br

TRADING = "https://paper-api.alpaca.markets"
DATA = "https://data.alpaca.markets"  # prices only; no order can be sent there
RETRIES = 3  # after "too many requests" (429), waiting 1, 2 and 4 seconds
REFUSED = (403, 422)  # the order was looked at and not taken
NO_MARGIN = {"no_shorting": True, "max_margin_multiplier": "1"}
# Alpaca's words for an order. "replaced" and anything new are not known here: never a guess.
OPEN_WORDS = ("new", "accepted", "pending_new", "accepted_for_bidding", "done_for_day", "pending_cancel", "pending_replace",
              "stopped", "suspended", "held", "pending_review", "calculated", "partially_filled")
CLOSED_WORDS = {"filled": "filled", "canceled": "cancelled", "expired": "expired", "rejected": "rejected"}


class Client:
    """One of the two hosts, with the key headers."""

    def __init__(self, base_url, key, secret, transport=None, sleep=time.sleep):
        if base_url not in (TRADING, DATA):
            raise ValueError("Only the paper trading address and the price address of Alpaca are allowed")
        self.base_url, self.transport, self.sleep = base_url, transport, sleep
        self._headers = {"APCA-API-KEY-ID": key, "APCA-API-SECRET-KEY": secret}

    def request(self, method, path, **kwargs):
        """(HTTP status, parsed body or None). Raises BrokerError when there is no answer."""
        for attempt in range(RETRIES + 1):
            try:
                with httpx.Client(base_url=self.base_url, headers=self._headers, transport=self.transport,
                                  timeout=30) as client:
                    reply = client.request(method, path, **kwargs)
            except Exception as e:  # the text of the error could hold a header
                raise br.BrokerError(f"Alpaca cannot be reached ({type(e).__name__})") from None
            if reply.status_code != 429:
                break
            if attempt < RETRIES:
                self.sleep(2 ** attempt)
        else:
            raise br.BrokerError("Alpaca answered HTTP 429 (too many requests)")
        try:
            body = reply.json() if reply.content else None
        except ValueError:
            body = None
        return reply.status_code, body

    def get(self, path, **kwargs):
        """The body of a 200 answer; any other answer raises BrokerError."""
        status, body = self.request("GET", path, **kwargs)
        if status != 200 or body is None:
            raise br.BrokerError(f"Alpaca answered HTTP {status}")
        return body


def _number(x):
    x = float(x)
    return int(x) if x.is_integer() else x


class AlpacaPaper(br.Broker):
    is_paper = True

    def __init__(self, key, secret, url=TRADING, transport=None, sleep=time.sleep):
        if url != TRADING:
            raise ValueError("Orders go to the Alpaca paper address only")
        self.client = Client(url, key, secret, transport, sleep)
        self.ready = False  # no shorting and no margin are confirmed

    # ---- orders

    def _lookup(self, client_order_id):
        """Alpaca's order, or None only when it answers 404. Anything else is "not known"."""
        status, body = self.client.request("GET", "/v2/orders:by_client_order_id",
                                           params={"client_order_id": client_order_id})
        if status == 404:
            return None
        if status != 200 or not body:
            raise br.BrokerError(f"Alpaca answered HTTP {status}")
        return body

    def _status(self, order):
        try:
            word, qty = order["status"], _number(order["qty"])
            filled = _number(order["filled_qty"] or 0)
            price = float(order["filled_avg_price"]) if filled else None
            if word == "calculated" and filled >= qty:
                state = "filled"
            elif word in OPEN_WORDS:
                state = "partially_filled" if filled else "open"
            else:
                state = CLOSED_WORDS[word]
            return br.OrderStatus(order["client_order_id"], order["symbol"], order["side"].upper(), qty, state, filled, price)
        except (KeyError, TypeError, ValueError, AttributeError):
            raise br.BrokerError("Alpaca's order cannot be understood") from None

    def prepare(self):
        """Switch shorting and margin off before the first order, or send nothing."""
        if self.ready:
            return
        settings = self.client.get("/v2/account/configurations")
        if any(settings.get(k) != v for k, v in NO_MARGIN.items()):
            status, settings = self.client.request("PATCH", "/v2/account/configurations", json=NO_MARGIN)
            if status != 200 or any((settings or {}).get(k) != v for k, v in NO_MARGIN.items()):
                raise br.BrokerError(f"Shorting and margin could not be switched off (HTTP {status}); nothing is sent")
        self.ready = True

    @staticmethod
    def order_body(client_order_id, symbol, side, qty, limit_price):
        """A day limit order for whole shares."""
        if qty != int(qty) or qty < 1:
            raise br.BrokerError("only whole shares are ordered")
        return {"symbol": symbol, "qty": str(int(qty)), "side": side.lower(), "type": "limit", "time_in_force": "day",
                "limit_price": f"{limit_price:.2f}" if limit_price >= 1 else f"{limit_price:.4f}",
                "client_order_id": client_order_id}

    def place_order(self, client_order_id, symbol, side, qty, limit_price):
        found = self._lookup(client_order_id)  # always looked up before sending
        if found:
            return self._status(found)
        body = self.order_body(client_order_id, symbol, side, qty, limit_price)
        self.prepare()
        status, reply = self.client.request("POST", "/v2/orders", json=body)
        if status == 200 and reply:
            return self._status(reply)
        if status in REFUSED:
            found = self._lookup(client_order_id)
            return self._status(found) if found else br.OrderStatus(client_order_id, symbol, side, qty, "rejected")
        raise br.BrokerError(f"Alpaca answered HTTP {status}")

    def order_status(self, client_order_id):
        found = self._lookup(client_order_id)
        return self._status(found) if found else None

    def cancel_order(self, client_order_id):
        found = self._lookup(client_order_id)
        if not found:
            return None
        order = self._status(found)
        if order.state not in br.OPEN:
            return order
        status, _ = self.client.request("DELETE", f"/v2/orders/{found['id']}")
        if status not in (200, 204, 422):  # 204: accepted, not yet done. 422: not cancelable
            raise br.BrokerError(f"Alpaca answered HTTP {status}")
        return self.order_status(client_order_id)

    # ---- the account

    def positions(self):
        try:
            return {p["symbol"]: -abs(_number(p["qty"])) if p["side"] == "short" else _number(p["qty"])
                    for p in self.client.get("/v2/positions")}
        except (KeyError, TypeError, ValueError):
            raise br.BrokerError("Alpaca's positions cannot be understood") from None

    def cash(self):
        """Never buying_power: that includes borrowed money."""
        account = self.client.get("/v2/account")
        try:
            return min(float(account["cash"]), float(account["non_marginable_buying_power"]))
        except (KeyError, TypeError, ValueError):
            raise br.BrokerError("Alpaca's account cannot be understood") from None
