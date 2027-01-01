# Multi-market trading bot

One shared core with a plug-in per market. Every market starts in `off` mode.

What we build and why: `docs/PRD.md`. Why it is built this way: `docs/adr/`.

## Commands (run inside this folder)

    python run.py migrate             # create or update the database tables (after every update)
    python run.py status              # every market, its mode and last backtest
    python run.py backtest dse        # backtest the market's strategy and save the report
    python run.py checks dse          # show the six live checks and the mode the bot will really use
    python run.py daily dse           # one daily run (after the close) in the configured mode
    python run.py limit dse 5000      # the lead sets the capital limit, until the app can
    python run.py stop dse            # silence the signals of one market, or of all: stop all
    python run.py resume dse          # undo a stop (30 seconds), or start again after a stop or the loss limit
    python run.py remind dse          # write a reminder for orders that still have no answer
    python run.py execute us          # markets with a broker: send the day's orders, look after the open ones
    python run.py broker-check us     # try the Alpaca paper keys; asks before its one test order
    python run.py repair us           # the lead: make the paper book agree with the broker (split or mismatch)
    python -m unittest discover -s tests

The bot needs PostgreSQL 18. Set it up once, with the commands for Mac, Windows and the server, in
`docs/DATABASE_SETUP.md`. With Docker, for the database, website and bot together: `docs/DOCKER.md`.

## Stop

Stop silences buy and sell signals and **sells nothing**. Look after the shares you hold yourself.

Messages for the client are saved in the database and printed. Nothing is sent to a phone yet.

## Modes (config/markets.json, "mode")

off: nothing · paper: fake money · alert: real decisions, a person places orders · live: bot sends orders

`alert` needs four checks to pass: backtest, paper run, client approval with a capital limit, limits armed.
Otherwise the bot runs in paper and says why.

`live` is used only when all six checks pass: backtest passed for the current strategy code, paper run long
enough, client approval with a capital limit, legal opinion, order route and keys ready, limits armed.
Otherwise the bot falls back to alert if its four checks pass, or to paper, and says why.

## Files

- config/markets.json: market settings (fees, limits, mode)
- config/approvals.json: edited only by the client. The capital limit is not in it; it is in the database
- config/z_category.txt: Z category codes to exclude
- PostgreSQL database `tradebot`: what each table holds is in docs/DATA.md; setup in docs/DATABASE_SETUP.md
- core/migrations/: the database tables, as numbered SQL files

## Server (for the app)

A FastAPI server is the only door the website uses. Its paths are in `docs/API.md`. With `TRADEBOT_DATA=fake` it serves
invented data. With `TRADEBOT_DATA=real` it reads and answers from the bot's PostgreSQL database (`docs/DATABASE_SETUP.md`).

Settings come from the environment (names are in `.env.example`; never put a value in git):

- `TRADEBOT_DATA`: `fake` or `real`. Without it the server refuses to start.
- `API_DATABASE_URL`: only for `real`. The PostgreSQL address for the database user `tradebot_server`. The server refuses to start with any other user, and never prints this value.
- `APP_USERNAME`: the client's login name.
- `APP_PASSWORD_HASH`: an Argon2 hash of the password (12 to 256 characters). Make it with `server.make_hash` (it asks for the password and prints only the hash).
- `APP_LOGIN_SECRET`: 32 or more random bytes (see below for one way to make it).

Every command below uses the Python inside `.venv` by its full path. A bare `python` may be a different Python
without the packages and fails with "No module named 'argon2'".

**Once, to create `.venv` and install the packages** (inside this folder):

Windows (PowerShell):

    python -m venv .venv
    .venv\Scripts\python -m pip install -r requirements.txt

Mac or Linux:

    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt

**Start the server.**

Windows (PowerShell, inside this folder):

    $env:TRADEBOT_DATA = "fake"
    $env:APP_USERNAME = "client"
    $env:APP_PASSWORD_HASH = (.venv\Scripts\python -m server.make_hash)
    $env:APP_LOGIN_SECRET = (.venv\Scripts\python -c "import secrets; print(secrets.token_hex(32))")
    .venv\Scripts\python -m uvicorn server.app:create_app_from_env --factory

Mac or Linux (same idea):

    export TRADEBOT_DATA=fake APP_USERNAME=client
    export APP_PASSWORD_HASH="$(.venv/bin/python -m server.make_hash)"
    export APP_LOGIN_SECRET="$(.venv/bin/python -c 'import secrets; print(secrets.token_hex(32))')"
    .venv/bin/python -m uvicorn server.app:create_app_from_env --factory

It listens on `127.0.0.1:8000` only. Check it: open `http://127.0.0.1:8000/health`. Login is `POST /v1/login`.
The server logs no password, token or request body. The values you set last only for that terminal window.
Five failed logins in 15 minutes lock that client address (IPv6: its /64; others are not affected). For a real
server, with HTTPS in front, follow [docs/DEPLOY.md](docs/DEPLOY.md).

Tests for the server: `.venv\Scripts\python -m unittest tests.test_server` (Windows) or `.venv/bin/python -m unittest tests.test_server` (Mac, Linux).

## Website (for the client's computer or phone browser)

The website is written in Flutter, in `app/`. How to run its tests and build it is in `app/README.md`. It needs Flutter 3.50.4 and no internet for the tests.
