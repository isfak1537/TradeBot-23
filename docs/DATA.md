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
| `state` | The paper book (`dse`), the real book (`dse:real`) and the paper book without news (`dse:nonews`) | bot | bot, server |
| `paper_days` | One row per counted day on fake money | bot | bot, server |
| `events` | Bonus shares of `dse` and `cse`, entered by the lead. Never deleted, only cancelled | bot (`run.py`) | bot, server |
| `event_arrivals` | "The bonus shares have arrived", per event and book, never changed | server, `run.py` | bot, server |
| `orders` | Fills in the books and the fills the client reported, with `ret`, the return of a sale after fees | bot | bot, server |
| `broker_orders` | Orders the bot sends to a broker itself, one per signal | bot (`core/executor.py`) | bot, server (read only, for the holdings) |
| `broker_blocks` | Why nothing is sent for a market: `unknown` and `mismatch` with the shares, `unreadable` with what failed | bot (`core/executor.py`) | bot only |
| `signals` | One row per order or low balance suggestion shown to the client | bot; server changes only `state`, `filled_qty`, `filled_price` | bot, server |
| `equity` | Value per market, book and date | bot | server, bot |
| `capital_limits` | Every capital limit, with its time and who set it. The newest row counts | server (`client`), `run.py limit` (`lead`) | bot, server |
| `confirmations` | Every answer of the client, in order, never changed | server (later, P5) | bot, server |
| `flags` | Stopped per market, the undo time, the signals the stop expired, the last resume | `run.py stop` and `resume`; server (later, P5) | bot, server |
| `news` | One row per news item. `symbol` is null for the whole market | bot | server, bot |
| `suggestions` | Claude's opinion on a signal or a held share, with links | bot | server, bot |
| `decisions` | Result, reason and news ids per signal | bot | server, bot |
| `messages` | Messages for the client, and every daily report | bot; server changes only `sent`, `tries` (P6) | server, bot |
| `devices` | Phones that get notifications. `removed_at` marks a dead one | server (later, P5 and P6) | server, bot |
| `revoked_tokens` | SHA-256 hashes of logged-out tokens, in lowercase hex, never a token | server (later) | server only |
| `safety` | Mode, checks and limits per market, as of the last run | bot | server, bot |
| `runs` | Each daily run with start, finish and result | bot | server, bot |

## Signals

- The id is `market-trade_date-SYMBOL-SIDE`, for example `dse-2026-12-29-GP-BUY`. A paper signal has `paper` after the
  market: `dse-paper-2026-12-29-GP-BUY`. The id is text; do not take it apart.
- A new order is never dropped because its id is taken. If the row with that id is `expired`, the new row gets `-2` at
  the end, then `-3` and so on, and the old row stays `expired`. If it is `waiting`, it is kept as it is. If the client
  answered it (`placed`, `filled` or `skipped`), it is not issued again.
- `trade_date` is the first trading day after `signal_date` on which the client can still act. Today counts only if the
  run is saved before the market opens; the news step comes first, so a run that passes the opening gives the next day. `trading_days` and `opens` are in `config/markets.json`. A closed day of `dse` or `cse` is never a trade date (see Closed days).
  In paper the date is only what the app shows: it changes no fill. For a market that trades round the clock
  (`round_the_clock`), today counts too, in UTC.
- Orders from the newest price date are saved as `waiting`, also when the bot runs late. Real-book signals from missed
  days are saved as `expired`. Paper signals from missed days were never shown and are not saved.
- When a newer price date is processed, older `waiting` rows are closed: paper rows become `filled` if the book filled
  them, else `expired`. Real rows become `expired`, because only the client's answer makes them `filled`. A row that
  the new run issues again with the same id stays `waiting`, with its earlier figures.
- A stop expires every `waiting` row of the market. Those orders never fill in the book and never come back, except by
  an undo within 30 seconds. What the client already placed or filled stays. A later run with a new price date may give
  a new order for the same share.
- A run also expires the `waiting` rows of the book it does not use.
- The daily run changes only rows that are still `waiting`, so it never overwrites an answer. The executor also changes
  the rows of its own orders (see Broker orders).
- If the bot does not run, rows stay `waiting`. Show the client when it last ran.
- `available` is the most the bot allows for the order. In paper, waiting buys share the cash in their order, and money
  from a sale that is not filled yet is not counted. So a paper low balance buy can still be filled.
