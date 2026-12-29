# TradeBot-23: product requirements

| | |
| --- | --- |
| Status | Draft, waiting for the team lead's approval |
| Owner | Team lead (@isfak1537) |
| Written | 2026-12-29 |

This file says **what** we build and **why**. It does not repeat the other documents:

- how the parts were chosen: [`adr/`](adr/README.md)
- the tasks and when each is done: [`AGENT_TASKS.md`](AGENT_TASKS.md)
- the app and server contract: [`API.md`](API.md)

## 1. Problem

The client wants to trade shares and crypto by fixed rules, without watching prices all day. Today that means checking many
prices by hand, reading news in several places and deciding under pressure. A missed day, a missed bad headline or an order
that is too big costs real money.

## 2. Who uses it

| Person | Needs |
| --- | --- |
| Client | See each day what to buy or sell and why, answer from a phone, stop everything at any time |
| Team lead | Decide when a market may move from fake to real money, with proof |
| Partner | Build the server and the app against a fixed contract |

There is one client and one login.

## 3. Goals

1. **The client knows what to do each trading day** from one screen, with the reason and the news behind it.
2. **Losses have hard limits** that neither the app nor a news item can loosen.
3. **No market uses real money without proof**: a passed backtest, 20 days on fake money and the client's approval come first.
4. **The bot never pretends.** What it shows as held is what the client really holds. When something is unknown, it says so.
5. **The daily work runs by itself**, and a failed day is noticed the same day.

Profit is not a goal we can promise. The current strategy fails its backtest (section 9).

## 4. Not in this version

| Not doing | Why |
| --- | --- |
| Real-money orders sent by the bot | No real broker is connected, and the strategy does not pass |
| A new or tuned strategy | Infrastructure first. The strategy comes after the fake-money run |
| Letting Claude decide or trade | A wrong or invented answer must not move money ([ADR 0002](adr/0002-rules-decide-claude-only-reports.md)) |
| Trading within the day | Signals use finished daily prices |
| Borrowed money and short selling | The loss could pass the money the client put in |
| Several clients or accounts | One client. Not needed now |
| Driving a broker's app by screen automation | Breaks easily and would need the client's account password |

## 5. Markets

| Market | Prices | Who places the order | Now |
| --- | --- | --- | --- |
| DSE and CSE shares | Exchange data | The client, in the broker's app | Fake money first |
| US shares | Alpaca | The bot | Alpaca paper account only |
| Crypto | Binance public prices | The bot | Fake money in our own book, no exchange account |

## 6. How a day works

1. After the market closes, the bot loads prices and checks that they are complete.
2. The strategy gives buy and sell signals. The money rules size each order or hold it back.
3. Claude looks for news of the last 7 days on trusted sites. Fixed rules turn the news into buy, warn or block.
4. The app shows the orders with the reason, the news and Claude's opinion.
5. The client places a local order, then answers in the app: bought, partly bought, or skipped.
6. The bot updates its book from the answer and values it every day.

## 7. Requirements

**P0** must work before the fake-money run counts as finished. **P1** comes before real money. **P2** is later.

### Orders and answers

| No | Requirement | Level |
| --- | --- | --- |
| R1 | Each order shows share, side, quantity, last price, reason and news | P0 |
| R2 | The client can answer placed, filled (also partly) or skipped, and correct the answer later | P0 |
| R3 | Sending the same answer twice changes nothing | P0 |
| R4 | No answer means not bought and not sold. A sell is signalled again while its rule still holds | P0 |
| R5 | A buy the money cannot cover is shown as "Low balance" with the cost of one share and the amount available. The bot does not count it as bought | P0 |
| R6 | Every screen with an order or an amount says "নকল টাকা" while the market uses fake money | P0 |

### Money rules

| No | Requirement | Level |
| --- | --- | --- |
| R7 | One order is at most 10% of the money, and at most 10 shares are held in a market | P0 |
| R8 | On a day with a 5% loss there are no new buys | P0 |
| R9 | At 20% below its highest value the bot stops and puts all shares on the sell list | P0 |
| R10 | With real money, buys never go above the client's capital limit. Lowering the limit sells nothing | P0 |
| R11 | The client changes the capital limit in the app, with the password. The app cannot change a loss limit | P0 |
| R12 | Fake money and real money never mix in one book | P0 |
| R13 | After days offline, the real book never counts an order the client was not told about | P0 |

### Stop

| No | Requirement | Level |
| --- | --- | --- |
| R14 | Stop silences buy and sell signals, for one market or all. Nothing is sold, and the app says so before and after | P0 |
| R15 | Stop can be undone for 30 seconds without a password. After that, resuming needs the password | P0 |
| R16 | After a 20% stop the client can resume with the password. The limit is then measured from that day's value | P0 |

### News

