# 0003. Plain Python and cron, no n8n

Status: Accepted  
Date: 2026-12-28

## Why we had to decide

The steps of a day must run in order and on time. n8n could draw and run them as a workflow.

## Decision

Python code runs the steps, and cron on the server starts them.

## Other options

| Option | Why not |
| --- | --- |
| n8n for the whole workflow | The money logic would sit in a second system without our tests, and that system needs its own updates, login and keys |
| n8n only for the timing | One more service to keep alive for something cron already does |

## What follows

- Everything is in one repository, tested and reviewed in the same way.
- There is no picture of the workflow to click through. The run history is in the database.
- We must build the watchdog ourselves (task L10).
