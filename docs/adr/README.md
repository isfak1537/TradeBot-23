# Decisions (ADR)

One file for each decision that shapes how the system is built: why we had to decide, what we chose, what we did not choose, and what follows.

| No | Decision | Status |
| --- | --- | --- |
| [0001](0001-one-core-with-plugins.md) | One bot core, one plug-in per market | Accepted |
| [0002](0002-rules-decide-claude-only-reports.md) | Rules decide, Claude only reports news | Accepted |
| [0003](0003-python-and-cron-no-n8n.md) | Plain Python and cron, no n8n | Accepted |
| [0004](0004-four-modes-behind-a-gate.md) | Four modes behind a gate, fake money first | Accepted |
| [0005](0005-client-places-local-orders.md) | The client places DSE and CSE orders | Accepted |
| [0006](0006-app-and-server-instead-of-telegram.md) | A mobile app with one server, instead of Telegram | Accepted |
| [0007](0007-postgresql.md) | PostgreSQL 18 instead of SQLite | Accepted |
| [0008](0008-paper-book-and-real-book.md) | One paper book and one real book per market | Accepted |
| [0009](0009-real-book-only-what-the-client-knew.md) | The real book counts only orders the client received | Accepted |
| [0010](0010-alpaca-for-us-shares.md) | Alpaca for US shares | Accepted |
| [0011](0011-binance-prices-own-fake-money.md) | Binance prices and our own fake money for crypto | Accepted |
| [0012](0012-stop-silences-both-sides.md) | Stop silences buy and sell signals | Accepted, to be looked at again before real money |
| [0013](0013-one-server-machine.md) | Bot, database and server on one machine | Proposed, to be decided in task P7 |
| [0014](0014-broker-fills-feed-the-book.md) | What feeds a book depends on the market, not on the mode | Accepted |
| [0015](0015-bonus-shares-are-stored-events.md) | Bonus shares are stored events, entered by the lead | Accepted |

## Rules

- The team lead accepts a decision. An agent may only propose one.
- An accepted file is not rewritten. If we change our mind, a new file replaces it, and the old one gets the status "Replaced by" with the new number.
- Copy the headings of any file here for a new one, and take the next number.
- Product rules belong in [`../PRD.md`](../PRD.md), tasks in [`../AGENT_TASKS.md`](../AGENT_TASKS.md), the app contract in [`../API.md`](../API.md).
