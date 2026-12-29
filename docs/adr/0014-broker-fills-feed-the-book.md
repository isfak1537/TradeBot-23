# 0014. What feeds a book depends on the market, not on the mode

Status: Accepted  
Date: 2026-12-29

## Why we had to decide

A market with a broker has real fills, also on fake money. The real book of a market without a broker was fed by the
client's answers in `alert` and by simulated fills in `live`, so a mode change could lose or invent a holding.

## Decision

- Without a broker, the real book is always fed by the client's answers, in `alert` and in `live`.
- With a broker, the paper book and the real book are always fed by the broker's fills. There is no simulated fill.
- "With a broker" is what the plug-in says (`has_broker`), never whether a key is there.
- Paper books without a broker, and the backtest, are as before.

## Other options

| Option | Why not |
| --- | --- |
| Decide by mode, as before | A correction after `alert`, `live`, `alert` would not reach the book |
| Decide by whether the key is set | A lost key would turn broker fills into invented ones |
| Reuse `paper_confirm` for broker books | The run would not count as a paper day and would be called a rehearsal |

## What follows

- A market with a broker needs the broker to be readable for its daily run; otherwise the run changes nothing.
- Such a paper book can differ from the broker after a split, so `run.py repair` exists.
- A paper account pays no dividends and charges no regulatory fees; the results leave both out.
