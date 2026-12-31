# Agent tasks: infrastructure phase

How to use: tell your agent `Read AGENTS.md, then do task L1 from docs/AGENT_TASKS.md`.
One task per session. The human reads the plan before the code and the diff before the pull request.

`L` tasks belong to the team lead (bot). `P` tasks belong to the partner (server and app).

| Task | What | Needs first | Human must provide |
| --- | --- | --- | --- |
| L1 | Client's capital limit | - | - |
| L2 | Separate books | L1 | - |
| L3 | Missed days | L2 | - |
| L4 | PostgreSQL and its tables | L3 | PostgreSQL 18 on the Mac |
| L5 | Stop flag and message outbox | L4 | - |
| L6 | Broker place holder and fake broker | L4 | - |
| L7 | Claude news, suggestion and decision rule | L5 | Claude API key |
| L8 | Client's answer changes the holdings | L5, L7 | - |
| L9 | Global stocks on Alpaca paper, crypto prices from Binance | L6 | Free Alpaca paper account and its key |
| L10 | Schedule, watchdog, backup | L8 | - |
| L11 | Bonus shares, rights and splits on DSE and CSE | - | Open: find out what the price source does |
| P1 | Server, login, fake data | - | - |
| P2 | Confirm, skip, stop on fake data | P1 | - |
| P3 | App: first six screens | P2 | Flutter installed |
| P4 | App: other screens | P3 | - |
| P5 | Server on the real database | P2, L5 | PostgreSQL 18 on the Windows PC |
| P6 | Push notifications | P4, P5 | Firebase project |
| P7 | Server machine | P5, L10 | VPS and domain |
| J1 | Rehearsal, both of us | all | 5 trading days |

L and P tasks run side by side until P5.

---

## L1. Client's capital limit

Branch `fix/capital-limit`. Files: `core/book.py`, `core/daily.py`, tests.

Problem: `core/gate.py` only checks that `max_capital` is above 0. The bot still sizes orders from `start_cash`.

Build:

- In `alert` and `live`, money put into open holdings plus a new buy never goes above `max_capital`, and the size of one order is `slot` times the smaller of book value and `max_capital`.
- If the client lowers the limit while shares are held, there is no new buy and no forced sell.
- A buy signal with too little room for one share is not hidden and not bought. The report lists it under "Suggested, low balance" with the cost of one share and the amount available. It is not a pending order and changes nothing in the book.
- The daily loss limit, the 20% loss limit and `max_positions` still give no suggestion at all.
- `paper` and backtest behave exactly as before.

Done when: tests cover a share that costs more than one order, a limit of 5,000 with `start_cash` 100,000, and a limit lowered while shares are held. The existing tests pass unchanged.

## L2. Separate books

Branch `feat/separate-books`. Files: `core/daily.py`, `core/records.py`, tests.

Problem: state is saved per market only, so fake holdings from `paper` would carry into `alert` or `live`.

Build:

- Keep two books per market: one paper book and one real book. `alert` and `live` share the real book, because the shares and the money are real in both. Old rows become `paper` and stay readable.
- A new real book starts with cash equal to the client's `max_capital` and no holdings.
- The book also saves `funded`, the total money the client gave it. It starts at `max_capital`. When the limit later rises above `funded`, the difference is added to cash, `funded`, the peak and the previous value, so it counts neither as profit nor as loss. A lower limit changes none of them, and raising it back to the old amount adds nothing.
- The `paper` book stays when a market moves to `alert` or `live`.
- L4 moves storage to PostgreSQL, so keep the SQL change small.

Done when: tests prove that paper holdings never appear in alert, an old database still opens with its paper state, and a limit that goes 5,000, 3,000, 5,000, 8,000 adds 3,000 once.

## L3. Missed days

Branch `fix/missed-days`. Files: `core/daily.py`, tests.

Problem: after days offline, `daily.run` handles only the newest price date and skips the dates between.

Build:

- Process every unhandled price date in order, oldest first. With no saved state, start at the newest date only.
- Run the data check for each date. A date that fails is reported and skipped.
- The paper book catches up fully: the same cash, holdings and pending orders as daily runs.
- The real book never fills an order the client did not receive. An order sent before the pause still fills. Buy and sell signals from missed days are listed with their date as "not sent to you", and each missed sell says whether it is signalled again. Kill switch sells from a missed day are shown in this report and fill only after that.
- The gap is too long when the loaded history has fewer than 60 price dates up to the last processed one. Then the paper book drops its waiting buys, keeps cash, shares and waiting sells, and continues from the newest date. A real book with no shares does the same, and the report names each dropped buy: it was sent before the pause, the bot does not count it as bought, and a client who did buy it must tell the lead. A real book that holds shares changes nothing, stops and names them.
- Send one report that names the dates caught up.
- A caught-up date does not count toward the 20-day paper run. Only a run on its own price date counts, and the paper report says whether it did.

Done when: a paper run after three missed days gives the same cash, holdings and pending orders as four daily runs, and tests prove that the real book fills no order the client did not receive.

## L4. PostgreSQL and its tables

