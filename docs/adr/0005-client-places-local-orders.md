# 0005. The client places DSE and CSE orders

Status: Accepted  
Date: 2026-12-28

## Why we had to decide

We have no broker interface that lets a program send orders to DSE or CSE.

## Decision

For local shares the bot shows the order, the client places it in the broker's app, and then tells our app what really happened. Only that answer changes the holdings. The code keeps an empty place for a broker connection (task L6).

## Other options

| Option | Why not |
| --- | --- |
| Control the broker's app by screen automation | Breaks with every update, needs the account password and can place a wrong order |
| Assume that every order was filled | The book would show shares the client does not have |

## What follows

- The client must answer, or the order counts as not bought.
- Part-fills and late answers must work.
- A broker connection can be added later without changing the strategy.
