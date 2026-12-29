# 0001. One bot core, one plug-in per market

Status: Accepted  
Date: 2026-12-24

## Why we had to decide

We trade in three kinds of market: local shares, US shares and crypto. Each has its own prices, trading days, settlement and price limits. The money rules are the same everywhere.

## Decision

One shared core holds the strategy step, the book, the money rules and the checks. Each market is a plug-in that brings prices and market rules.

## Other options

| Option | Why not |
| --- | --- |
| A separate bot per market | Every fix to a money rule would be made three times, and one copy would be forgotten |
| An existing crypto bot such as Freqtrade for everything | Made for crypto exchanges. It does not know DSE and CSE settlement, price limits or Z category |

## What follows

- A money rule is written and tested once.
- The backtest and the daily run share the same code, so a backtest tests what really runs.
- A market with unusual rules may need a change in the plug-in interface.
