# Instructions for coding agents

TradeBot-23 is a rule-based trading bot. A shared core decides, a plug-in per market brings data and rules,
a FastAPI server is the only door for the mobile app. Every market runs on fake money for now.

Read this file, `CONTRIBUTING.md`, `docs/API.md` and your task in `docs/AGENT_TASKS.md` before you write code.

## Current phase: infrastructure only

- Do not add, change or tune anything in `strategies/`. The current strategy fails its backtest and stays as it is.
- Brokers: DSE and CSE have no broker API yet. Global stocks use Alpaca, paper account only. Crypto uses Binance prices with our own fake money, no key.
- Never write code that can send an order to a real-money account. Never guess a broker API: read its current official docs.
- Every market in `config/markets.json` stays `off` or `paper`. Never set `alert` or `live`.
- Do not weaken a check in `core/gate.py`.

## Database: PostgreSQL 18

- The bot and the server share one PostgreSQL database, through `psycopg` 3 and plain SQL. SQL lives only in `core/records.py` and `core/migrations/`.
- Setup is in `docs/DATABASE_SETUP.md`. Never connect to, change or drop a database or user that is not named `tradebot...`.
- Connection details come from the environment, never from code. Values always go in as query parameters.
- Tests may clear tables only in a database whose name both starts with `tradebot` and ends with `_test`. Any other name stops the run.

## Safety rules that never change

1. Claude (the news advisor) reports news in a fixed format and may add a short suggestion for the client to read.
   Code never uses the suggestion. Claude never decides and never places an order.
2. The app never holds an API key, never changes a loss limit and never turns a market `live`.
   The client may change only the capital limit from the app, with the password.
3. Stop silences buy and sell signals and sells nothing. Say this clearly wherever Stop appears.
4. A sell signal is never blocked by news.
5. If something is unknown, the bot does the safer thing and says why. It never fails silently.

## Secrets

- Never ask for, print, read, create or commit a real key, password or token.
- Never open `.env`, `.tg` or a service-account file. Tell the human the exact name to fill in and stop there.
- Add only empty names to `.env.example`.
- Tests never use the internet or a real key. The only service they may use is the local test database.

## Git

- Never push to `main`. Never force-push. Never merge or approve a pull request. Only @isfak1537 merges, except that
  the partner may merge the partner's own pull request after @isfak1537 approves it.
- One task, one branch, one pull request. Start from an up-to-date `main`.
- Do not edit files outside your task's folders. If you must, say so in the pull request.
- `docs/API.md` is a contract. If the task needs a change there, stop and ask first.
- Fill every section of `.github/pull_request_template.md`. Tick a box only if you checked it.

## How to work

1. Read the code you will change. If the task and the code disagree, stop and say so.
2. Write the failing test first, see it fail, then write the code.
3. Run all tests. Show the real output. Never claim a pass you did not see.
4. Keep it small and plain. No new dependency without a reason in the pull request. Pin the exact version.
5. Finish with: what changed, what you tested, what you did not test, what the human must do.

## Commands

Tests, with the virtual environment's Python:

- Lead's Mac: `TEST_DATABASE_URL=postgresql:///tradebot_test ../.venv/bin/python -m unittest discover -s tests`
- Windows: `.venv\Scripts\python -m unittest discover -s tests` (database tests run only with `TEST_DATABASE_URL` set)

If `config/approvals.json` is missing, copy it from `config/approvals.example.json`. Never commit it.
Code must work on Linux, macOS and Windows: use `os.path` or `pathlib`, open text files with `encoding="utf-8"`,
and close database connections.