| No | Requirement | Level |
| --- | --- | --- |
| R17 | Only news from an allowed site, with a real link and at most 7 days old, counts | P0 |
| R18 | A trading halt, Z category, regulator action, audit problem, or default or fraud blocks a buy | P0 |
| R19 | News never blocks a sell, and good news never creates a buy | P0 |
| R20 | With fake money, a buy without checked news is still shown, marked as not checked | P0 |
| R21 | With real money, a buy without checked news is blocked until the lead decides otherwise | P1 |
| R22 | Claude's opinion is labelled "Claude-এর মত, ভুল হতে পারে". No rule reads it | P0 |

### Moving to real money

| No | Requirement | Level |
| --- | --- | --- |
| R23 | A market takes orders with real money only when every check for that mode passes. Otherwise it falls back and says why | P0 |
| R24 | The checks are: backtest passed for the current strategy, 20 days on fake money, client approval with a capital limit, limits set. For orders sent by the bot, also a legal opinion and a working order route | P0 |
| R25 | The client sees the checks and limits in the app, read only | P0 |

### Running and safety

| No | Requirement | Level |
| --- | --- | --- |
| R26 | The daily run, the news check, the backup and a watchdog start by themselves | P0 |
| R27 | A failed or missing run sends a message the same day | P0 |
| R28 | The app always shows when the bot last ran, and never shows old data as new | P0 |
| R29 | A crash in the middle of a run changes nothing | P0 |
| R30 | A backup is made every night and proved by restoring it | P0 |
| R31 | Logging in needs the password. Repeated wrong passwords lock that address for a while | P0 |
| R32 | Logging out also cancels the token on the server | P1 |
| R33 | No key or password is in the repository, the app, a log or a notification. Notifications show no amounts | P0 |

### Later (P2)

A better strategy, a real broker for US shares, a broker connection for DSE and CSE if one offers it, more than one client.

## 8. How we know it works

The first group comes from decisions already made. The second is **proposed** and needs the lead's yes.

| Measure | Target | When |
| --- | --- | --- |
| Rehearsal | Every box of task J1 ticked | 5 trading days |
| Fake-money run | 20 counted days for a market | Before any real money |
| Backtest | Passes all three gates for the strategy in use | Before any real money |
| Orders the client was never told about, counted in the real book | 0 | Always |
| *Proposed:* daily runs finished by 15:30 Dhaka time | 19 of 20 | Fake-money run |
| *Proposed:* failed runs with a message the same day | All | Fake-money run |
| *Proposed:* orders the client answered before they expired | 8 of 10 | Rehearsal |

## 9. Where the strategy stands

`sma_20_50` on DSE, 2025-03-19 to 2026-12-23, run on 2026-12-29: **FAIL**.

| | Trades | Result | Holding the shares |
| --- | --- | --- | --- |
| Whole period | 115 | -3.59% | +1.05% |
| First part | 79 | -10.68% | -1.69% |
| Unseen last six months | 36 | +7.94% | -2.95% |

The good last part is 36 trades and follows a clear loss, so it is not proof. The backtest does not cover news.

## 10. Risks

| Risk | What we do |
| --- | --- |
| The strategy loses money | Real money stays closed until the backtest and the fake-money run pass |
| The client forgets to answer, so the book is wrong | Unanswered means not bought, late answers correct the book |
| Claude invents or misses news | Links are checked against the real search results. News can only stop a buy |
| Price data is late, wrong or missing | Each date is checked. A bad date is skipped and named |
| Fake-money results look better than real ones | Alpaca paper leaves out price slippage, dividends and regulatory fees. We say so in the result |
| After Stop, a falling share gives no warning | The app says so. See question 3 |

## 11. Open questions

| No | Question | Who | Needed before |
| --- | --- | --- | --- |
| 1 | How much fake money should a market start with? It is 100,000 now. Suggested: what the client would really put in | Lead, client | Fake-money run |
| 2 | With real money, may a buy go through when the news check failed? | Lead | Real money |
| 3 | Should Stop still show a sell warning once the money is real? Today it silences both | Lead | Real money |
| 4 | Do DSE prices for the day arrive before 15:00? If not, no day counts toward the 20 | Lead | Fake-money run |
| 5 | Android or iPhone? | Client | P6 |
| 6 | Who pays for the Claude API, the server and the domain? | Client | L7, P7 |
| 7 | May this repository stay public? | Client | Now |
| 8 | Which rules apply to the client in each market? Needs a qualified lawyer | Client | Real money |
| 9 | Will Alpaca accept the client for a real account? | Client | Real US orders |

## 12. Order of work

1. Infrastructure, on fake money: tasks L1 to L10 and P1 to P7.
2. Rehearsal, 5 trading days (J1).
3. Fake-money run, 20 counted days.
4. Better strategy, then backtest and fake-money run again.
5. Real money, one market at a time.

There is no fixed date for any step.
