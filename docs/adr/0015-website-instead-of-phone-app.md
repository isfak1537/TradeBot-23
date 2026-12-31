# 0015. A website instead of a phone app

Status: Accepted  
Date: 2026-12-30  
Replaces the app part of 0006. The one server and `docs/API.md` stay.

## Why we had to decide

The client will use TradeBot on a computer and on a phone. Two phone builds and Firebase are more work than one website.

## Decision

The Flutter code in `app/` is built as a website. The FastAPI server serves it from the same address as the API. The Android and iPhone folders, Firebase and the notification sender are removed.

## Other options

| Option | Why not |
| --- | --- |
| Keep the phone app and add a website | Two things to build, test and release |
| A new website in another framework | Every screen and test written again |

## What follows

- No notifications. The client has to open the page. The bot still saves its messages in the database, and nothing sends them.
- The login token is kept in the browser, which is weaker than a phone's secure storage. It works for 8 hours at most.
- Using it from a phone needs a server with HTTPS.
- `POST /v1/devices` and its table stay, unused.
