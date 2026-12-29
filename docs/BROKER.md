# Connecting a broker

`core/broker.py` says what a broker must do, `core/executor.py` sends the orders (`run.py execute`). Only a broker
marked `is_paper` is used, in every mode. No real broker is written yet. DSE and
CSE have no broker API, so the client places those orders (`docs/adr/0005`).

## What to ask a broker for

Get each answer in the broker's own current documentation or in writing. Do not guess.

| Ask | Why |
| --- | --- |
| A test account with fake money that behaves like the real one | Nothing is built without it |
| Send a limit order with our own order id | The id is how one signal never becomes two orders |
| Refuse a second order with the same id | After a lost reply the bot may send the same order again |
| Read the status of an order by our id, also days later | It must tell "not known" apart from "cannot tell now" |
| Every state an order can have, part-fills with total quantity and average price | They are mapped onto the states below |
| Cancel an order | Stop uses it. Ask what happens to a fill that is already on the way |
| Read the positions and the cash that can be spent without borrowing | Checked before anything is sent |
| Limits: smallest order, price steps, fractions of a share, orders per day, requests per minute | Sizing and pacing |
| Rules for the address the requests come from (IP rule) | The server has one fixed address |
| Which rights a key can have | Trade and read only. **Never withdrawal or transfer** |
| Whether the account can borrow or sell short, and how to switch it off | The bot does neither |

Also ask what it costs, when the market takes orders, how long an order stays open, and whether a program may send orders
at all under the exchange's and regulator's rules.

## The interface

| Method | Returns |
| --- | --- |
| `place_order(client_order_id, symbol, side, qty, limit_price)` | `OrderStatus`. A known id never creates a second order |
| `order_status(client_order_id)` | `OrderStatus`, or `None` when the broker does not know the order |
| `cancel_order(client_order_id)` | `OrderStatus` after the request, or `None` |
| `positions()` | `{symbol: shares}` |
| `cash()` | Money that can be spent without borrowing |

`OrderStatus` states are `open`, `partially_filled`, `filled`, `cancelled`, `rejected` and `expired`. `filled_qty` is the
total so far and `avg_price` its average. A request that is still being cancelled is `open`. Any failure raises
`BrokerError`. A state the adapter does not know also raises it: never turn it into a guess.

`None` means the broker is sure that it has no such order. If it only cannot answer, raise.

## Alpaca paper

`plugins/alpaca_paper.py`, for US shares (`docs/adr/0010`). `python run.py broker-check us` checks with real keys what
the documentation did not say: whether older prices of all exchanges may be read, what an unknown id answers, and whether
a repeated `client_order_id` is refused while the first order is open and after it has ended.

## Adding an adapter

1. Read the broker's current official documentation.
2. Write `plugins/<broker>.py` with a class that follows `Broker`. Set `is_paper = True` only for a fake-money account,
   and allow only that account's address in the code. Never write code that can reach a real-money account.
3. Return it from the market plug-in's `broker()`. Without that the market keeps `NotConnected`.
4. Keys come from the environment. Put only their empty names in `.env.example`.
5. Test with invented fixture data and no network: every state, a part-fill, a lost reply, a repeated id, an unknown id, a
   refused cancel.
6. Leave `live_ready()` false. `live` needs a separate decision of the team lead, and every check in `core/gate.py`.
