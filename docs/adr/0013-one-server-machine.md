# 0013. Bot, database and server on one machine

Status: Proposed, to be decided in task P7  
Date: 2026-12-29

## Why we had to decide

The bot, the database and the API server must run every day without a personal computer being on.

## Decision

One rented Linux server runs all three. PostgreSQL listens only inside that machine. Only HTTPS and SSH are open to the outside.

## Other options

| Option | Why not |
| --- | --- |
| A hosted database such as Neon | Less to look after, but the data leaves our machine and a lost connection stops the run |
| A personal computer | A closed lid or a power cut means a missed day |

## What follows

- One machine to secure, update and back up.
- If it fails, everything stops, so backups are copied off it and an outside check watches it.
- First we must check that DSE prices load from that server's country.