- `needs_confirm` is true in `alert` and `live`, and in `paper` when the market has `paper_confirm`. It is always false
  for a market with a broker. `news_result` and `news_checked` come from the news step (see News).

## The client's answers

- What feeds the real book depends on the market, not on the mode (`docs/adr/0014`): without a broker always the
  client's answers, with a broker always the broker's fills.
- A book "waits for answers" when it is the real book of a market without a broker (`alert` and `live`), or its paper
  book with `paper_confirm`. There nothing fills by itself: holdings and
  cash change only from rows in state `filled`. `filled_qty` and `filled_price` are totals; the bot takes only what changed.
- The answer of a `waiting` row expires at the next price date. A later `filled` still counts. A `placed` buy without a
  result is not a holding, but its share gets no new buy signal and its money and place stay reserved.
- An answer that cannot be true (a sale of more than is held, a fraction of a share) is not taken in. The client gets one
  message.
- A buy that costs more than the cash is money the client added: `funded` rises by the rest, and so do the start value,
  the peak and the previous value. A correction that lowers the cost takes it out again.
- A corrected answer gives the book that would have had the right answer from the start. Past rows of `equity` stay as
  recorded, and a halted book stays halted until a resume. A larger total never lowers the peak, because it may be a
  later part of the same order.
- Each answer the bot took in has one row in `orders` with the key `sig:<signal id>`; a correction updates it.
- A `filled` row that the client turns to `skipped` ("I did not buy or sell") leaves the book as if the answer had never
  been given. Its `orders` row stays with `qty` 0 and no `ret`: it is not a trade. It is refused when the shares of that
  buy are already reported sold.
- Each answer keeps the fee it was first taken in with. A changed fee in the config never moves money already in a book.
- `run.py remind` reminds of `placed` orders without a result once on every trading day.
- `core/holdings.py` `view(cfg, records, book)` gives holdings and cash with the answers no run has taken in yet. It
  writes nothing. The server uses it (task P5).
- The book's state keeps `applied[signal id]` (shares taken in), and `log`, `base`, `taken` and `refused`, from which the
  holdings are worked out. Only the bot writes them.
- `run.py restart <market>`: after a gap too long for the daily run, the lead enters the shares the client really holds.
  Later changes to answers from before it do not reach the book.

## The paper book and `paper_confirm`

- Each switch of `paper_confirm` starts a new paper book with `start_cash` at the next paper run. Its waiting rows expire,
  and answers to the old book's signals do not reach it. Old signals, orders and equity rows stay.
- The new book's state holds `since`, the date it started, and `confirm` while the setting is on. Paper days before
  `since` no longer count. While `paper_confirm` is on, no day counts.
- When the state has `since`, `/v1/results` for paper uses only `equity` and `orders` rows from that date.
- `equity` holds one row per market, book and date. When a switch is followed by a run on a price date the old book had
  already recorded, the new book's row replaces that one day.

## Practice strategy (rehearsal)

Only for the rehearsal (task J1). `strategies/rehearsal.py` is not meant to earn money: it trades often, and the fees
alone make it lose over time.

- A market may name it as `rehearsal_strategy` in `config/markets.json`; `dse` and `cse` do. It runs only when the
  market's `mode` is `paper` and `paper_confirm` is true. Otherwise `strategy` runs, also when `alert` or `live` is
  requested and refused.
- Buy: the close is more than 1% above the day before, and that day closed lower than the one before it. Sell: none of
  the last 3 trading days gave that buy signal.
- Its reports start with `PRACTICE STRATEGY`. Its days never count as paper days, its backtest never passes, and the
  gate refuses it for `alert` and `live`, also when it is named as `strategy`.
- While it runs, `backtest` and `checks` use it too, so the Safety screen shows the backtest as not passed. The
  results screen still shows the backtest of `strategy`.
- Switching `paper_confirm` off starts a new paper book (see above): the practice holdings are not carried over.

## Closed days (`dse`, `cse`)

- `config/holidays.json` lists the closed days per market and year, one `"YYYY-MM-DD": "why"` line each, with the source.
  The lead may edit it by hand. A date marked `(moon)` can change. Weekends need no line. `us` uses the broker's
  calendar and `binance` never closes; neither reads the file.
- A closed day is never a trade date, and `remind` and `watchdog` write nothing on it.
- When the file has no list for the year of the next trade date, the daily report says so and weekdays are used.
  An empty list counts as a list.
- A missing or broken file, or a wrong date, stops `daily`, `remind` and `watchdog` of these two markets with a
  message. The daily run saves no book and no signal; it records the failed run as any other.

