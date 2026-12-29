# 0009. The real book counts only orders the client received

Status: Accepted  
Date: 2026-12-29

## Why we had to decide

When the bot was off for some days, it catches up on each missed date. A signal from a missed day never reached the client.

## Decision

The paper book catches up fully. In the real book, orders sent before the pause still count. Signals from missed days are only listed as "not sent to you". Sells from the 20% stop are shown first and count only after that.

## Other options

| Option | Why not |
| --- | --- |
| Catch up the real book like the paper book | It would show shares the client never bought, and drop shares the client still holds |
| Skip missed days completely | The value, the loss limits and the settlement days would be wrong |

## What follows

- The two books can differ after a pause, on purpose.
- A sell from a missed day is signalled again only if its rule still holds.
- After a gap of about three to four months a real book with shares stops, until the lead restarts it (task L8).
