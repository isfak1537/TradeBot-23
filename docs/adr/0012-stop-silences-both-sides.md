# 0012. Stop silences buy and sell signals

Status: Accepted, to be looked at again before real money  
Date: 2026-12-28

## Why we had to decide

The client needs one button that makes the bot quiet. The question was whether sell signals should still come.

## Decision

Stop silences both. Nothing is sold, and the client looks after the shares held. It can be undone for 30 seconds. After that, resuming needs the password.

## Other options

| Option | Why not |
| --- | --- |
| Stop only buys | Safer for shares already held, but "stopped" would not mean stopped |
| Stop and sell everything | Turns a pause into a forced sale at a bad moment |

## What follows

- While stopped, a falling share gives no warning. The app must say this before and after.
- The book is still valued every day while stopped.
- Before real money we decide if a sell warning should still be shown (PRD, question 3).
