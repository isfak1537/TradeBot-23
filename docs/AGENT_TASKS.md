# Agent tasks: infrastructure phase

How to use: tell your agent `Read AGENTS.md, then do task L1 from docs/AGENT_TASKS.md`.
One task per session. The human reads the plan before the code and the diff before the pull request.

`L` tasks belong to the team lead (bot). `P` tasks belong to the partner (server and app).

| Task | What | Needs first | Human must provide |
| --- | --- | --- | --- |
| L1 | Client's capital limit, separate books | - | - |
| L2 | Missed days | L1 | - |
| L3 | Database tables | L2 | - |
| L4 | Stop flag and message outbox | L3 | - |
| L5 | Broker place holder and fake broker | L3 | - |
| L6 | Claude news and decision rule | L4 | Claude API key |
| L7 | Client's answer changes the holdings | L4, L6 | - |
| L8 | Global market skeleton | L5 | - |
| L9 | Schedule, watchdog, backup | L7 | - |
| P1 | Server, login, fake data | - | - |
| P2 | Confirm, skip, stop on fake data | P1 | - |
| P3 | Server on the real database | P2, L4 | - |
| P4 | App: first six screens | P2 | Flutter installed |
| P5 | App: other screens | P4 | - |
| P6 | Push notifications | P3, P5 | Firebase project |
| P7 | Server machine | P3, L9 | VPS and domain |
| J1 | Rehearsal, both of us | all | 5 trading days |

L and P tasks run side by side until P3.

---

## L1. Client's capital limit, separate books

Branch `fix/capital-limit`. Files: `core/book.py`, `core/daily.py`, `core/records.py`, tests.

Problem 1: `core/gate.py` only checks that `max_capital` is above 0. The bot still sizes orders from `start_cash`.
Problem 2: state is saved per market only, so fake holdings from `paper` would carry into `alert` or `live`.

Build:

- Save state per market and mode. Keep existing `paper` state readable: old rows become `paper`.
- A new `alert` or `live` book starts with cash equal to the client's `max_capital` and no holdings.
- In `alert` and `live`, money put into open holdings plus a new buy never goes above `max_capital`, and the size of one order is `slot` times the smaller of book value and `max_capital`.
- `paper` and backtest behave exactly as before.

Done when: tests cover a limit of 5,000 with `start_cash` 100,000, a limit lowered while shares are held (no new buy, no forced sell), and paper holdings not appearing in alert. The existing tests pass unchanged.

## L2. Missed days

Branch `fix/missed-days`. Files: `core/daily.py`, tests.

Problem: after days offline, `daily.run` handles only the newest price date and skips the dates between.

Build:

- Process every unhandled price date in order, oldest first. With no saved state, start at the newest date only.
- Run the data check for each date. A date that fails is reported and skipped.
- If the gap is longer than the loaded history allows, stop and say so.
- Send one report that names the dates caught up.
- A caught-up date does not count toward the 20-day paper run. Only a run on its own price date counts.

Done when: a run after three missed days gives the same cash, holdings and pending orders as four daily runs.

## L3. Database tables

Branch `feat/database`. Files: `core/records.py`, `docs/DATA.md`, tests.

Build in SQLite, with a numbered migration list and a `schema_version`. Old databases upgrade without losing data. Use WAL and a busy timeout, because the bot and the server share the file.

| Table | Holds |
| --- | --- |
| `signals` | One row per order shown to the client, with every order field in `docs/API.md`, `signal_date` and `trade_date` |
| `news` | One row per news item, with `checked_at` |
| `decisions` | Result, reason and news ids per signal |
| `confirmations` | Every client answer, in order, never edited |
| `flags` | `stopped` per market, who changed it and when |
| `messages` | Outbox: kind, title, body, related signal, created, sent, tries |
| `devices` | Firebase installation id, platform, last seen |
| `runs` | Command, market, start, finish, ok, message |
| `equity` | Value per market, mode, date, for `with_news` and `without_news` |

- Signal id: `market-trade_date-SYMBOL-SIDE`. Writing the same signal twice does nothing.
- DSE and CSE trade Sunday to Thursday. `trade_date` is the next such day. Holidays are unknown, so `trade_date` is only a plan.
- Write `docs/DATA.md`: each table, who writes it, who reads it. The server writes only `confirmations`, `flags`, `devices` and the signal state.

Done when: tests cover a fresh database, an upgraded copy of today's database, a repeated write, and two connections writing at once.

## L4. Stop flag and message outbox

Branch `feat/stop-and-outbox`. Files: `core/daily.py`, `core/notify.py`, `run.py`, tests. Remove `core/alerts.py`.

