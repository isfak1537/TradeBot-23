# Multi-market trading bot

One shared core with a plug-in per market. Every market starts in `off` mode.

## Commands (run inside this folder)

    python run.py status              # every market, its mode and last backtest
    python run.py backtest dse        # backtest the market's strategy and save the report
    python run.py checks dse          # show the six live checks and the mode the bot will really use
    python run.py daily dse           # one daily run (after the close) in the configured mode
    python -m unittest tests.test_core

## Modes (config/markets.json, "mode")

off: nothing · paper: fake money · alert: real decisions, a person places orders · live: bot sends orders

`alert` needs four checks to pass: backtest, paper run, client approval with a capital limit, limits armed.
Otherwise the bot runs in paper and says why.

`live` is used only when all six checks pass: backtest passed for the current strategy code, paper run long
enough, client approval with a capital limit, legal opinion, order route and keys ready, limits armed.
Otherwise the bot falls back to alert if its four checks pass, or to paper, and says why.

## Files

- config/markets.json: market settings (fees, limits, mode)
- config/approvals.json: edited only by the client
- config/z_category.txt: Z category codes to exclude
- records/tradebot.db: reports, orders, paper days, state (SQLite)
- Telegram: TG_TOKEN and TG_CHAT from the environment or a .tg file (KEY=VALUE lines); never share them
