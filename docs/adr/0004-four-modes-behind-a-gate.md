# 0004. Four modes behind a gate, fake money first

Status: Accepted  
Date: 2026-12-24

## Why we had to decide

The bot must be built for real money without risking any before it has proved itself.

## Decision

Each market has a mode: `off`, `paper`, `alert` (a person places real orders) or `live` (the bot sends them). A gate runs its checks before every run. If a check fails, the market falls back to a safer mode and says why. The app can never change the mode.

## Other options

| Option | Why not |
| --- | --- |
| One switch between fake and real | One wrong click is enough to lose money |
| Go straight to a small amount of real money | The strategy fails its backtest, so even a small amount is a likely loss |

## What follows

- A changed strategy file closes the gate again until a new backtest passes.
- The 20 days on fake money start again after a strategy change.
- No market can use real money today, because the backtest fails.