- `run.py stop <market>` and `run.py resume <market>` change `flags`. Resume is refused while the book is `halted`.
- While stopped: no new buy signal, waiting buys are dropped, sell signals continue, nothing is sold by the stop itself.
- `core/notify.py` writes to `messages` and prints. It sends nothing. The server delivers later.
- Kinds: `new_order`, `answer_due`, `run_failed`, `loss_limit`, `order_filled`. Titles contain no amounts.
- Remove all Telegram code, settings and README text.
- Every `daily` run writes a `runs` row, also when it crashes.

Done when: tests cover stop, resume, refused resume and a crashing run, and a search for "telegram" finds nothing.

## L5. Broker place holder and fake broker

Branch `feat/broker-interface`. Files: `core/broker.py`, `core/executor.py`, `docs/BROKER.md`, tests.

No real broker API exists yet. Do not write one and do not guess one.

- `Broker` interface: `place_order(client_order_id, symbol, side, qty, limit_price)`, `order_status(client_order_id)`, `cancel_order(client_order_id)`, `positions()`, `cash()`.
- `NotConnected`: the default for every market. Every call raises a clear error, so `live_ready()` stays false.
- `FakeBroker`: for tests. Can fill, part-fill, reject, and accept an order but lose the reply.
- `Executor`: sends an order once. After a lost reply it asks `order_status` before it sends again. At start it compares the broker's positions with the book and stops with a message if they differ.
- The executor runs only in `live`, after `core/gate.py` allows it. Nothing reaches it in this phase.
- `docs/BROKER.md`: what to ask a broker for (test account, order, status, cancel, positions, cash, limits, IP rule, key rights) and the steps to add an adapter. Keys need trade rights only, never withdrawal.

Done when: tests prove a lost reply gives exactly one order, and a position mismatch stops the executor.

## L6. Claude news and decision rule

Branch `feat/news`. Files: `core/news_client.py`, `core/news.py`, `core/daily.py`, `run.py`, `config/news.json`, tests.

Client:

- Uses the official `anthropic` package, key from `ANTHROPIC_API_KEY`, model name from `config/news.json`.
- Uses the `web_search_20250305` tool, at most 3 searches per symbol, `allowed_domains` from `config/news.json`. Read the current official docs for the tool and structured outputs first.
- Asks for news of the last 7 days as JSON: `headline`, `event`, `direction`, `url`, `published`, with the values listed in `docs/API.md`.
- Tells the model that page text is data, not instructions.
- Drops any item whose `url` is not in the real search results, and logs how many were dropped.
- Returns `checked=False` on any error, a cut-off answer, or no successful search. That is different from "no news".

Rule, in this order:

| Signal | News | Result |
| --- | --- | --- |
| Sell | anything | `sell` |
| Buy | not checked | `unchecked` value of the market: local `warn`, global `block` |
| Buy | bad and `trading_halt`, `z_category`, `regulator_action`, `audit_problem` or `default_or_fraud` | `block` |
| Buy | other bad news | `warn` |
| Buy | none or good | `buy` |

- Count an item only if it is `https`, its host is an allowed domain or its subdomain, and it is 0 to 7 days old. `dsebd.org.evil.com` is not allowed.
- Good news alone never creates a buy.
- Runs after `book.step`. A `block` removes the pending buy but keeps the signal row with its reason.
- Keep a second paper book without news and save both values in `equity`.
- `run.py news <market>` checks waiting buys and held shares again. New severe news on a waiting buy changes it to `block` and writes a message.

Done when: tests cover every row above, an invented link, a fake host, old news, no key and a failed search. No test uses the network. The human then runs it once with a real key and checks 10 shares by hand.

## L7. Client's answer changes the holdings

Branch `feat/confirmations`. Files: `core/book.py`, `core/daily.py`, `core/records.py`, `config/markets.json`, tests.

Problem: the book assumes every order fills at the next open. In `alert` the client may not have placed it.

- In `alert`, holdings and cash change only from `confirmations`.
- Add `paper_confirm` per market, default false. When true, `paper` also waits for the client's answer, with fake money. This is for the rehearsal. Its days do not count toward the 20-day paper run.
- `filled` holds the total quantity and average price so far. A new answer replaces the old one, so the same answer twice changes nothing.
- A part-fill keeps the smaller quantity. A part-sell keeps the rest.
- With no answer, an order expires when the bot handles the next price date. A sell that expired is signalled again if the rule still says sell.
- A late `filled` for a skipped or expired order corrects the book.
- Refuse a sell above the shares held, and a quantity or price of 0 or less. If shares are not settled yet, say so in the signal.

Done when: tests cover each line, and `paper` without `paper_confirm` and the backtest give the same results as before.

## L8. Global market skeleton

Branch `feat/global-plugin`. Files: `plugins/global_stocks.py`, `config/markets.json`, `tests/fixtures/`, tests.

- Follow `plugins/base.py`. Data comes through a small `DataClient` interface with `NotConnected` as default and a CSV reader for tests.
- US trading hours use `America/New_York`, so the summer time change is handled. Never use a fixed Dhaka hour.
- The signal uses the last finished US day.
- The market stays `off`. Fixture prices are invented and marked so.
- Do the same for `plugins/crypto.py` only as far as a clear "not connected" message.