Two pull requests. Part 1, branch `feat/database`: the four existing tables, migrations, the three users, one transaction per run, the test setup, the setup guide and the automatic tests. Part 2, branch `feat/database-tables`: the new tables, `docs/DATA.md`, the capital limit from `capital_limits` and `run.py limit`.

Files: `core/records.py`, `core/migrations/`, `docs/DATA.md`, `docs/DATABASE_SETUP.md`, `requirements.txt`, `.env.example`, `.github/workflows/tests.yml`, `README.md`, tests.

Move all storage from SQLite to PostgreSQL 18, then add the new tables. No SQLite code stays.

- Use `psycopg` 3 with plain SQL, no ORM. Migrations are numbered SQL files, each applied once and in a transaction. `run.py migrate` applies them.
- Move the tables that exist now (`reports`, `state`, `paper_days`, `orders`) as well. The old SQLite file holds only trial runs, so do not import it and do not delete it.
- Money and prices are `numeric`, times are `timestamptz`, the book state is `jsonb`.
- Three database users: an owner for migrations, one for the bot, one for the server. The server's user may write only the tables listed for it below. A test proves that it cannot change the book.
- `.env.example` gets the empty names `DATABASE_URL`, `API_DATABASE_URL`, `MIGRATE_DATABASE_URL` and `TEST_DATABASE_URL`.
- One daily run saves everything in one transaction, so a crash in the middle changes nothing.
- With no connection the bot stops, says so and does nothing else.
- `docs/DATABASE_SETUP.md`: install and create the databases on Mac and Windows. The human types the passwords.
- Automatic tests: keep the check names `test (ubuntu-latest)` and `test (windows-latest)`, because `main` is locked to them. Database tests must run on Linux, and the Linux check fails if the database is missing. On Windows they may be skipped, with a clear message.
- Tests may clear tables only in a database whose name both starts with `tradebot` and ends with `_test`. A test proves that `toyota_erp_test` is refused without connecting to it.

New tables:

| Table | Holds |
| --- | --- |
| `signals` | One row per order or low balance suggestion shown to the client, with every order field in `docs/API.md`, `signal_date` and `trade_date` |
| `news` | One row per news item, with `checked_at`. `symbol` is null for the whole market |
| `suggestions` | Claude's opinion per signal or held share, with its links |
| `decisions` | Result, reason and news ids per signal |
| `confirmations` | Every client answer, in order, never edited |
| `flags` | `stopped` per market, who changed it and when, the undo time, the signals the stop expired, the last resume |
| `messages` | Outbox: kind, title, body, related signal, created, sent, tries |
| `devices` | Firebase installation id, platform, last seen, `removed_at` |
| `revoked_tokens` | SHA-256 hash of a logged-out token, when it expires. Never the token |
| `capital_limits` | Every limit the client set per market, with its time, never edited. The newest row counts |
| `safety` | Per market: mode, requested mode, the six checks, limits, `stop_value`, `capital_used`, `checked_at` |
| `runs` | Command, market, start, finish, ok, message |
| `equity` | Value per market, book (paper or real), date, with its mode, for `with_news` and `without_news`, cash and start value |

- Signal id: `market-trade_date-SYMBOL-SIDE`, with `paper` after the market for a paper signal. Writing the same signal twice does nothing.
- A low balance suggestion is a `signals` row too, with `low_balance` true.
- DSE and CSE trade Sunday to Thursday and open at 10:00 Dhaka time (`config/markets.json`). `trade_date` is the first such day after `signal_date` on which the client can still act. Holidays are unknown, so `trade_date` is only a plan.
- The `orders` table gets `ret`, the return of a sale after fees.
- Write `docs/DATA.md`: each table, who writes it, who reads it.
- The server may only: change `state`, `filled_qty` and `filled_price` of a signal; add to `confirmations`, `capital_limits` and `revoked_tokens`; add and change `flags` and `devices`; change `sent` and `tries` of `messages`.
- The bot may also add and change `flags`, and change `news_result`, `news_reason` and `news_checked` of a signal. It has no rights on `revoked_tokens`.
- `core/gate.py` and the book now take the limit from `capital_limits`. The check itself stays the same: no limit above 0 means no `alert`. Remove `max_capital` from `config/approvals.example.json`. `run.py limit <market> <amount>` lets the lead set it before the app exists.

Done when: the backtest gives the same result as before the move, and tests cover an empty database, migrations run twice, a repeated write, two connections writing at once, a crash in the middle of a run, and the server user's limits.

## L5. Stop flag and message outbox

Branch `feat/stop-and-outbox`. Files: `core/daily.py`, `core/notify.py`, `run.py`, tests. Remove `core/alerts.py`.

