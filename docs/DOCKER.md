# Docker: one database for the bot and the website

`compose.yaml` starts PostgreSQL 18, creates the tables and serves the website from that database. The bot runs in the
same setup, so what it writes is what the website shows.

**Docker does not share data between two computers.** Each computer that runs this gets its own database. To work on
the same data, run it on **one** computer and let the other connect to it (see the end).

This is for development and the rehearsal. It is not the server setup (`docs/DEPLOY.md`): there is no HTTPS.

## Once

1. Install Docker Desktop (Windows, Mac) or Docker Engine with Compose (Linux).
2. Copy `.env.example` to `.env`. Fill in the four passwords with long random values (letters and digits), and also
   `APP_USERNAME` and `APP_LOGIN_SECRET` (32 or more random bytes). This makes one value:

        docker run --rm python:3.13-slim python -c "import secrets; print(secrets.token_hex(32))"

   `.env` is never in git. Do not send it in a chat.
3. Make the client's password hash and put it in `APP_PASSWORD_HASH`, in single quotes (it has `$` signs):

        docker compose run --rm --build --no-deps web python -m server.make_hash

4. Copy `config/approvals.example.json` to `config/approvals.json`.
5. Build the website (Flutter 3.50.4), inside `app/`:

        flutter build web --release --no-web-resources-cdn

The passwords are set when the database is first created. Changing `.env` later does not change them.

## Every day

    docker compose up -d --build      # database, tables, website on http://localhost:8000
    docker compose run --rm bot status
    docker compose run --rm bot daily dse
    docker compose down               # stop; the data is kept

Any `run.py` command works after `docker compose run --rm bot`. The bot reads `config/` from your folder, so a market
runs only if its `mode` there says so. Use `--build` after each update of the code. It also updates the tables.

`docker compose down -v` **erases the database.**

## Not included

- No schedule: start the bot's commands yourself, or from your computer's scheduler.
- No `run.py backup` (the image has no `pg_dump`). The database container has it:

        docker compose exec db pg_dump -U postgres -Fc -f /tmp/tradebot.dump tradebot
        docker compose cp db:/tmp/tradebot.dump ./backups/tradebot.dump

- Behind Docker every browser has the same address, so five wrong passwords lock the login for everyone for 15 minutes.
- Tests do not use this database. Never point `TEST_DATABASE_URL` at it: tests erase tables.

## Two people, one database

Both ports are open to the computer that runs Docker only. Do not open them to a network or the internet.
The other person connects through SSH (the computer that runs Docker needs an SSH server and a key for them):

    ssh -L 8000:127.0.0.1:8000 -L 5433:127.0.0.1:5433 USER@HOST

Then `http://localhost:8000` is the shared website, and a bot on their own computer can use the shared database:
`DATABASE_URL=postgresql://tradebot_bot@localhost:5433/tradebot`, with the password in `.pgpass` or `pgpass.conf`.
Their code must have the same migrations. **Only one bot may run** the daily commands for a market.

The SSH way has not been tried yet. A rented server that both can reach is a separate decision (issue #42).
