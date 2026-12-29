# Data

Everything is in the PostgreSQL schema `tradebot`. The tables are made by the files in `core/migrations/`, and SQL
lives only there and in `core/records.py`. Money, prices and quantities are `numeric`, times are `timestamptz`.

The **bot** is `run.py`, as the user `tradebot_bot`. The **server** is the API for the app, as `tradebot_server`.
The app reads and writes only through the server. Nobody may delete a row.

A table marked "later" exists with its rights but has no writer yet. The task in brackets adds it.

## Tables

| Table | Holds | Written by | Read by |
| --- | --- | --- | --- |
| `reports` | Backtest reports | bot | bot, server |
| `state` | The paper book (`dse`) and the real book (`dse:real`) | bot | bot, server |
| `paper_days` | One row per counted day on fake money | bot | bot, server |
| `orders` | Fills in the books, with `ret`, the return of a sale after fees | bot | bot, server |
| `signals` | One row per order or low balance suggestion shown to the client | bot; server changes only `state`, `filled_qty`, `filled_price` | bot, server |
| `equity` | Value per market, book and date | bot | server, bot |
| `capital_limits` | Every capital limit, with its time and who set it. The newest row counts | server (`client`), `run.py limit` (`lead`) | bot, server |
| `confirmations` | Every answer of the client, in order, never changed | server (later, P5) | bot, server |
| `flags` | Stopped per market, the undo time, the signals the stop expired, the last resume | server (later, P5); bot (later, L5: `run.py stop` and `resume`) | bot, server |
| `news` | One row per news item. `symbol` is null for the whole market | bot (later, L7) | server, bot |
| `suggestions` | Claude's opinion on a signal or a held share, with links | bot (later, L7) | server, bot |
| `decisions` | Result, reason and news ids per signal | bot (later, L7) | server, bot |
| `messages` | Notifications waiting to be sent | bot (later, L5); server changes only `sent`, `tries` (P6) | server, bot |
| `devices` | Phones that get notifications. `removed_at` marks a dead one | server (later, P5 and P6) | server, bot |
| `revoked_tokens` | SHA-256 hashes of logged-out tokens, in lowercase hex, never a token | server (later) | server only |
| `safety` | Mode, checks and limits per market, as of the last run | bot (later, L5) | server, bot |
| `runs` | Each command with start, finish and result | bot (later, L5) | server, bot |

## Signals

- The id is `market-trade_date-SYMBOL-SIDE`, for example `dse-2026-12-29-GP-BUY`. A paper signal has `paper` after the
  market: `dse-paper-2026-12-29-GP-BUY`. The id is text; do not take it apart.
- `trade_date` is the first trading day after `signal_date` on which the client can still act. Today counts only if the
  run started before the market opened. `trading_days` and `opens` are in `config/markets.json`. Holidays are unknown.
  In paper the date is only what the app shows: it changes no fill.
- Orders from the newest price date are saved as `waiting`, also when the bot runs late. Real-book signals from missed
  days are saved as `expired`. Paper signals from missed days were never shown and are not saved.
- When a newer price date is processed, older `waiting` rows are closed: paper rows become `filled` if the book filled
  them, else `expired`. Real rows become `expired`, because only the client's answer makes them `filled`. A row that
  the new run issues again with the same id stays `waiting`, with its earlier figures.
- A run also expires the `waiting` rows of the book it does not use.
- The bot changes only rows that are still `waiting`, so it never overwrites an answer.
- If the bot does not run, rows stay `waiting`. Show the client when it last ran.
- Until task L8 the real book still assumes that an unanswered order was filled.
- `available` is the most the bot allows for the order. In paper, waiting buys share the cash in their order, and money
  from a sale that is not filled yet is not counted. So a paper low balance buy can still be filled.
- `needs_confirm` is true only in `alert`. Until task L7, `news_result` is `buy` or `sell` and `news_checked` is false.

## Where the fields of docs/API.md come from

| API | Source |
| --- | --- |
| `/v1/orders`, `/v1/orders/{id}` | `signals`; `news` through `decisions.news_ids`; `suggestions`. Latest skip reason in `confirmations` |
| `/v1/home` | `safety` (mode, currency), `flags` (stopped), `state` (halted), `equity` (value, cash, change, prices date), `signals` (orders waiting), `runs` (last run) |
| `/v1/safety`, `/v1/capital-limit` | `safety`, and `capital_limits` for `max_capital` and `changed_at` |
| `/v1/positions` | `state`: positions, last close and waiting sells |
| `/v1/news` | `news` |
| `/v1/results` | `equity` (start value, value, curve, drawdown), `orders.ret` (trades, wins), `safety` (paper days, backtest) |
| `/v1/stop`, `/v1/resume` | `flags` |
| `/v1/devices` | `devices` |