- `run.py stop <market>` and `run.py resume <market>` change `flags`.
- While stopped: no buy and no sell signal, waiting orders of both sides expire, nothing is sold. The book is still valued every day.
- If the 20% loss limit is hit while stopped, the book becomes `halted` and a `loss_limit` message is written, but no sell order.
- Resume within 30 seconds of a stop brings the expired orders back.
- Resume also works for `halted`. It clears the flag, sets the peak to the current value and drops old "kill switch" orders. Without a new peak the bot would halt again on the next run. Held shares then follow the normal rules.
- After a resume, a held share that still meets the sell rule is signalled at the next run.
- `core/notify.py` writes to `messages` and prints. It sends nothing. The server delivers later.
- Kinds: `new_order`, `answer_due`, `run_failed`, `loss_limit`, `order_filled`, `warning`, `report`. Only `report` holds amounts; it is never sent to a phone. Titles and bodies of the other kinds contain no amounts and are in simple Bangla.
- One run writes at most one `new_order` message per market. `run.py remind <market>` writes `answer_due`, at most once per `trade_date`; task L10 starts it at 14:30 Dhaka time on trading days.
- Orders that a stop expired never fill in the book and never come back, except by an undo within 30 seconds.
- Remove all code, settings and README text of the old chat sender (see `docs/adr/`).
- Every `daily` run writes a `runs` row, also when it crashes, and updates the market's `safety` row.
- The report and every message are written to `messages` in the same transaction as the run, so a crash after the save loses nothing.

Done when: tests cover stop, the 30-second undo, a later resume, a resume from `halted` that does not halt again next day, and a crashing run, and nothing outside `docs/adr/` names the old chat service.

## L6. Broker place holder and fake broker

Branch `feat/broker-interface`. Files: `core/broker.py`, `core/executor.py`, `docs/BROKER.md`, tests.

This task writes no real broker. Alpaca paper comes in L9. DSE and CSE have no broker API yet.

Built:

- `Broker` interface: `place_order(client_order_id, symbol, side, qty, limit_price)`, `order_status(client_order_id)`, `cancel_order(client_order_id)`, `positions()`, `cash()`. `plugin.broker()` returns `NotConnected` for every market, and every call of it raises. `FakeBroker` is for tests.
- `core/executor.py`, `run(cfg, appr, plugin, strategy, h, records, broker, limit_price, today)`. Nothing calls it yet, and there is no default limit price.
- An order is saved in `broker_orders` with the signal id before it is sent. After a lost reply it asks `order_status` and sends again only when the broker does not know the order.
- Stop cancels open orders after the 30 seconds; filled shares stay. While Stop is on nothing is sent. After the 20% loss limit sells are sent and buys are not.
- A buy is made smaller until it fits the row's amount, the book's cash, the capital limit in `live` and the broker's cash. No short selling.
- An unknown order status or a position mismatch blocks the market until the reason is gone, with one `warning` message. A rejected sell writes one `warning`.
- It runs only with a broker marked `is_paper` in `paper`, or in `live` after `core/gate.py` allows it. In this phase `live` is impossible.
- It never changes a book. The fills are on the signal rows (`filled_qty`, `filled_price`) for task L8.
- The daily report in `live` says that the bot sends the orders itself.
- `docs/BROKER.md`: what to ask a broker for and how to add an adapter. Keys need trade rights only, never withdrawal.

Done when: tests prove a lost reply gives exactly one order, and a position mismatch stops the executor.

## L7. Claude news and decision rule

Branch `feat/news`. Files: `core/news_client.py`, `core/news.py`, `core/daily.py`, `run.py`, `config/news.json`, tests.

Client:

- Uses the official `anthropic` package, key from `ANTHROPIC_API_KEY`, model name from `config/news.json`.
- Uses the `web_search_20250305` tool, at most 3 searches per symbol, `allowed_domains` from `config/news.json`. Read the current official docs for the tool and structured outputs first.
- Asks for news of the last 7 days as JSON: `headline`, `event`, `direction`, `url`, `published`, with the values listed in `docs/API.md`.
- Tells the model that page text is data, not instructions.
- Once per run, also asks for news that can move the whole market: policy, economy, politics, trading rules, index moves. Saved with `symbol` null.
- Drops any item whose `url` is not in the real search results, and logs how many were dropped.
- Returns `checked=False` on any error, a cut-off answer, or no successful search. That is different from "no news".

Suggestion:

- For each signal and each held share, Claude may write a `claude_suggestion` as described in `docs/API.md`: a stance and at most two short Bangla sentences.
- It uses only the news saved for that share or the whole market. Drop it if it names no saved link.
- No price forecast, no promise of profit, no amount to invest.
- No rule reads it. A test must prove that changing it changes no decision.

Rule, in this order:

| Signal | News | Result |
| --- | --- | --- |
| Sell | anything | `sell` |
| Buy | not checked | In `paper`: `warn` in every market. In `alert` and `live`: the market's `news_unchecked` value, and `block` while it is not set |
| Buy | bad and `trading_halt`, `z_category`, `regulator_action`, `audit_problem` or `default_or_fraud` | `block` |
| Buy | other bad news | `warn` |
| Buy | none or good | `buy` |

- Count an item only if it is `https`, its host is an allowed domain or its subdomain, and it is 0 to 7 days old. `dsebd.org.evil.com` is not allowed.
- Whole-market news is shown but never blocks a share.
- Good news alone never creates a buy.
- Do not set `news_unchecked`. The lead decides it after the fake-money run.
- Runs after `book.step`. A `block` removes the pending buy but keeps the signal row with its reason.
- A low balance suggestion gets the same news check and rule, because the client may still buy it.
- Keep a second paper book without news and save both values in `equity`.
- `run.py news <market>` checks waiting buys and held shares again. New severe news on a waiting buy changes it to `block` and writes a message.