## Bonus shares (`dse`, `cse`)

Task L11, decision [0015](adr/0015-bonus-shares-are-stored-events.md). The books, the daily run and the backtest use
the stored events. There is no command yet to enter them.

- An event says: market, share, ratio, the first trading day at the new price, the credit date (may be empty) and the
  link to the DSE news. It is entered after the BSEC consent. Rights issues, splits and cash dividends are refused.
- `config/events.json` lists the events of the shares we watch, with the percent as the DSE news writes it. No run reads
  it: it is the list to load into the database, the same on every machine.
- Fractions of a bonus share are left out of the book. The company sells them and pays cash, which the book does not count.
- Earlier prices are adjusted in memory only, for signals and backtests. The files in the price cache never change, and
  orders, fills and price limits use the real prices.
- In `event_arrivals`, `qty` is the total that has arrived for that event in that book. The same report twice changes
  nothing.
- An event counts from the first day on which the share has a price, on or after `first_day`. Before that it changes no
  price, signal, value or report.
- The bonus shares are all shares owned before `first_day`, earlier bonus shares included, times the ratio. They count
  in the value and in the limits at once, the total cost stays, and they cannot be sold until they arrive. A position
  shows them as `coming`; `qty` is what can be sold. The state also holds `reached` and `bonus` per event.
- They arrive in the paper book (and the backtest) on the credit date; without one they stay on the way. In the real
  book and in a `paper_confirm` book they arrive only by a row in `event_arrivals`.
- On the first day the book divides its last close by 1 + ratio for that day's price limit; the day's close replaces it.
- An answer is refused when it would leave the book owing shares: when the entitlement it makes smaller is already sold.
  A reload of a saved book and a cancelled event never stop a run for this; the event stays.
- A smaller entitlement, after a corrected answer, takes from that event's own shares only: first those on the way.
- An event entered late still counts for the shares held before `first_day`. A sale already made stays made.
- For a share with an event, a book with answers works out the average cost and the return of a sale with the fills in
  date order. So a sale dated before `first_day` is measured from the cost without the bonus, however late it is
  reported. Average cost is only close in these cases: shares taken over from a restart or an older state have one
  price and date for all of them; a late answer that sells shares bought after its date keeps the figures of the order
  in which the answers came; and a paper book that reaches an event late does not rewrite a sale it has made, and
  gives shares it no longer holds the last close as their cost.
- Cancelling takes out the shares that are still on the way, and arrived shares that are all still held. Once some were
  sold, they stay.

## Crypto (`binance`)

- Prices are daily candles from Binance's public market data host, `https://data-api.binance.vision`. It needs no account
  and no key. The code has no account address, order path or key. The money is fake and stays in our own book.
- Coins are quoted in USDT; 1 USDT is counted as 1 USD.
- The candidate coins are `symbols` in `config/markets.json`. The backtest chooses the universe from them by traded
  value. The list was written in 2026 and holds coins that survived, so a backtest over earlier years looks better than
  it should.
- A day is a UTC day, and coins trade every day. A candle counts only when its close time is past. A paper day counts
  when the newest price date is yesterday in UTC.
- A quantity has up to 6 decimals (`qty_decimals`) and is only ever rounded down. Above about a thousand million a
  float cannot hold all six. A buy under 10 USD (`min_order`) is not
  made.
- **A small error in favour of the fake result:** the daily run comes some minutes after the UTC day has started, but the
  simulated fill uses the opening price of that day. Nobody could have placed an order at that price any more.
- There is no `alert` and no `live` for this market.

## News

- `run.py daily` asks Claude after a dry run of the book and before the transaction that saves it. Without
  `ANTHROPIC_API_KEY`, or for a market without sites in `config/news.json`, no call is made and nothing counts as
  checked.
- A buy that was not checked is `warn` in paper. In `alert` and `live` it is the market's `news_unchecked` value, and
  `block` while that is not set. Severe bad news of the last 7 days blocks, also when today's check failed.
- A blocked buy keeps its row in state `waiting` and leaves the book. It is not reminded and never sent to a broker.
  With a broker, a buy that is already open there is cancelled by the next `run.py execute`.
- A saved news item is never made milder by reading the same link again. News of the whole market never blocks.
- `decisions.news_ids` holds the news of the share and of the whole market.
- A `waiting` row that a later run keeps takes a new result only when it is stricter. A row that is `block` never has a
  pending buy in the book.
