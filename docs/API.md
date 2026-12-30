# TradeBot-23 API

The app and the server both follow this file. Only the team lead approves a change here, and tells the partner about it.

## Rules

- Every path starts with `/v1`, except `/health`.
- Every path except `/v1/login` and `/health` needs the header `Authorization: Bearer <token>`.
- Dates are `YYYY-MM-DD`. Times are ISO 8601 with an offset, for example `2026-12-28T15:02:00+06:00`.
- Money and prices are numbers in the market's `currency`. Quantities are whole numbers for shares.
  Crypto quantities may have up to 6 decimals. `us` and `binance` use USD.
- Markets: `dse`, `cse`, `binance`, `us`. Modes: `off`, `paper`, `alert`, `live`.
- All example values below are made up.

The API must never let the app switch a market to `live`, change a loss limit, or read or write any API key.
The capital limit is not a loss limit. The client may change it, with the password.

## Errors

Every error uses the same shape:

```json
{"error": {"code": "not_found", "message": "Order not found"}}
```

| Status | Code | When |
| --- | --- | --- |
| 401 | `unauthorized` | Token missing, wrong or expired |
| 404 | `not_found` | No such item |
| 409 | `not_allowed` | The order or market state does not allow it |
| 422 | `invalid` | A field is missing or wrong |
| 429 | `too_many_attempts` | Too many failed logins |

## Order states

| State | Meaning |
| --- | --- |
| `waiting` | Shown in the app, no answer yet |
| `placed` | Client placed it at the broker, not filled yet |
| `filled` | Client gave the real quantity and price, full or partial |
| `skipped` | Client did not place it |
| `rejected` | The broker refused it. Only for markets where the bot sends the order |
| `expired` | The trading day ended with no answer. The bot treats it as not bought or sold |

Only `filled` changes the holdings. A client who forgot to answer can still send `filled` for a `skipped` or `expired` order.

## Paths

### GET /health

No login. Returns no private data.

```json
{"ok": true, "time": "2026-12-28T15:02:00+06:00"}
```

### POST /v1/login

```json
{"username": "client", "password": "example-only"}
```

```json
{"token": "example-token", "expires_at": "2026-12-28T23:00:00+06:00"}
```

### POST /v1/logout

Needs the token. It cancels only the token that sent the request: a login on another phone keeps working. After this, the same token gets 401 on every path. A new login gives a new token.

The body is optional. Without it, only the token is cancelled.

```json
{"installation_id": "example-id"}
```

With an `installation_id` (1 to 256 characters), that phone also gets no more notifications. The server removes the phone and cancels the token in one step: both happen, or neither. Other phones keep their notifications. An unknown id changes nothing and gets the same answer. The id is never logged. `POST /v1/devices` turns notifications on again.

Only Logout stops notifications. A login that runs out after its 8 hours does not.

A phone without internet cannot tell the server. The app then says so, keeps the old token in secure storage only for this, and sends the logout again when it is next opened or comes back to the front. It removes that token when the server has answered, or when the token has expired.

Only a 200 means that the phone was removed. If the logout gets 401 (an expired token), or a kept logout expires before it could be sent, the phone may still get notifications. The app then tells the client to log in again and press Logout once more. The server never accepts an expired token. If the client logs in again first, the old token is cancelled without the `installation_id`.

```json
{"logged_out": true}
```

### GET /v1/home

`last_run.ok` is `false` when the bot failed. The app must show `last_run.finished_at` so old data never looks new.

```json
{
  "markets": [
    {
      "market": "dse",
      "currency": "BDT",
      "mode": "paper",
      "stopped": false,
      "halted": false,
      "prices_date": "2026-12-28",
      "value": 100450.0,
      "cash": 80250.0,
      "change_pct": 0.45,
      "orders_waiting": 1,
      "last_run": {"ok": true, "finished_at": "2026-12-28T15:02:00+06:00", "message": ""}
    }
  ]
}
```

`orders_waiting` does not count orders with `low_balance`.
`stopped` means the client pressed Stop. `halted` means the bot stopped itself at its 20% loss limit.

### GET /v1/orders

Optional filters: `market`, `date`, `state`.

