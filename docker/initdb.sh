#!/bin/sh
# Run once by the postgres image, when the database volume is new: the three users and the database
# (docs/DATABASE_SETUP.md). The passwords come from the environment and are never written down.
set -eu
psql -v ON_ERROR_STOP=1 -U postgres -d postgres \
  -v owner="$TRADEBOT_OWNER_PASSWORD" -v bot="$TRADEBOT_BOT_PASSWORD" -v server="$TRADEBOT_SERVER_PASSWORD" <<'SQL'
CREATE ROLE tradebot_owner LOGIN PASSWORD :'owner';
CREATE ROLE tradebot_bot LOGIN PASSWORD :'bot';
CREATE ROLE tradebot_server LOGIN PASSWORD :'server';
CREATE DATABASE tradebot OWNER tradebot_owner;
SQL