- A suggestion is dropped when it holds a number, a word for money, a forecast, a promise, an order to buy or sell, or a
  number written as a word. The word list is in `core/news.py`. A word list cannot catch everything, so the app must
  always label a suggestion as Claude's opinion that can be wrong.
- `run.py news <market>` checks waiting buys and held shares again. A result only gets stricter. Without a broker a
  `placed` row is not changed (severe news gives a warning message), and in paper a buy is not changed once its market
  has opened (the time is read when the result is saved, after the news step). With a broker a `placed` buy is blocked like a waiting one, so that it is cancelled.
- The book `<market>:nonews` is the paper book without news. It sends nothing. It fills `equity.without_news`; in the
  real book both columns hold the same value. It starts as a copy of the paper book whenever the two are not at the same
  date. No news checked means equal curves, which says nothing about whether news helps. While `paper_confirm` is on it
  does not run, and both columns hold the same value.

## Stop and resume

`run.py` and the server must use the same calls in `core/records.py`: `stop`, `resume` and `halted`.

- Stop sells nothing. While stopped a run gives no buy and no sell signal, and still values the book. A day with Stop
  on is not a paper day.
- `flags.resumed_at` is the last resume that was not an undo. Each book keeps the value it has acted on in its state
  (`seen_resume`); a new value tells the next run to drop the orders of before the stop.
- A resume of a halted book takes effect at the next run with new prices: the loss limit is measured from the value
  before that date. `halted` in the API is `records.halted(market)`, not the `halted` field of the state.
- A run that starts while a stop can still be undone waits until it cannot. A stop pressed during a run waits until the
  run is saved and then expires its rows.
- `state.pending` can still hold an order that a stop expired, until the next run. Take `sell_signal` and waiting orders
  from `signals`.

## Broker orders

Only for a market whose plug-in has `has_broker`. DSE, CSE and binance have none. It never depends on whether a key is
there. Such a market can name its time zone as `zone` in `config/markets.json` (with summer time); every day and hour of
the market is then read in that zone.

- `run.py execute <market>` sends the orders of the trade date, and only in the first 60 minutes after the open. Nothing
  is queued overnight. The time is read again right before every send, so a wait for the market lock or for a Stop, or
  a slow answer of the broker, cannot carry an order past the hour. At other times it only asks about open orders and cancels. When the market is closed and nothing is
  open, it prints nothing and calls nothing.
- `day` limit orders. Buy: last close +1%. Sell: last close -3%. Sell because of the loss limit: last close -10%. Rounded
  down to the cent (to 0.0001 under 1 USD). A buy is sized with its limit price.
- `client_order_id` is the signal id. The order is saved and committed before it is sent, and the row becomes `placed`
  then, so no run and no Stop expires an order that may be at the broker.
- The broker's word decides the row: still open is `placed`; ended with anything filled is `filled`; ended with nothing
  filled is `rejected` or `expired`. `filled_qty` and `filled_price` are the total so far and its average. The server
  must not change a row with `needs_confirm` false.
- Stop cancels open buys and sells after the 30 seconds. The loss limit and severe news cancel open buys; sells stay.
  `run.py stop` cancels right away; a stop from the app waits for the next `execute`.
- The executor never changes a book. The daily run first asks the status of open orders (it sends nothing), then the book
  takes what has filled, part fills and later larger totals included. There is no simulated fill, and `paper_confirm` is
  refused. There is no book without news. The book's state holds `broker`, `selling` (sell signals not yet done: they are
  given again until the shares are sold, unless Stop silenced them) and the keys of an answer book.
- Positions expected at the broker are those of the book plus the fills the book has not taken in: `filled_qty` minus
  `applied[signal id]` in the book's state.

When the broker cannot be read, or differs (messages hold no amounts and are written once while the reason lasts):

| Case | What happens |
| --- | --- |
| Not connected | Nothing is done |
| Not readable | Nothing is sent; open orders may still fill. The daily run changes nothing |
| A cancel fails during Stop | A message; tried again at the next `execute` |
| Shares differ | Nothing is sent, sells neither. The daily run changes nothing and reports both quantities |
| Cash differs | The report shows both figures |

A paper day counts only when the broker was read, matched the book and the state of every order is known.