```json
{
  "orders": [
    {
      "id": "dse-2026-12-29-GP-BUY",
      "market": "dse",
      "currency": "BDT",
      "trade_date": "2026-12-29",
      "symbol": "GP",
      "side": "BUY",
      "suggested_qty": 30,
      "last_close": 330.0,
      "low_balance": false,
      "available": 10000.0,
      "one_share_cost": 331.32,
      "state": "waiting",
      "filled_qty": 0,
      "filled_price": null,
      "news_result": "warn",
      "needs_confirm": true
    }
  ]
}
```

`news_result` is `buy`, `warn`, `block` or `sell`. A `block` order is listed for information only and cannot be placed; a client who bought anyway can still report it `filled`.
`needs_confirm` is `false` when the bot fills or sends the order itself. The app then shows no confirm button.
`available` is the most the bot allows for this order. `one_share_cost` is one share at `last_close` with the fee. Both are `null` for a sell.
For `binance`, `one_share_cost` is the minimum order (10 USD) with the fee, and `low_balance` means that `available` does not
cover it.
`low_balance` is `true` for a buy signal when `available` does not cover one share. `suggested_qty` is then 0, and the bot does not
count the order as bought. The app shows the label "Low balance" with both amounts. A client who adds money and buys anyway can
still confirm it when `needs_confirm` is `true`, so that the bot follows the share and gives its sell signal later. A sell never has `low_balance`.
`trade_date` is the planned next trading day. On a holiday the order stays open until the next real trading day ends.
A market in `paper` mode uses fake money, and the app must say so on every screen that shows an order or an amount.

### GET /v1/orders/{id}

Same fields as above, plus the reason and the news behind it.

```json
{
  "id": "dse-2026-12-29-GP-BUY",
  "market": "dse",
  "currency": "BDT",
  "trade_date": "2026-12-29",
  "symbol": "GP",
  "side": "BUY",
  "suggested_qty": 30,
  "last_close": 330.0,
  "low_balance": false,
  "available": 10000.0,
  "one_share_cost": 331.32,
  "state": "waiting",
  "filled_qty": 0,
  "filled_price": null,
  "news_result": "warn",
  "needs_confirm": true,
  "reason": "20-day average crossed above 50-day",
  "news_reason": "Example headline",
  "news_checked": true,
  "news": [
    {
      "headline": "Example headline",
      "event": "earnings",
      "direction": "bad",
      "url": "https://example.com/news/1",
      "published": "2026-12-27"
    }
  ],
  "claude_suggestion": {
    "stance": "caution",
    "text": "Example text",
    "urls": ["https://example.com/news/1"]
  }
}
```

`claude_suggestion` is `null` when Claude had nothing to say or could not be reached. `stance` is `caution`, `neutral` or `favourable`.
It is an opinion for the client only. It never changes `news_result`. The app must label it as Claude's opinion that can be wrong.

### POST /v1/orders/{id}/confirm

Client placed the order, not filled yet:

```json
{"state": "placed"}
```

Client bought or sold:

```json
{"state": "filled", "qty": 30, "price": 331.5}
```

`qty` is the total filled so far and `price` is its average price. A new call replaces the earlier values and never adds to them, so sending the same call twice is safe. Returns the full order. Returns 409 for `placed` on a `block` order and when `needs_confirm` is `false`.

### POST /v1/orders/{id}/skip

```json
{"reason": "Price moved too much"}
```

Returns the full order. On a `filled` order it means "I did not buy or sell": the state becomes `skipped`, `filled_qty` is 0 and
`filled_price` is `null`. The bot then takes the earlier answer out of its books, unless shares of that buy are already reported
sold; the client then gets a message. A later `filled` counts again. Returns 409 when `needs_confirm` is `false`.

### POST /v1/stop

`market` is one market or `all`.

```json
{"market": "dse"}
```

```json
{"market": "dse", "stopped": true, "undo_until": "2026-12-28T20:14:30+06:00"}
```

Stop silences the bot: no new buy signal and no new sell signal. Orders in state `waiting` become `expired`.
Nothing is sold, and the client looks after the shares held. The app must say so before and after.

### POST /v1/resume

```json
{"market": "dse", "password": "example-only"}
```