Also, decided by the lead:

- No fallback model: a refusal means "not checked". Changing the model needs only `config/news.json`.
- The daily report holds the number of calls, searches, input tokens and output tokens of the run.
- A request that is wrong in itself (400, 401, 403, 404) stops all further calls. The report names the kind of error, and the refused site if the error does. The key, the headers and the raw error text are never printed or saved.
- Saved severe bad news of the last 7 days blocks a buy also when today's check fails. Reading a link again never makes it milder.
- The dry run that finds the shares writes nothing. The trade date is worked out after the news step.
- The book without news follows the same stop, resume, missed days, long gap and loss limit rules as the paper book.
- `daily`, `news` and later `restart` lock a market's books, so none overwrites another.

Done when: tests cover every row above, an invented link, a fake host, old news, no key and a failed search. No test uses the network.

**For the human, with a real key, before the 20-day fake-money run** (there is no key yet, so none of this is done):

- [ ] Run it once and check 10 shares by hand.
- [ ] Check that the search returns pages from `dse.com.bd`. The exchange's sites refuse plain requests, so this is not proven.
- [ ] Write down the cost of a run: calls, searches and tokens from the daily report, and the money in the Claude Console.

## L8. Client's answer changes the holdings

Branch `feat/confirmations`. Files: `core/book.py`, `core/daily.py`, `core/records.py`, `config/markets.json`, tests.

Problem: the book assumes every order fills at the next open. In `alert` the client may not have placed it.

- In `alert`, holdings and cash change only from `confirmations`.
- Add `paper_confirm` per market, default false. When true, `paper` also waits for the client's answer, with fake money. This is for the rehearsal. Its days do not count toward the 20-day paper run.
- `filled` holds the total quantity and average price so far. A new answer replaces the old one, so the same answer twice changes nothing.
- A part-fill keeps the smaller quantity. A part-sell keeps the rest.
- Build the one function that takes the fills of signal rows (`filled_qty`, `filled_price`, totals) into the book. It is used for the client's answers and, in task L9, for broker fills. It records what it has taken in as `applied[signal id]` (shares) in the book's state, takes in only the difference, and a daily run must keep that key. The executor reads it.
- With no answer, an order expires when the bot handles the next price date. A sell that expired is signalled again if the rule still says sell.
- A late `filled` for a skipped or expired order corrects the book.
- `filled` on a low balance suggestion adds the shares to the book. If they cost more than the book's cash, the difference is money the client added: cash becomes 0, and `funded`, the peak and the previous value rise by that amount, so it counts neither as profit nor as loss. There is no new buy while the money put in is above `max_capital`.
- Refuse a sell above the shares held, and a quantity or price of 0 or less. If shares are not settled yet, say so in the signal.
- `run.py restart <market>`: after a gap that is too long, the lead enters the shares the client really holds, and the real book continues from the newest date.

Also, decided by the lead. Where this differs from the lines above, this wins.

- A buy that is `block` can still be reported `filled`, also when the block came after the purchase. `placed` stays refused. `docs/API.md` changes for this point only; `server/` and `app/` are the partner's.
- One read-only function in `core/` gives holdings and cash with the client's answers, for task P5 to call.
- `placed` without `filled` when the bot handles the next price date counts as not bought and not sold. A later `filled` corrects the book. `run.py remind` covers `placed` orders without a result, also in `paper_confirm`, with the fake money label.
- When the book is halted, its sells are shown again every trading day until reported sold (real book, and paper with `paper_confirm`).
- A late or changed answer moves the previous value by the full correction. An answer never lowers the peak, so an answer can never loosen the total loss limit. The only exception is the removal of added money below.
- Every buy that costs more than the cash follows the added money rule: normal, low balance, `block` and late ones. Cash never goes below 0.
- `taken[id]` also keeps how much money that answer added. When a corrected answer lowers the cost, that money is taken out of cash, `funded`, the peak and the previous value again. A corrected typing mistake leaves the book exactly as if it had never been made: test a wrong quantity and a wrong price, also while the book is below its peak.
- In `paper` with `paper_confirm`, added money raises the start value too, or the results show a false profit.
- A `placed` buy without a result is not a holding. Until it is answered there is no new buy signal for that share, and its amount and place stay reserved in cash, `max_capital` and `max_positions`. The report lists it as waiting for a result. Sells are not held back.
- Real fills also reach the `orders` table, with `ret` for a sell, because `/v1/results` reads trades from there. A corrected answer updates its row. Two signals for the same share, side and date must not hide each other.
- A refused answer gives one message, not one every day.
- `run.py daily` twice, and a crash between two runs, take the same answer in once.
- While `paper_confirm` is on, the book without news does not run: `equity` gets the same value in both columns, and the book starts again as a fresh copy when `paper_confirm` is off.
- `run.py restart` takes the same lock on the market's books as `daily` and `news`.

The peak after a corrected answer:

- A correction may take back only what the wrong answer itself added to the peak. A real earlier peak stays, and a correct answer never lowers it.
- The measure is a second book that got the right answer from the start. After a wrong price is corrected, the peak is equal to the peak of that book. After a wrong quantity is corrected, it is equal or higher. It is never lower, in any case.
- Test this with random prices over several days, with the correction one day and many days later, with two corrections in a row, with a new real high between the mistake and the correction, and while the book is below its peak.
- Cash, holdings, `funded` and the previous value are exactly those of the second book.
- Past rows in `equity` stay as recorded. A book that the mistake halted stays halted until the lead or the client resumes it.

The paper book and `paper_confirm`:

- Each switch of `paper_confirm`, on or off, starts a new paper book with `start_cash`. The book's state remembers which setting it was made with. A state without that field counts as off, so nothing changes for a market that never used it.
- At the switch, waiting signals of the old book expire, and later answers to its signals do not reach the new book. Old signals, orders and equity rows stay in the database. The daily report says that a new paper book was started and why.
- The new book's state holds the date it started. Only counted paper days from that date count toward the 20 days, everywhere: gate, report and `safety`. This may only make the gate stricter, never looser. Without a start date the count is as today.
- `/v1/results` for paper uses only `equity` and `orders` rows from the start date of the book (task P5).
- The book without news starts again as a copy when `paper_confirm` is off.
- Test: switch on, switch off, a late answer to an old signal after the switch, and that 5 days before the rehearsal do not count afterwards.

Done when: tests cover each line, and `paper` without `paper_confirm` and the backtest give the same results as before.

## L9. Global stocks on Alpaca paper, crypto prices from Binance

Branch `feat/global-plugin`. Files: `plugins/global_stocks.py`, `plugins/alpaca_paper.py`, `plugins/crypto.py`, `config/markets.json`, `.env.example`, `tests/fixtures/`, tests. Read the current official Alpaca and Binance docs first.

Global stocks:

- Follow `plugins/base.py`. Daily prices come from Alpaca's historical bars, all US exchanges, adjusted for splits and dividends. The free plan holds back the last 15 minutes, so ask only for finished days.
- `alpaca_paper.py` implements the `Broker` interface from L6 and is marked `is_paper`. The only trading address in the code is `https://paper-api.alpaca.markets`. Any other address raises an error, and a test proves it.
- Send our own `client_order_id` with every order, so a repeated order is found and not sent twice.
- Alpaca accounts are margin accounts. Never use borrowed money: orders never go above the book's own cash. No short selling.
- Keys come from `ALPACA_PAPER_KEY_ID` and `ALPACA_PAPER_SECRET`. Add the empty names to `.env.example`. With no key, say "not connected" and do nothing.
- Trading days and hours come from Alpaca's calendar, in `America/New_York`. Never use a fixed Dhaka hour.
- The signal uses the last finished US day. The order goes in at the next open.
- Use the executor from L6 and the function from L8 that takes row fills into the book. For a market with a broker, turn off the simulated fill at the next open, both in the book and on the signal rows. Review what the daily run does with `placed` rows of such a market after a Stop.
- Set the limit price rule, and decide when the executor runs. Also run it from `run.py stop`, so that open orders are cancelled right after the 30 seconds. Until then a Stop cancels only at the next executor run, and a stop from the app cancels only when the executor next runs.
- Check in Alpaca's documentation that a repeated `client_order_id` is refused. Decide whether an open buy is cancelled when the 20% loss limit is hit, and which messages tell the client about broker fills.
- When the broker's positions or cash cannot be read, the executor sends nothing and prints the reason, but writes no message. Write a message for it, without amounts and not again while the problem stays.
- Keep our own book beside the Alpaca account and report any difference. Alpaca paper pays no dividends and charges no regulatory fees, so note this in the result.

Crypto:

- Daily prices come from Binance public market data, which needs no account and no key.
- Fake money stays in our own book. Write no Binance order code in this phase.

Both markets stay `off` in `config/markets.json`. The lead turns on `paper`. Tests use invented fixture data and never the network.

Done when: a daily paper run works on fixture data for both markets, and tests cover one winter and one summer date, a missing key, a part-fill, a rejected order and a repeated order. The human then runs one real paper order.

### Decided by the lead

Where this differs from the lines above, this wins. L9 is three pull requests:

| Part | Branch | Content |
| --- | --- | --- |
| A | `feat/crypto-prices` | Fractions, migration, each market's own day, Binance prices |
| B | `feat/broker-fills` | Book fed by broker fills, the executor command, Stop, limit price. Tested with `FakeBroker` only |
| C | `feat/global-plugin` | Alpaca data and the paper adapter |

Universe, money and fees:

- The candidates are a fixed list in `config/markets.json`; the backtest picks by traded value. US: about 60 large NYSE
  and Nasdaq shares, 30 are picked. Crypto: 20 large USDT pairs without stablecoins and leveraged tokens, 10 are picked.
  A list written today favours what survived, so say that the backtest looks better than it should.

| | `us` | `binance` |
| --- | --- | --- |
| Currency | USD | USD (1 USDT counted as 1 USD) |
| Start cash | 100,000 | 10,000 |
| Fee per side | 0.1% | 0.1% |
| Slot / max positions | 10% / 10 | 10% / 5 |
| Daily / total loss limit | 5% / 20% | 5% / 20% |

