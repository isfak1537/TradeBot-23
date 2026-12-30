-- The server works out the holdings of a broker book, fills that no daily run has taken yet included
-- (core/holdings.py), so it must read the bot's orders at the broker. It never writes them.
GRANT SELECT ON broker_orders TO tradebot_server;
