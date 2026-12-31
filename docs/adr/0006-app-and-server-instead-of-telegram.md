# 0006. A mobile app with one server, instead of Telegram

Status: Accepted. The phone app is replaced by a website, see 0015  
Date: 2026-12-28

## Why we had to decide

The first version sent its report to Telegram. The client needs to answer orders, stop the bot and see holdings, not only read messages.

## Decision

A Flutter app for the client, and a FastAPI server as the only door between the app and the data. `docs/API.md` is the contract. The app holds no key, cannot change a loss limit and cannot turn a market `live`.

## Other options

| Option | Why not |
| --- | --- |
| Telegram bot | Fine for messages, poor for screens, and trading data would pass through another company's chat |
| App talks to the database directly | The app would hold a database login that anyone could take out of it |

## What follows

- Server and app can be built on invented data while the bot is still being built.
- We must run a server with HTTPS and look after logins.
- Telegram code is removed in task L5.
