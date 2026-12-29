# Database setup

The bot keeps everything in PostgreSQL 18. You do this once per machine.

Two databases:

| Database | For |
| --- | --- |
| `tradebot` | the bot's own data |
| `tradebot_test` | tests only. They erase it |

Three users:

| User | May do |
| --- | --- |
| `tradebot_owner` | owns `tradebot`, runs migrations |
| `tradebot_bot` | reads and writes what the bot needs, never deletes |
| `tradebot_server` | reads for the app's server, cannot change the book |

Database users belong to the whole PostgreSQL server. If other projects use the same server, create only the
`tradebot_` users and databases below, and change nothing else. If a user already exists, leave it as it is.

Never put a password in a command, a URL, `.env.example` or git. All commands run inside this folder and need no
activated environment. The program does not read `.env` files: set the variables in the terminal or the service.

## Mac

The commands use `../.venv`, the environment one folder up. If yours is inside this folder, use `.venv` instead.

1. PostgreSQL 18. If it already runs, skip this step and do not restart it.

        brew install postgresql@18
        brew services start postgresql@18

2. Packages:

        ../.venv/bin/python -m pip install -r requirements.txt

3. Users and databases:

        psql -d postgres -c "CREATE ROLE tradebot_owner LOGIN"
        psql -d postgres -c "CREATE ROLE tradebot_bot LOGIN"
        psql -d postgres -c "CREATE ROLE tradebot_server LOGIN"
        createdb -O tradebot_owner tradebot
        createdb tradebot_test

4. No password is needed if this Mac trusts local connections (the Homebrew default). Check:

        psql -w "postgresql:///tradebot?user=tradebot_bot" -c "select current_user"

   If it prints `tradebot_bot` without asking, local connections are trusted. To see the rules:

        psql -d postgres -c "select type, database, user_name, auth_method from pg_hba_file_rules"

   With `trust`, anyone using this Mac can log in as any database user. The users' rights then protect only against
   the program's own mistakes. If a password is asked instead, set one and save it as described for Windows, in
   `~/.pgpass` (`chmod 600 ~/.pgpass`).

5. Create the tables. Run this again after every update of the code:

        MIGRATE_DATABASE_URL="postgresql:///tradebot?user=tradebot_owner" ../.venv/bin/python run.py migrate

6. Run the bot:

        export DATABASE_URL="postgresql:///tradebot?user=tradebot_bot"
        ../.venv/bin/python run.py backtest dse
        ../.venv/bin/python run.py checks dse
        ../.venv/bin/python run.py daily dse
        ../.venv/bin/python run.py status

7. Run the tests:

        TEST_DATABASE_URL="postgresql:///tradebot_test" ../.venv/bin/python -m unittest discover -s tests

## Windows

1. Install PostgreSQL 18 with the installer from postgresql.org. It asks for a password for the user `postgres`.

2. Packages (PowerShell, inside this folder):

        python -m venv .venv
        .venv\Scripts\python -m pip install -r requirements.txt

3. Users and databases. Start psql, then type the lines at its prompt. `\password` asks for the password and keeps it
   out of the history.

        & "C:\Program Files\PostgreSQL\18\bin\psql.exe" -U postgres -d postgres

        CREATE ROLE tradebot_owner LOGIN;
        CREATE ROLE tradebot_bot LOGIN;
        CREATE ROLE tradebot_server LOGIN;
        \password tradebot_owner
        \password tradebot_bot
        \password tradebot_server
        CREATE DATABASE tradebot OWNER tradebot_owner;
        CREATE DATABASE tradebot_test;
        \q

4. Save the passwords in PostgreSQL's password file, so that no URL holds one:

        New-Item -ItemType Directory -Force "$env:APPDATA\postgresql"
        notepad "$env:APPDATA\postgresql\pgpass.conf"

   One line per user, as `host:port:database:user:password`. Write your own password in place of `PASSWORD`, in the
   editor only. The `postgres` line is needed for the tests.

        localhost:5432:*:tradebot_owner:PASSWORD
        localhost:5432:*:tradebot_bot:PASSWORD
        localhost:5432:*:tradebot_server:PASSWORD
        localhost:5432:tradebot_test:postgres:PASSWORD

5. Create the tables. Run this again after every update of the code:

        $env:MIGRATE_DATABASE_URL = "postgresql://tradebot_owner@localhost:5432/tradebot"
        .venv\Scripts\python run.py migrate

6. Run the bot:

        $env:DATABASE_URL = "postgresql://tradebot_bot@localhost:5432/tradebot"
        .venv\Scripts\python run.py backtest dse
        .venv\Scripts\python run.py checks dse
        .venv\Scripts\python run.py daily dse
        .venv\Scripts\python run.py status

7. Run the tests. Without `TEST_DATABASE_URL`, Windows skips the tests that need the database and says so.

        $env:TEST_DATABASE_URL = "postgresql://postgres@localhost:5432/tradebot_test"
        .venv\Scripts\python -m unittest discover -s tests

## Server (Linux)

1. Install PostgreSQL 18 from the official PostgreSQL package repository (postgresql.org/download). Keep it listening
   on localhost only.

2. Start psql with `sudo -u postgres psql` and type the lines from Windows step 3, without `tradebot_test`.

3. In the home folder of the account that runs the bot, write `~/.pgpass` in an editor with the lines for
   `tradebot_owner` and `tradebot_bot`, then `chmod 600 ~/.pgpass`. The account that runs the API server gets only the
   `tradebot_server` line.

4. Inside this folder:

        python3 -m venv .venv
        .venv/bin/python -m pip install -r requirements.txt
        MIGRATE_DATABASE_URL="postgresql://tradebot_owner@localhost:5432/tradebot" .venv/bin/python run.py migrate
        DATABASE_URL="postgresql://tradebot_bot@localhost:5432/tradebot" .venv/bin/python run.py status

## Capital limit

`alert` and `live` need a limit in the database. Until the app exists, the lead sets it on the machine that runs the
bot, with `DATABASE_URL` set as in step 6:

    python run.py limit dse 5000

Use the Python of your environment, as above. Every limit is kept, and the newest one counts. A `max_capital` left in
`config/approvals.json` is not read.

## Test database rule

Tests erase data only in a database whose name starts with `tradebot` and ends with `_test`, written in
`TEST_DATABASE_URL` itself. The user in that URL must be a PostgreSQL superuser, because tests drop and recreate
what the other users own.