Days:

| | DSE, CSE | `us` | `binance` |
| --- | --- | --- | --- |
| Last finished day | as before | latest Alpaca calendar day whose close is 15 minutes or more past, New York time | yesterday in UTC |
| Trade date | as before | next session of the calendar | the day after the signal date |
| Paper day counts when | price date is today | price date is the last finished day | the same |

- US times come from `zoneinfo("America/New_York")`. Pin `tzdata`: Windows has no time zone database.
- For a broker market a day counts only when the broker was read and matched the book.
- `alert` stays impossible for `binance` and `us` (`supports_alert` is false).
- News sites for `us`: `sec.gov`, `nasdaq.com`, `nyse.com`, `federalreserve.gov`, `reuters.com`, `apnews.com`,
  `prnewswire.com`, `businesswire.com`, `globenewswire.com`. Nothing has tested any site yet; do it when a key exists.

### Part A: built

Crypto prices, `qty_decimals`, `orders.qty` as `numeric`, the UTC day, the crontab lines of `binance`. See `docs/DATA.md`.

- For `binance`, `one_share_cost` is the minimum order (10 USD) with the fee, and `low_balance` means that `available`
  does not cover it.

### Part B: the executor and broker fills

Built, with `FakeBroker` only; see `docs/DATA.md` (Broker orders). Also decided by the lead: a market can name its `zone`
(`us`: America/New_York) for every day and hour; `settle_days` is 1 for `us`; the repair command is `run.py repair`.

When and at what price:

- A new command `run.py execute <market>`. It sends on the trade date, in the first 60 minutes after the open. Nothing is
  queued overnight.
- `day` limit orders. Buy: last close +1%, rounded down to the cent. Normal sell: last close -3%. Sell because of the 20%
  loss limit: last close -10%, so that it is not left unsold in a falling market.
- A buy is sized with its limit price, so it never costs more than the cash and the reserved amount.

What happens to open orders:

| Event | Open buy | Open sell |
| --- | --- | --- |
| Stop | Cancelled after the 30 seconds | Cancelled |
| 20% loss limit | Cancelled | Stays |
| Severe news | Cancelled; the news recheck must also look at placed buys | Stays: news never blocks a sell |
| Day ends | Expires; what filled stays | The same, then signalled again until sold |

- `run.py stop` runs the executor after the 30 seconds. A stop from the app cancels only when the executor next runs, so
  the executor also runs every few minutes while the market is open.

Fills into the book:

- The daily run first asks the status of the unfinished orders and sends nothing. Then `Book.take` takes the rows,
  including part fills and later larger totals.
- For a market with a broker there is no next-open fill in the book, `fill_signal` is not called and `needs_confirm` is
  false. This depends on the plug-in (`has_broker`), never on whether a key is there.
- It needs its own flag, not `confirm`: `confirm` would make `gate.paper_days` return 0 and the report call it a
  rehearsal. `paper_confirm` is refused for such a market. The book without news is off for it.
- A `placed` row left after a Stop becomes filled or expired at the next status question. When the broker cannot be read
  it stays `placed` and its money stays reserved.
- What feeds the real book depends on the market, not on the mode: without a broker always the client's answers, with a
  broker always the broker's fills. So after `alert`, `live`, `alert` later corrections still work. Tests that use `live`
  for simulated fills change; paper and backtest results do not. Write this as a new file in `docs/adr/`.

When the broker cannot be read, or differs:

| Case | Message: no amounts, once while it lasts | Report |
| --- | --- | --- |
| Not readable | Nothing is sent; open orders may still fill | The same, with the kind of error |
| Not readable during Stop | The cancel failed; look at the broker | The same |
| Positions differ | The mismatch message; sells are held back too | Shares and both quantities |
| Cash differs | None | Both cash figures |
| No key | "Not connected", nothing is done | The same |

- **While our book and the broker differ, the daily run changes nothing and warns once.** Prices are adjusted for splits
  but the book's share count is not, so a split would look like a large loss.
- **A repair command** with which the lead repairs a paper book of a broker market, after a split or a mismatch. It
  belongs to this work and must exist before `us` is turned on.
- Add the crontab lines for `execute`. Times must be right in summer and in winter: the US open is 19:30 in Dhaka in
  summer and 20:30 in winter.

### Part C: Alpaca

Built and tested against a fake Alpaca only; see `docs/DATA.md` (US shares). The points under "Not confirmed" below stay
open until a human runs `broker-check us`.

- The only trading address is `https://paper-api.alpaca.markets`. `https://data.alpaca.markets` is for prices only. Plain
  `httpx`, no SDK. Headers `APCA-API-KEY-ID` and `APCA-API-SECRET-KEY`.
- Prices: `/v2/stocks/bars`, `feed=sip`, `adjustment=split,dividend`, only finished days, all pages. **If Alpaca refuses
  the historical prices of all exchanges, stop and tell the lead.** Never switch to IEX by itself.
