# Lead side: the bot (L1 to L10)

Owner: Ishfaq (`@isfak1537`). He also reviews and merges every pull request.
Source of truth for the tasks: `docs/AGENT_TASKS.md`. This file only puts them in order and says when each side waits.
The partner side is in `docs/PARTNER_SIDE.md`. Nothing in this file changes Ishfaq's plan: it is a reading of it.
Last updated: 2026-12-28.

## What this side builds

The bot gets prices, calculates, picks candidates, checks the client's limits and the news, and writes everything to PostgreSQL.
For local markets (DSE, CSE) the client places the order in their own broker app. For global markets the bot sends the order, to a fake broker for now.
Everything runs on fake money in this phase. No real broker and no new strategy yet.

## Tasks in order

Do one at a time. Each has its own branch and pull request, and the next starts after the previous is merged.

| Task | Branch | What | Needs first | Ishfaq must provide |
| --- | --- | --- | --- | --- |
| L1 | `fix/capital-limit` | Client's capital limit (pull request #5 is open) | nothing | nothing |
| L2 | `feat/separate-books` | Fake and real money in separate books | L1 | nothing |
| L3 | `fix/missed-days` | Catch up days the bot was off | L2 | nothing |
| L4 | `feat/database` | PostgreSQL and its tables, `docs/DATA.md` | L3 | PostgreSQL 18 on the Mac |
| L5 | `feat/stop-and-outbox` | Stop flag and message outbox | L4 | nothing |
| L6 | `feat/broker-interface` | Empty broker place and a fake broker | L4 | nothing |
| L7 | `feat/news` | Claude news, suggestion and decision rule | L5 | Claude API key |
| L8 | `feat/confirmations` | Client's answer changes the holdings | L5, L7 | nothing |
| L9 | `feat/global-plugin` | US shares on Alpaca paper, crypto prices from Binance | L6 | Alpaca paper account and key |
| L10 | `feat/schedule` | Schedule, watchdog, backup | L8 | nothing |

Money first: L1 to L3 make the money maths right, then L4 onwards builds on top.

## Where each side waits

| Moment | Who waits | For what |
| --- | --- | --- |
| Raian opens a P pull request | Ishfaq | Nothing blocks his own L work, but Raian cannot start the next P task until Ishfaq reviews and merges |
| Ishfaq opens an L pull request | Ishfaq | Raian reviews it, then Ishfaq merges. His own pull request is merged by him after Raian looks |
| L4 merged | Raian's P5 | L4 writes `docs/DATA.md`, which P5 must read |
| L5 merged | Raian's P5 | P5 needs the stop flag and message outbox |
| L10 merged | Raian's P7 | The server machine steps need the schedule and backup |
| Ishfaq wants to change `docs/API.md` | Both | He tells Raian first. Raian pulls `main`, reads it again, and says what changes for the task in progress. Nobody edits it alone |
| Raian needs an API change | Raian | Stops and asks Ishfaq |
| L10 and P7 both merged | Both | 5-day rehearsal (J1) together |

If there is no conflict (P1 to P4 against L1 to L10) both sides work at the same time. Neither waits for the other except at the rows above.

## Things Ishfaq must put in place himself

- PostgreSQL 18 on the Mac before L4.
- A Claude API key before the first real run of L7, and a hand check of 10 shares.
- A free Alpaca paper account and its key before the real paper order of L9.
- The `news_unchecked` value for each market. The agent never sets it.
- Who pays for Claude API, the VPS and the domain (with the client).

## Before any real money (not this phase)

Ishfaq sets `news_unchecked`, a strategy passes the backtest, and a real broker is connected. Until then every market stays `off` or `paper`.

## Progress (recorded from GitHub, not edited by the partner)

| Task | Status | Pull request |
| --- | --- | --- |
| L1 | Pull request open | #5 |
| L2 to L10 | Not started | - |

Merged so far on `main`: #1 alert gate, #2 repo rules and tasks, #3 approved decisions, #4 low balance, capital limit and safety in the API.
