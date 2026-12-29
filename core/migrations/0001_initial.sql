-- The four tables that existed in SQLite. Run by the owner user; `run.py migrate` sets the search path.

CREATE TABLE reports (
    id            bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market        text NOT NULL,
    strategy      text NOT NULL,
    strategy_hash text NOT NULL,
    created       timestamptz NOT NULL DEFAULT now(),
    passed        boolean NOT NULL,
    summary       text NOT NULL  -- JSON kept as text: a backtest can report Infinity, which jsonb refuses
);

CREATE TABLE state (
    market  text PRIMARY KEY,  -- "dse" is the paper book, "dse:real" the real one
    state   jsonb NOT NULL,
    updated timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE paper_days (
    market        text NOT NULL,
    strategy_hash text NOT NULL,
    date          date NOT NULL,
    equity        numeric NOT NULL,
    PRIMARY KEY (market, strategy_hash, date)
);

CREATE TABLE orders (
    key     text PRIMARY KEY,
    market  text NOT NULL,
    date    date NOT NULL,
    symbol  text NOT NULL,
    side    text NOT NULL,
    qty     integer NOT NULL,
    price   numeric NOT NULL,
    mode    text NOT NULL,
    reason  text NOT NULL,
    created timestamptz NOT NULL DEFAULT now()
);

-- The bot records and reads; it never deletes. The server only reads these four.
GRANT SELECT, INSERT, UPDATE ON reports, state, paper_days, orders TO tradebot_bot;
GRANT SELECT ON reports, state, paper_days, orders, schema_migrations TO tradebot_server;
GRANT SELECT ON schema_migrations TO tradebot_bot;