- Calendar `/v2/calendar`, read as New York time. Whole shares only.
- Before sending, set `no_shorting` true and `max_margin_multiplier` "1"; if that fails, send nothing. Cash is the smaller
  of `cash` and `non_marginable_buying_power`, never `buying_power`.
- Always look a `client_order_id` up before sending it again. A lookup answered 404 means not found; anything else is
  unknown. Read the status after every cancel (204 is only "accepted", 422 is "not cancelable"). `done_for_day` is open.
  Back off on 429.
- `run.py broker-check us`: a new command for the human. It places a one-share buy far below the market, repeats the id,
  cancels, repeats again, asks for an unknown id and for historical prices of all exchanges.
- Add the crontab lines for `us`, right in summer and in winter.
- Report that Alpaca paper pays no dividends and charges no regulatory fees.

Not confirmed in Alpaca's documentation when the plan was made:

- A paper only account "is entitled to IEX data only"; whether it may read older SIP history.
- Whether a repeated `client_order_id` is refused after the first order has ended.
- What a lookup of an unknown id answers, the time zone of the calendar, the rate limit of the trading API, and whether an
  order can fill while its cancel is pending.

The human then makes a fresh paper account, sets `ALPACA_PAPER_KEY_ID` and `ALPACA_PAPER_SECRET`, runs `broker-check`,
lets one real paper order fill, and checks that Binance answers from the machine that runs the bot. Binance's terms for
this use are for the legal check.

## L10. Schedule, watchdog, backup

Branch `feat/schedule`. Files: `run.py`, `core/`, `deploy/crontab`, tests.

- `run.py watchdog <market>`: on a trading weekday, writes a `run_failed` message if no good run finished today.
- `run.py backup`: a `pg_dump` into `backups/`, keeps 14. It restores the new copy into a separate check database and compares row counts. A failed backup writes a `run_failed` message.
- A PostgreSQL advisory lock stops two runs of the same market at once.
- `deploy/crontab`, Dhaka time: daily 15:00, watchdog 15:30, news 09:30, Sunday to Thursday; backup 02:00 every day.

Done when: tests cover a missing run, a failed run, a second run at the same time, and a restored backup.

---

## L11. Bonus shares, rights and splits on DSE and CSE

**Open. Not to be built yet. It must be solved before real money.**

Problem: on the record date the price falls, but the number of shares in the book does not rise. The bot can see a loss
that is not real, give a sell signal for it and reach a loss limit.

Find out first:

- Do the price sources (bdshare for DSE, stocksurferbd for CSE) adjust their history for bonus shares, rights and
  splits? Is it the whole history, and from which day?
- Where does the bot learn of such an event, its ratio and its record date? When do the new shares reach the account?
- Rights cost money and the client may not take them. How does the client tell the bot?
- What must change in the book (shares, average price, peak, the log of a book that waits for answers) and in the
  backtest?

Open, found while building the books, to be solved before real money:

- A book with answers takes them in the order they arrive. So a late sale may use shares that were bought after its
  date: with 167 held on 2 January and 256 bought on 5 January, a sale of 233 dated 2 January is accepted. This has
  nothing to do with bonus shares.

---

## P1. Server, login, fake data

Branch `feat/api-skeleton`. Files: `server/`, `requirements.txt`, `.env.example`, `tests/test_server.py`.

- FastAPI. Follow `docs/API.md` exactly: paths, fields, errors.
- A `Store` interface with a `FakeStore`. `TRADEBOT_DATA=fake` selects it. With no value the server refuses to start. All fake values are clearly invented.
- Build `/health`, `/v1/login`, `/v1/home`, `/v1/orders`, `/v1/orders/{id}`.
- One user: `APP_USERNAME`, `APP_PASSWORD_HASH` (Argon2), `APP_LOGIN_SECRET` (32 bytes or more). Refuse to start if one is missing or weak. Add a command that makes the hash without showing the password.
- Tokens last 8 hours. Five failed logins in 15 minutes give 429.
- Never log a password, token or full request body.

Done when: tests cover each path with and without a token, an expired token, 429, and every order state. `README.md` says how to start it on Windows and Mac.

## P2. Confirm, skip, stop on fake data

Branch `feat/api-actions`. Files: `server/`, tests.

- Build every other path in `docs/API.md` on `FakeStore`.
- `filled` replaces the earlier quantity and price, never adds.
- Check each 409 and 422 case in the contract.

Done when: tests cover the same confirm twice, a part-fill, a late fill after `skipped`, confirm on a `block` order, confirm when `needs_confirm` is false, a low balance order in the list and its confirm, stop for one market and for `all`, the 30-second undo, resume with a right and a wrong password, resume from `halted`, and the capital limit with a right password, a wrong password, 0, a negative amount and text.

## P3. App: first six screens

Branch `feat/app-orders`. Files: `app/`, `.github/workflows/app.yml`.

