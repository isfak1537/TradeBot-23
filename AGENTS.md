# Instructions for coding agents

TradeBot-23 is a rule-based trading bot. A shared core decides, a plug-in per market brings data and rules,
a FastAPI server is the only door for the mobile app. Every market runs on fake money for now.

Read this file, `CONTRIBUTING.md`, `docs/API.md` and your task in `docs/AGENT_TASKS.md` before you write code.

## Current phase: infrastructure only

- Do not add, change or tune anything in `strategies/`. The current strategy fails its backtest and stays as it is.
- No broker API exists yet. Build the place for it and a fake broker, never a guessed real one.
- Every market in `config/markets.json` stays `off` or `paper`. Never set `alert` or `live`.
- Do not weaken a check in `core/gate.py`.

## Safety rules that never change

1. Claude (the news advisor) only reports news in a fixed format. It never decides and never places an order.
2. The app never holds an API key, never changes a loss limit and never turns a market `live`.
3. Stop blocks new buys. It does not sell anything. Sell signals continue.
4. A sell is never blocked by news.
5. If something is unknown, the bot does the safer thing and says why. It never fails silently.

## Secrets

- Never ask for, print, read, create or commit a real key, password or token.
- Never open `.env`, `.tg` or a service-account file. Tell the human the exact name to fill in and stop there.
- Add only empty names to `.env.example`.
- Tests never use the network or a real key.

## Git

- Never push to `main`. Never force-push. Never merge or approve a pull request. Only @isfak1537 merges.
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

- Lead's Mac: `../.venv/bin/python -m unittest discover -s tests`
- Windows: `.venv\Scripts\python -m unittest discover -s tests`

If `config/approvals.json` is missing, copy it from `config/approvals.example.json`. Never commit it.
Code must work on Linux, macOS and Windows: use `os.path` or `pathlib`, open text files with `encoding="utf-8"`,
and close SQLite connections.
