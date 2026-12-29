# 0011. Binance prices and our own fake money for crypto

Status: Accepted  
Date: 2026-12-28

## Why we had to decide

There is no Binance account yet, and the fake-money run should not wait for one.

## Decision

Daily prices come from Binance public data, which needs no account and no key. Fake money stays in our own book. No Binance order code is written in this phase.

## Other options

| Option | Why not |
| --- | --- |
| Binance test network | Its prices can differ from the real market, so the fake-money result would mean less |
| Leave crypto out for now | Its plug-in shares the core, so building it late would find problems late |

## What follows

- Nothing in crypto can touch real money.
- Sending orders is not tested for crypto. That needs a new decision before real money.
