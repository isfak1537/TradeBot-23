# 0015. Bonus shares are stored events, entered by the lead

Status: Accepted  
Date: 2026-12-30

## Why we had to decide

A DSE or CSE share falls by about the bonus ratio on the first day without the entitlement. The book then shows a loss
that did not happen, a sell signal or the kill switch may follow, and the new shares are missing for weeks.

## Decision

- The lead enters each bonus by hand after the BSEC consent. The event is stored in the database and never deleted.
- The book keeps the event, not a number typed by hand. The shares owed are worked out from all shares owned before the
  first day, earlier bonus shares included, arrived or not. Fractions are left out.
- They count in the value at once, cannot be sold until they arrive, and leave the total cost unchanged.
- Earlier prices are adjusted in memory only, for signals and backtests.
- Cash dividends follow later on the same base. Rights issues and splits are not built and are refused.

## Other options

| Option | Why not |
| --- | --- |
| Read the events from the DSE news by code | A wrong reading would change holdings and loss limits without a person seeing it |
| Change the prices in the cache files | A cancelled or wrong event could not be undone, and orders need the real prices |
| Keep only the new share count in the book | A late or corrected fill could not change it, and a repeated run could add it twice |

## What follows

- A missed or late entry shows a false loss until it is entered.
- Every machine needs `python run.py migrate` once, and its own copy of the events.
