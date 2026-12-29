# 0002. Rules decide, Claude only reports news

Status: Accepted  
Date: 2026-12-28

## Why we had to decide

News can make a good-looking buy a bad one. A language model can read news well, but it can also be wrong, invent a source or be misled by text on a page.

## Decision

The strategy and fixed rules make every decision. Claude reports news in a fixed format and may add a short opinion for the client to read. Code never reads the opinion. News can stop or mark a buy. It never creates a buy and never blocks a sell. A link that is not in the real search results is dropped.

## Other options

| Option | Why not |
| --- | --- |
| Claude decides and trades | Cannot be backtested, and one wrong answer moves money |
| No news at all | The bot would buy a share on the day its trading is stopped |

## What follows

- Every decision can be repeated and explained.
- If Claude cannot be reached, the bot still runs and says that the news was not checked.
- We keep a second paper book without news, to see if the news helps.