```json
{"market": "dse", "stopped": false, "halted": false}
```

- Works for `stopped` and for `halted`. A wrong password gives 401 and counts as a failed login.
- Before `undo_until`, `password` is not needed and the expired orders come back as `waiting`. This works for `stopped` only.
- After a resume from `halted`, the 20% loss limit is measured from the value on that day.

### GET /v1/safety?market=dse

Read only.

```json
{
  "market": "dse",
  "currency": "BDT",
  "mode": "paper",
  "requested_mode": "paper",
  "max_capital": 5000.0,
  "capital_used": 0.0,
  "daily_loss_limit_pct": 5.0,
  "total_loss_limit_pct": 20.0,
  "stop_value": 82675.0,
  "paper_days": 6,
  "paper_days_required": 20,
  "checks": [
    {"id": "backtest", "ok": false},
    {"id": "paper_run", "ok": false},
    {"id": "client_approval", "ok": false},
    {"id": "legal_opinion", "ok": false},
    {"id": "order_route", "ok": false},
    {"id": "limits_armed", "ok": true}
  ],
  "checked_at": "2026-12-28T15:02:00+06:00"
}
```

`mode` is what the bot really runs in and `requested_mode` is what the lead asked for. They differ when a check fails.
`max_capital` is `null` until the client sets it. `capital_used` is what the open shares cost, with the fee.
Below `stop_value` the bot stops itself. `checked_at` is the time of the bot run that made the checks. Before the first run,
`stop_value` and `checked_at` are `null` and every check is `false`. The app writes the Bangla text for each `id`.

### POST /v1/capital-limit

The most money the client lets the bot use in one market, in that market's currency.

```json
{"market": "dse", "max_capital": 5000, "password": "example-only"}
```

```json
{"market": "dse", "currency": "BDT", "max_capital": 5000.0, "changed_at": "2026-12-28T20:14:00+06:00"}
```

- A wrong password gives 401 and counts as a failed login. An amount of 0 or less, or one that is not a number, gives 422.
- The next bot run uses the new limit. Orders already shown keep their size.
- A lower limit sells nothing. It only stops new buys until there is room again.
- It is used in `alert` and `live`. It never changes the mode and does not count as the client's approval.
- Every change is kept with its time.

### GET /v1/positions

Optional filter: `market`.

```json
{
  "positions": [
    {
      "market": "dse",
      "currency": "BDT",
      "symbol": "GP",
      "qty": 30,
      "avg_price": 331.5,
      "last_close": 335.0,
      "bought_on": "2026-12-29",
      "profit": 105.0,
      "sell_signal": false
    }
  ]
}
```

`profit` is before fees.

### GET /v1/news

Optional filters: `market`, `symbol`.

```json
{
  "news": [
    {
      "market": "dse",
      "symbol": "GP",
      "headline": "Example headline",
      "event": "earnings",
      "direction": "bad",
      "url": "https://example.com/news/1",
      "published": "2026-12-27",
      "checked_at": "2026-12-28T15:01:00+06:00"
    }
  ]
}
```

`event`: `trading_halt`, `z_category`, `regulator_action`, `audit_problem`, `default_or_fraud`, `earnings`, `dividend`,
`ownership_change`, `price_sensitive`, `policy_or_economy`, `market_move`, `other`.
`direction`: `good`, `bad`, `neutral`.
`symbol` is `null` for news about the whole market.

### GET /v1/results?market=dse

```json
{
  "market": "dse",
  "currency": "BDT",
  "mode": "paper",
  "start_value": 100000.0,
  "value": 100450.0,
  "change_pct": 0.45,
  "trades": 4,
  "wins": 1,
  "max_drawdown_pct": -1.2,
  "paper_days": 6,
  "paper_days_required": 20,
  "backtest_passed": false,
  "curve": [
    {"date": "2026-12-27", "with_news": 100200.0, "without_news": 100150.0},
    {"date": "2026-12-28", "with_news": 100450.0, "without_news": 100300.0}
  ]
}
```

### POST /v1/devices

Registers a phone for notifications. `installation_id` comes from Firebase.

```json
{"installation_id": "example-id", "platform": "android"}
```

```json
{"registered": true}
```
