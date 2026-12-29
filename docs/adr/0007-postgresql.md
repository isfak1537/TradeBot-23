# 0007. PostgreSQL 18 instead of SQLite

Status: Accepted  
Date: 2026-12-28

## Why we had to decide

The bot and the server use the same data at the same time. The server must not be able to change the book.

## Decision

PostgreSQL 18, through `psycopg` 3 and plain SQL, with numbered migrations. Three database users: one for migrations, one for the bot, one for the server. One daily run is one transaction.

## Other options

| Option | Why not |
| --- | --- |
| SQLite | Simple, but it is one file with no users, so nothing would stop the server from writing to the book |
| An ORM | Hides the SQL that decides about money, for a small number of tables |

## What follows

- The database itself refuses a change to the book by the server.
- A crash in the middle of a run changes nothing.
- Every machine that runs the bot needs PostgreSQL (`docs/DATABASE_SETUP.md`).
- Positions are saved as a list, because `jsonb` does not keep the order of names and the order decides the sells.