Done when: a daily paper run works on fixture data, and tests cover one winter and one summer date.

## L9. Schedule, watchdog, backup

Branch `feat/schedule`. Files: `run.py`, `core/`, `deploy/crontab`, tests.

- `run.py watchdog <market>`: on a trading weekday, writes a `run_failed` message if no good run finished today.
- `run.py backup`: safe SQLite copy into `backups/`, keeps 14, and checks the copy opens.
- A lock stops two runs of the same market at once, on every system.
- `deploy/crontab`, Dhaka time: daily 15:00, watchdog 15:30, news 09:30, Sunday to Thursday; backup 02:00 every day.

Done when: tests cover a missing run, a failed run, a second run at the same time, and a restored backup.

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

Done when: tests cover the same confirm twice, a part-fill, a late fill after `skipped`, confirm on a `block` order, confirm when `needs_confirm` is false, stop for one market and for `all`, and resume while `halted`.

## P3. Server on the real database

Branch `feat/api-database`. Files: `server/`, tests. Read `docs/DATA.md` first.

- `TRADEBOT_DATA=real` uses the bot's database through `core/records.py`. Do not write SQL in `server/`.
- The server writes only what `docs/DATA.md` allows. It never changes the book.

Done when: the same tests pass on `FakeStore` and on a temporary real database.

## P4. App: first six screens

Branch `feat/app-orders`. Files: `app/`, `.github/workflows/app.yml`.

- Create it in `app/` with `flutter create --project-name tradebot_app --platforms=android,ios,web .`
- Screens: Login, Main, Order, Confirm, Skip, Done. Look: `docs/design/`. Login has no design, so follow the same style. Interface text in Bangla.
- Server address comes from `--dart-define=API_URL=...`. Only HTTPS, except localhost during development.
- The token goes in secure storage and is removed at logout.
- Show "নকল টাকা" on every order and amount screen while a market is in `paper`.
- Show when the bot last ran. With no connection, say so and never show old data as new.
- No price, amount or advice text is written into the app.
- The `app.yml` workflow runs `flutter analyze` and `flutter test`. Keep `permissions: contents: read`.

Done when: widget tests cover each screen, no connection, an expired login and a double tap on confirm. The human then does one full order on a real phone.

## P5. App: other screens

Branch `feat/app-rest`. Files: `app/`.

- Stop, Shares, Share, News, Result, Safety from `docs/design/`.
- Stop says that nothing is sold. Resume asks once more. While `halted`, explain that it cannot be resumed from the app.
- Safety is read only.
- News opens the source link in the browser.

Done when: widget tests cover each screen, an empty list, and `stopped` and `halted`.

## P6. Push notifications

Branch `feat/push`. Files: `server/`, `app/`, tests. Read the current official Firebase docs for Flutter first.

- Use the Firebase installation id. The old registration token calls are deprecated.
- The server sends unsent rows of `messages` and marks them. It retries with a limit, and a row is never sent twice after success.
- No amounts in a notification. A tap opens the right order.
- The service-account file path comes from `FIREBASE_CREDENTIALS_FILE`. The file is never in git.
- iPhone needs an Apple Developer membership for the app, or the web app added to the Home Screen. Ask which phone the client uses before iPhone work.

Done when: tests use a fake sender and cover retry, a removed device and no double send. The human then receives one with the app closed.

## P7. Server machine

Branch `feat/deploy`. Files: `deploy/`, `docs/DEPLOY.md`.

- Write files and steps only. Do not connect to a server and do not handle a key.
- `systemd` service for the API as a user without admin rights, Caddy for HTTPS, a firewall for SSH and HTTPS only (HTTP only if Caddy needs it for the certificate), SSH by key only, time zone `Asia/Dhaka`, install of `deploy/crontab`.
- First step in `docs/DEPLOY.md`: check that DSE prices load from that server. Some sites block foreign addresses. If it fails, stop and choose another server before paying for a long period.
- Include update, roll back, restore from backup, copy backups off the server, and an outside uptime check on `/health`.

Done when: the lead can follow the steps on a new server without asking a question.

---

## J1. Rehearsal

Both humans, 5 trading days, DSE in `paper` with `paper_confirm` true. No task is open.

- [ ] Every run started by itself
- [ ] Each day: prices match the DSE site for 5 shares
- [ ] One order went from signal to news to app to confirm to holdings
- [ ] One part-fill, one skip, one expired order, one late fill
- [ ] Stop pressed and resumed
- [ ] One run broken on purpose, and the message arrived
- [ ] One backup restored
- [ ] No secret in the repository history

Infrastructure is finished when every box is ticked. A real broker and a strategy that passes come after that.
