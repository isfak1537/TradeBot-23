# Putting TradeBot-23 on a server

These steps are for a new **Debian 13** server with its own domain name. Every market stays `off` or `paper`.

Not yet run on a real server. The commands were written from the official documents of PostgreSQL, Caddy and systemd
and from memory. Where a step does not work as written, fix this file.

In the steps, `SERVER` is the server's address and `api.example.com` is your domain.

Two accounts run things, and neither has `sudo`:

| Account | Runs | Code folder | Database users in its `.pgpass` |
|---|---|---|---|
| `tradebot` | the bot (cron) and backups | `/home/tradebot/TradeBot-23` | `tradebot_owner`, `tradebot_bot` |
| `tradebot-api` | the API server (systemd) | `/opt/tradebot-api` | `tradebot_server` only |

## 1. First: do DSE prices load from this server?

Do this before you pay for more than a short time. A price source may refuse servers in some countries.
If you are logged in as `root` and `sudo` is missing: `apt update && apt install -y sudo`.

    sudo apt update
    sudo apt install -y git python3-venv
    python3 --version
    git clone https://github.com/isfak1537/TradeBot-23.git ~/pricecheck
    cd ~/pricecheck
    python3 -m venv .venv
    .venv/bin/python -m pip install -r requirements.txt
    .venv/bin/python -c "from datetime import date, timedelta; from bdshare import get_basic_historical_data as h; df = h(str(date.today() - timedelta(days=14)), str(date.today()), 'GP'); print(df.tail()); print(len(df), 'rows')"

`python3 --version` should say 3.13, the version the tests run on. The last command must print prices with recent
dates and a row count above 0 (`GP` is the DSE share of Grameenphone). If it fails or stays empty, try once more on
a trading day. If it still fails, **stop and choose another server**. If it works: `cd ~ && rm -rf ~/pricecheck`.

## 2. Lock the server

1. Log in with an SSH key, not a password. If you only have `root`, make your own account first:

        adduser lead
        usermod -aG sudo lead
        install -d -m 700 -o lead -g lead /home/lead/.ssh
        install -m 600 -o lead -g lead /root/.ssh/authorized_keys /home/lead/.ssh/authorized_keys

2. In a **second terminal**, check that `ssh lead@SERVER` works without the account's password. Keep the first one open.

3. Turn password login off:

        printf 'PasswordAuthentication no\nKbdInteractiveAuthentication no\nPermitRootLogin no\n' | sudo tee /etc/ssh/sshd_config.d/00-tradebot.conf
        sudo sshd -t
        sudo systemctl restart ssh
        sudo sshd -T | grep -E 'passwordauthentication|permitrootlogin|kbdinteractive'

   All three must say `no`. Log in once more from the second terminal before you close the first.

4. Firewall: SSH and HTTPS. Port 80 is open too, because Caddy uses it to get the certificate and to send
   visitors to HTTPS.

        sudo apt install -y ufw
        sudo ufw default deny incoming
        sudo ufw allow 22/tcp
        sudo ufw allow 80/tcp
        sudo ufw allow 443/tcp
        sudo ufw enable
        sudo ufw status

   If your SSH runs on another port, allow that port instead of 22 before `ufw enable`. If your provider has its own
   firewall, open the same three ports there.

5. Time zone (the schedule is written in Dhaka time):

        sudo timedatectl set-timezone Asia/Dhaka
        timedatectl

## 3. PostgreSQL 18

    sudo apt install -y postgresql-common
    sudo /usr/share/postgresql-common/pgdg/apt.postgresql.org.sh
    sudo apt install -y postgresql-18
    sudo -u postgres psql -c "SHOW listen_addresses"

The answer must be `localhost`. Never open port 5432 in the firewall.

