# 0008. One paper book and one real book per market

Status: Accepted  
Date: 2026-12-29

## Why we had to decide

State was saved once per market, so shares bought with fake money would have appeared among the real ones. A first plan had one book for each mode.

## Decision

Each market has two books: paper and real. `alert` and `live` share the real one, because in both the shares and the money are real.

## Other options

| Option | Why not |
| --- | --- |
| One book per market | Mixes fake and real shares |
| One book per mode | The gate can move `live` down to `alert` by itself. The bot would then lose sight of shares the client holds |

## What follows

- Moving between `alert` and `live` keeps the shares.
- If a run uses the paper book while the real book holds shares, the report warns that they are not being watched.
- The real book saves how much money the client gave, so added money never looks like profit.