`run.py repair <market>` is for the lead, after a split or a difference, for the paper book only. It shows both
quantities; for each share the lead types `split` (the total cost stays) or `trade` (missing shares count as sold and
extra shares as bought at the newest close, with the book's cash). It is refused while an order is open or the cash is not
enough. The peak never goes down and a halted book stays halted. It saves only after `yes`, expires the waiting rows and
sends nothing to the broker. Fills that no daily run had taken yet go into the book and into `orders`, as a daily run
records them. A fill that the book cannot take is shown with its reason before the `yes`; the message a daily run writes
for it is saved with the repair, unless a daily run has written it already. Each `trade` adds a row to `orders` with the key `sig:repair:...`.

`execute`, `daily`, `news` and `repair` of one market never change a book or an order at the same time (a session advisory
lock). `daily` and `news` wait for it; `execute` and `repair` give up.

## US shares (`us`)

- `plugins/global_stocks.py`: the list of 60 shares is in `config/markets.json`; the backtest picks 30 by traded value.
  The list was written today, so it favours what survived and the backtest looks better than it should.
- Prices: `https://data.alpaca.markets/v2/stocks/bars`, all US exchanges (`feed=sip`), adjusted for splits and dividends,
  finished days only, all pages. When Alpaca refuses them the run stops and says to tell the lead. Never another feed.
- The calendar `/v2/calendar` gives the trading days and hours, read as New York time. The last finished day is the newest
  one whose close is 15 minutes past; it is the price date that counts as a paper day.
- Orders: `plugins/alpaca_paper.py`, only `https://paper-api.alpaca.markets`. Whole shares, `day` limit orders. A
  `client_order_id` is looked up before every send. Before the first order of a run `no_shorting` is set true and
  `max_margin_multiplier` "1", or nothing is sent. Cash is the smaller of `cash` and `non_marginable_buying_power`.
- A 403 or 422 answer to an order that then does not exist makes it `rejected`. A lookup answered 404 means not found;
  anything else is not known. `done_for_day` is open. After 429 the call waits and tries again.
- Keys: `ALPACA_PAPER_KEY_ID` and `ALPACA_PAPER_SECRET`, from the environment. Without both the market is not connected.
- Alpaca paper pays no dividends and charges no regulatory fees; the daily report says so.
- One paper account belongs to one database: order ids repeat when a database starts again.
- `run.py broker-check us` is for the human, once, before `us` is turned on.

## Messages and runs

- Kinds: `new_order`, `order_filled`, `answer_due`, `loss_limit`, `run_failed`, `warning` (the real book holds shares
  that the run does not watch) and `report`.
- Only `report` holds amounts and it is never sent to a phone. The others are in Bangla without amounts.
- A run writes its messages in the same transaction as its books. A failed run is recorded in a transaction of its own,
  with the kind of error only, never its text.
- A `runs` row without `finished` is still running, or did not end well.
- `runs.command` is `daily` or `news`. `last_run` in `/v1/home` comes only from the newest `daily` row, because a news
  check brings no new prices.

## Schedule, watchdog and backup

`deploy/crontab` starts everything, in Dhaka time; the server's time zone must be Asia/Dhaka. `binance` runs every day:
`daily` at 06:10 and the watchdog at 06:40, after the UTC day has ended at 06:00 in Dhaka.

- Only one `run.py daily` of a market runs at a time (a session advisory lock). A second one prints that a run is
  already going, changes nothing, writes no `runs` row and no message, and ends without an error.
- `run.py watchdog <market>`: on a trading day in the market's time zone (the UTC day for `binance`), when no `daily` run with `ok` finished today,
  it writes one `run_failed` message, at most one per market and day. A `news` run does not count. A daily run that is
  still going at 15:30 has not finished, so it is reported too. Nothing when the market is `off`.
- `run.py backup` dumps the schema `tradebot` into `backups/` (custom format, mode 600), restores it into the check
  database and compares the row count of every table with counts from the same snapshot. Only then is the file given its
  name `tradebot-<date>-<time>-<microseconds>.dump`, and only then are older backups deleted: the newest 14 with that
  kind of name stay, and no other file is ever touched.
- It reads two addresses. `BACKUP_DATABASE_URL` is the database to back up, as `tradebot_owner`, which can read every
  table. `BACKUP_CHECK_DATABASE_URL` is the check database, which must be named exactly `tradebot_restore_check`; every
  other name is refused. Only its schema `tradebot` is dropped and restored. Neither address is printed.
- A failed backup writes one `run_failed` message ("Backup হয়নি। দলনেতাকে জানান।") with `DATABASE_URL`, under the
  first market of `config/markets.json`, and ends with an error. When the database is gone, it only prints that.
- The backups are on the same machine as the database. A copy elsewhere is not made.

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
