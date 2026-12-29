"""`run.py broker-check us`: the human tries the Alpaca paper account with their own keys. It answers what the
documentation does not say. It prints statuses and our own words only, never a key, a header or Alpaca's text."""
import math
from datetime import date, timedelta

from core import broker as br

SYMBOL = "AAPL"


def run(plugin, ask, say=print):
    """ask(prompt) gives what the human types. A test order is placed only after yes, and always cancelled."""
    broker = plugin.broker()
    if isinstance(broker, br.NotConnected):
        say("not connected: set ALPACA_PAPER_KEY_ID and ALPACA_PAPER_SECRET. Nothing was done.")
        return
    client = broker.client
    try:
        status, account = client.request("GET", "/v2/account")
        say(f"account: HTTP {status}")
        if status != 200:
            say("The keys do not open a paper account. Nothing more was done.")
            return
        say(f"cash {account.get('cash')}, without margin {account.get('non_marginable_buying_power')}")
        today = plugin.today(plugin.clock())
        say(f"calendar: the last finished day is {today}; the next trading day is {plugin.trade_date(today)}")
        try:
            data = plugin.load_history((date.fromisoformat(today) - timedelta(days=10)).isoformat(), today, symbols=[SYMBOL])
        except SystemExit as refused:
            say(str(refused))
            return
        if SYMBOL not in data:
            say(f"historical prices of all exchanges: no bar for {SYMBOL}. Tell the lead. Nothing more was done.")
            return
        say("historical prices of all exchanges: HTTP 200")
        status, _ = client.request("GET", "/v2/orders:by_client_order_id", params={"client_order_id": "broker-check-unknown"})
        say(f"unknown id: HTTP {status}")
    except br.BrokerError as e:
        say(f"a step failed: {e}. No test order was placed.")
        return

    limit = math.floor(float(data[SYMBOL]["close"].iloc[-1]) * 50) / 100  # half the last close: it must not fill
    if ask(f"Place a test buy of 1 {SYMBOL} at {limit:.2f} USD on the PAPER account, then cancel it? Type yes: ").strip() != "yes":
        say("No test order was placed.")
        return
    key = f"broker-check-{plugin.clock():%Y%m%d%H%M%S}"
    body = broker.order_body(key, SYMBOL, "BUY", 1, limit)
    made = []  # Alpaca's ids of every order that a send created

    def send(label, repeat):
        status, reply = client.request("POST", "/v2/orders", json=body)
        if status == 200 and reply:
            made.append(reply.get("id"))
        say(f"{label}: HTTP {status}" + (" ACCEPTED a second order with the same id. Tell the lead."
                                         if repeat and status == 200 else ""))

    def state():
        order = broker.order_status(key)
        say(f"status: {order.state if order else 'not known'}")

    try:
        broker.prepare()
        say("shorting and margin are switched off")
        send("order", False)
        if not made:
            return
        state()
        send("repeat while open", True)
        status, _ = client.request("DELETE", f"/v2/orders/{made[0]}")
        say(f"cancel: HTTP {status}")
        state()
        send("repeat after the cancel", True)
    except br.BrokerError as e:
        say(f"a step failed: {e}")
    finally:
        _cancel(client, key, made, say)


def _cancel(client, key, made, say):
    """Cancel everything the check may have created, also an order whose reply was lost."""
    try:
        status, found = client.request("GET", "/v2/orders:by_client_order_id", params={"client_order_id": key})
        if status == 200 and found:
            made.append(found.get("id"))
    except br.BrokerError:
        pass
    for order_id in dict.fromkeys(i for i in made if i):
        try:
            status, _ = client.request("DELETE", f"/v2/orders/{order_id}")
        except br.BrokerError:
            status = None
        if status not in (200, 204, 422):  # 422: it is not open any more
            say("A test order could not be cancelled. Cancel it on the Alpaca paper page.")
    if made:
        say("The test order is cancelled. Look at the Alpaca paper page once to be sure.")
