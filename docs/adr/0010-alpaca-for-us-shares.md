# 0010. Alpaca for US shares

Status: Accepted  
Date: 2026-12-28

## Why we had to decide

US shares need a broker with an interface for orders and a test account that works like the real one.

## Decision

Alpaca. For now only its paper account, and the code allows only the paper address.

## Other options

| Option | Why not |
| --- | --- |
| Interactive Brokers | Its test account for programs needs an approved and funded real account first |
| Binance US stocks | We found an order interface but no test mode |

## What follows

- The same interface serves the paper and the real account, so little code changes later.
- Paper results leave out price slippage, dividends and regulatory fees.
- Alpaca accounts can borrow. Our rules never use borrowed money.
- It is not confirmed that Alpaca accepts the client for a real account. If not, only the broker adapter changes.
