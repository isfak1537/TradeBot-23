# Working on TradeBot-23

## Rules

1. Nobody pushes to `main`. Every change goes through a pull request.
2. The team lead (@isfak1537) approves every pull request before it is merged.
3. All tests must pass on Linux and Windows.
4. One pull request does one job. Keep it small.
5. Code that touches money or orders needs a test.
6. `docs/API.md` changes only with the team lead's approval. The lead tells the partner about every change.
7. Never commit a key, password, token, `.env` or `config/approvals.json`.

If a key is ever pushed, cancel it at once and make a new one. Deleting the commit is not enough.

## Branch names

`feat/...` new work, `fix/...` bug fix, `chore/...` setup, `docs/...` documents

## Start a task

    git switch main
    git pull
    git switch -c feat/short-name

## Before a pull request

    python -m unittest discover -s tests