Create the users and the database: [DATABASE_SETUP.md, Server (Linux)](DATABASE_SETUP.md#server-linux), step 2.
Also create the check database for backups ([Backup](DATABASE_SETUP.md#backup), step 1).

## 4. The bot

As your own account:

    sudo apt install -y cron
    sudo systemctl restart cron            # so that it uses the Dhaka time zone
    sudo adduser --disabled-password --comment "" tradebot

So that you can log in as it (also needed to copy backups): put your public SSH key into its `authorized_keys`.

    sudo install -d -m 700 -o tradebot -g tradebot /home/tradebot/.ssh
    sudo install -m 600 -o tradebot -g tradebot ~/.ssh/authorized_keys /home/tradebot/.ssh/authorized_keys

Then `ssh tradebot@SERVER` and, as `tradebot`:

1. `git clone https://github.com/isfak1537/TradeBot-23.git` and `cd TradeBot-23`.
2. Write `~/.pgpass` and set up the database: [DATABASE_SETUP.md, Server (Linux)](DATABASE_SETUP.md#server-linux),
   steps 3 and 4.
3. `cp config/approvals.example.json config/approvals.json`. The bot needs the file, but for paper mode **change
   nothing** in it. Its values (the client's approval, the number of paper days, the legal opinion) are checked only
   before `alert` or `live`, and only the client edits it.
4. Write `~/tradebot.env` with `nano ~/tradebot.env`, put in these lines, then `chmod 600 ~/tradebot.env`:

        export DATABASE_URL="postgresql://tradebot_bot@localhost:5432/tradebot"
        export BACKUP_DATABASE_URL="postgresql://tradebot_owner@localhost:5432/tradebot"
        export BACKUP_CHECK_DATABASE_URL="postgresql://tradebot_owner@localhost:5432/tradebot_restore_check"
        export ANTHROPIC_API_KEY=''
        export ALPACA_PAPER_KEY_ID=''
        export ALPACA_PAPER_SECRET=''

   The first three are complete as written: the passwords are in `~/.pgpass`. Type the keys you have between the
   quotes. Without the Claude key no news is checked. The two Alpaca keys are for the `us` market only. Only you type
   keys; they go into this file and nowhere else.
5. Try it, then install the schedule:

        mkdir logs
        . ~/tradebot.env && .venv/bin/python run.py status
        . ~/tradebot.env && .venv/bin/python run.py backup
        crontab deploy/crontab
        crontab -l

## 5. The API server

As your own account:

    sudo adduser --system --group --home /var/lib/tradebot-api tradebot-api
    sudo git clone https://github.com/isfak1537/TradeBot-23.git /opt/tradebot-api
    sudo python3 -m venv /opt/tradebot-api/.venv
    sudo /opt/tradebot-api/.venv/bin/python -m pip install -r /opt/tradebot-api/requirements.txt

The database password of `tradebot_server`, one line `localhost:5432:tradebot:tradebot_server:PASSWORD`:

    sudo -u tradebot-api nano /var/lib/tradebot-api/.pgpass
    sudo chmod 600 /var/lib/tradebot-api/.pgpass

The app's login. Make the two values, then write them into the settings file
([deploy/api.env.example](../deploy/api.env.example) explains each name):

    cd /opt/tradebot-api
    .venv/bin/python -m server.make_hash
    .venv/bin/python -c "import secrets; print(secrets.token_hex(32))"
    sudo install -d -m 755 /etc/tradebot
    sudo install -m 600 deploy/api.env.example /etc/tradebot/api.env
    sudo nano /etc/tradebot/api.env

Start it:

    sudo cp deploy/tradebot-api.service /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now tradebot-api
    curl http://127.0.0.1:8000/health

`/health` must answer with `"ok":true`. If not: `sudo journalctl -u tradebot-api -n 50`.

## 6. HTTPS

1. At your domain provider, point `api.example.com` to the server (an `A` record; an `AAAA` record too if the server
   has IPv6). Wait until `getent hosts api.example.com` shows the server's address.
2. Install Caddy with the "Debian, Ubuntu, Raspbian" commands on
   [caddyserver.com/docs/install](https://caddyserver.com/docs/install#debian-ubuntu-raspbian).
3. Then:

        sudo cp /opt/tradebot-api/deploy/Caddyfile /etc/caddy/Caddyfile
        sudo nano /etc/caddy/Caddyfile      # change api.example.com
        sudo systemctl reload caddy
        curl https://api.example.com/health

Build the app with `--dart-define=API_URL=https://api.example.com`.

Check the login lock from outside: it must count the phone's address, not Caddy's. Log in with a wrong password six
times from one network (the sixth says "too many attempts"), then once with the right password from another network
(mobile data, for example). That one must work.

## 7. Phone notifications

The sender needs a secret key of the Firebase project. In the [Firebase console](https://console.firebase.google.com/):
the project, **Project settings**, **Service accounts**, **Generate new private key**. It downloads a JSON file. Keep it
out of the repository and never send it in a chat. Copy it from your computer to the server, then delete the copy on the
server's home folder:

    scp THE-FILE.json lead@SERVER:key.json
    sudo install -m 640 -o root -g tradebot-api ~/key.json /etc/tradebot/firebase-service-account.json
    rm ~/key.json
    sudo nano /etc/tradebot/api.env      # FIREBASE_CREDENTIALS_FILE='/etc/tradebot/firebase-service-account.json'

Then the timer, which runs the sender every 5 minutes:

    sudo cp /opt/tradebot-api/deploy/tradebot-push.service /opt/tradebot-api/deploy/tradebot-push.timer /etc/systemd/system/
    sudo systemctl daemon-reload
    sudo systemctl enable --now tradebot-push.timer
    sudo systemctl start tradebot-push
    sudo journalctl -u tradebot-push -n 20

The log must show no error (a run in which nothing could be sent is logged as an error and marked failed). A message gets 5 tries, one per run, and is not sent once it is a day old.

## 8. An outside check that the server is alive

The server cannot report that it is down. At any uptime-check service outside this server, add
`https://api.example.com/health`, every 5 minutes, with a message to your phone or email when it fails.
`/health` shows that Caddy and the API server answer. It does not check the database or the bot; the watchdog in
`deploy/crontab` watches the bot's daily run.

## Update

Choose a time when no cron job is running (see the times in `deploy/crontab`).

As `tradebot`, in `~/TradeBot-23`:

    git rev-parse HEAD                  # write this down, for rolling back
    . ~/tradebot.env && .venv/bin/python run.py backup
    crontab -r                          # no job starts during the update
    git pull --ff-only
    .venv/bin/python -m pip install -r requirements.txt
    MIGRATE_DATABASE_URL="postgresql://tradebot_owner@localhost:5432/tradebot" .venv/bin/python run.py migrate
    crontab deploy/crontab

As your own account:

    sudo git -C /opt/tradebot-api pull --ff-only
    sudo /opt/tradebot-api/.venv/bin/python -m pip install -r /opt/tradebot-api/requirements.txt
    sudo systemctl restart tradebot-api
    curl https://api.example.com/health

Both folders must be at the same commit. If a service, timer or Caddy file changed, copy it again (steps 5 to 7).

## Roll back

Use the commit you wrote down. As `tradebot`: `crontab -r`, `git checkout COMMIT`, install the requirements as above,
`crontab deploy/crontab`. As your own account: `sudo git -C /opt/tradebot-api checkout COMMIT`, install the
requirements, restart the service. Before the next update run `git switch main` in both folders.

If the update printed "Applied migrations", the database has changed and the old code may not fit it. Then also
restore the backup made before the update.

## Restore from a backup

First stop both: `crontab -r` as `tradebot`, and `sudo systemctl stop tradebot-api`. Then follow
[DATABASE_SETUP.md, Restore a backup by hand](DATABASE_SETUP.md#restore-a-backup-by-hand). Afterwards
`crontab deploy/crontab` and `sudo systemctl start tradebot-api`.

## Copy the backups off the server

The bot writes a backup every night into `~/TradeBot-23/backups`, on the same machine as the database. If the machine
is lost, both are lost. At least once a week, run this **on your own computer**:

    scp -r tradebot@SERVER:TradeBot-23/backups tradebot-backups

A backup holds the client's data. Keep the copy private and never put it in git.