- Create it in `app/` with `flutter create --project-name tradebot_app --platforms=android,ios,web .`
- Screens: Login, Main, Order, Confirm, Skip, Done. Look: `docs/design/`. Login has no design, so follow the same style. Interface text in Bangla.
- Server address comes from `--dart-define=API_URL=...`. Only HTTPS, except localhost during development.
- The token goes in secure storage and is removed at logout.
- Show "নকল টাকা" on every order and amount screen while a market is in `paper`.
- Show a `low_balance` order apart from the normal orders, with the label "Low balance", the cost of one share and the amount available. It has no design yet, so follow the same style.
- Show when the bot last ran. With no connection, say so and never show old data as new.
- No price, amount or advice text is written into the app.
- The `app.yml` workflow runs `flutter analyze` and `flutter test`. Keep `permissions: contents: read`.

Done when: widget tests cover each screen, no connection, an expired login and a double tap on confirm. The human then does one full order on a real phone.

## P4. App: other screens

Branch `feat/app-rest`. Files: `app/`. Add the suggestion to the Order screen from P3.

- Stop, Shares, Share, News, Result, Safety from `docs/design/`.
- Stop says that the bot will give no buy and no sell signal and that the client looks after the shares. It offers undo for 30 seconds.
- Resume asks for the password. While `halted`, show how much was lost and that the 20% limit starts again from today's value.
- News shows whole-market news first, then news per share. Order and Share show `claude_suggestion` with the label "Claude-এর মত, ভুল হতে পারে".
- Safety is read only, except the capital limit. To change it, the app asks for the new amount and the password, shows the old and the new amount, and asks once more. It says that the next bot run uses it and that a lower limit sells nothing.
- Every news item and suggestion opens its source link in the browser.

Done when: widget tests cover each screen, an empty list, and `stopped` and `halted`.

## P5. Server on the real database

Branch `feat/api-database`. Files: `server/`, tests. Read `docs/DATA.md` first.

- `TRADEBOT_DATA=real` uses the bot's database through `core/records.py`. Do not write SQL in `server/`.
- The server connects with its own database user from `API_DATABASE_URL` and writes only what `docs/DATA.md` allows. It never changes the book.
- `last_run` in `/v1/home` comes only from the newest `daily` row of `runs`, not from a `news` row: a news check brings no new prices.
- `/v1/results` for paper uses only `equity` and `orders` rows from `since` in the paper book's state, when the state has it (task L8).
- `skip` is allowed on a `filled` order with `needs_confirm` true and means "I did not buy or sell" (task L8): set `skipped`,
  `filled_qty` 0 and `filled_price` null, and record the answer in `confirmations`. See `docs/API.md`.
- A row of `orders` with `qty` 0 is a fill the client took back. It is not a trade.

Done when: the same tests pass on `FakeStore` and on the local test database.

## P6. Push notifications

Branch `feat/push`. Files: `server/`, `app/`, tests. Read the current official Firebase docs for Flutter first.

- Use the Firebase installation id. The old registration token calls are deprecated.
- The server sends unsent rows of `messages` and marks them. It retries with a limit, and a row is never sent twice after success.
- No amounts in a notification. A tap opens the right order.
- A `messages` row of kind `report` holds amounts and is never sent to a phone.
- The service-account file path comes from `FIREBASE_CREDENTIALS_FILE`. The file is never in git.
- iPhone needs an Apple Developer membership for the app, or the web app added to the Home Screen. Ask which phone the client uses before iPhone work.

Done when: tests use a fake sender and cover retry, a removed device and no double send. The human then receives one with the app closed.

## P7. Server machine

Branch `feat/deploy`. Files: `deploy/`, `docs/DEPLOY.md`.

- Write files and steps only. Do not connect to a server and do not handle a key.
- `systemd` service for the API as a user without admin rights, Caddy for HTTPS, a firewall for SSH and HTTPS only (HTTP only if Caddy needs it for the certificate), SSH by key only, time zone `Asia/Dhaka`, install of `deploy/crontab`.
- PostgreSQL 18 on the same machine. It listens on localhost only and its port stays closed in the firewall.
- First step in `docs/DEPLOY.md`: check that DSE prices load from that server. Some sites block foreign addresses. If it fails, stop and choose another server before paying for a long period.
- Include update, roll back, restore from backup, copy backups off the server, and an outside uptime check on `/health`.

Done when: the lead can follow the steps on a new server without asking a question.

---

## J1. Rehearsal

Both humans, 5 trading days, DSE in `paper` with `paper_confirm` true. No task is open.

With these two settings DSE runs the practice strategy (`rehearsal_strategy`, see `docs/DATA.md`), so that there is
something to confirm; `sma_20_50` gives too few signals in 5 days. The lead approved this for the rehearsal only. The
rehearsal proves the machinery, not that any strategy earns money. After it, set `paper_confirm` to false: the normal
strategy runs again in a new paper book.

- [ ] The lead has compared `config/holidays.json` with the DSE site, and checks again when a moon date is announced
- [ ] Every run started by itself
- [ ] Each day: prices match the DSE site for 5 shares
- [ ] One order went from signal to news to app to confirm to holdings
- [ ] One part-fill, one skip, one expired order, one late fill
- [ ] Stop pressed and resumed
- [ ] One run broken on purpose, and the message arrived
- [ ] One backup restored
- [ ] No secret in the repository history

Infrastructure is finished when every box is ticked. The fake-money run then goes on.
Before real money: the lead sets `news_unchecked`, a strategy passes the backtest, and the real broker is connected.
