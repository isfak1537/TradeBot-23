-- The tables for signals, the client's answers, news, limits and the app. docs/DATA.md says who writes each one.

ALTER TABLE orders ADD COLUMN ret numeric;  -- the return of a sale after fees; null for a buy

CREATE TABLE signals (
    id             text PRIMARY KEY,  -- market-trade_date-SYMBOL-SIDE; a paper signal has "paper" after the market
    market         text NOT NULL,
    currency       text NOT NULL,
    mode           text NOT NULL CHECK (mode IN ('paper', 'alert', 'live')),
    signal_date    date NOT NULL,
    trade_date     date NOT NULL,
    symbol         text NOT NULL,
    side           text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    suggested_qty  numeric NOT NULL,
    last_close     numeric NOT NULL,
    low_balance    boolean NOT NULL,
    available      numeric,
    one_share_cost numeric,
    state          text NOT NULL DEFAULT 'waiting'
                   CHECK (state IN ('waiting', 'placed', 'filled', 'skipped', 'rejected', 'expired')),
    filled_qty     numeric NOT NULL DEFAULT 0,
    filled_price   numeric,
    news_result    text NOT NULL CHECK (news_result IN ('buy', 'warn', 'block', 'sell')),
    needs_confirm  boolean NOT NULL,
    reason         text NOT NULL,
    news_reason    text,
    news_checked   boolean NOT NULL DEFAULT false,
    created        timestamptz NOT NULL DEFAULT now(),
    -- Nothing filled, or both a quantity and a price above 0. NaN is above Infinity in PostgreSQL, so it is refused too.
    CHECK ((filled_qty = 0 AND filled_price IS NULL)
           OR (filled_qty > 0 AND filled_qty < 'Infinity' AND filled_price IS NOT NULL
               AND filled_price > 0 AND filled_price < 'Infinity')),
    CHECK (state <> 'filled' OR filled_qty > 0)
);

CREATE TABLE news (
    id         bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market     text NOT NULL,
    symbol     text,  -- null: the whole market
    headline   text NOT NULL,
    event      text NOT NULL CHECK (event IN ('trading_halt', 'z_category', 'regulator_action', 'audit_problem',
               'default_or_fraud', 'earnings', 'dividend', 'ownership_change', 'price_sensitive', 'policy_or_economy',
               'market_move', 'other')),
    direction  text NOT NULL CHECK (direction IN ('good', 'bad', 'neutral')),
    url        text NOT NULL,
    published  date NOT NULL,
    checked_at timestamptz NOT NULL,
    UNIQUE NULLS NOT DISTINCT (market, symbol, url)
);

CREATE TABLE suggestions (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market    text NOT NULL,
    symbol    text NOT NULL,
    signal_id text REFERENCES signals,  -- null: about a held share
    stance    text NOT NULL CHECK (stance IN ('caution', 'neutral', 'favourable')),
    text      text NOT NULL,
    urls      text[] NOT NULL DEFAULT '{}',
    created   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE decisions (
    signal_id text PRIMARY KEY REFERENCES signals,
    result    text NOT NULL CHECK (result IN ('buy', 'warn', 'block', 'sell')),
    reason    text NOT NULL,
    news_ids  bigint[] NOT NULL DEFAULT '{}',
    created   timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE confirmations (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    signal_id text NOT NULL REFERENCES signals,
    answer    text NOT NULL CHECK (answer IN ('placed', 'filled', 'skipped')),
    qty       numeric,
    price     numeric,
    reason    text,
    created   timestamptz NOT NULL DEFAULT now(),
    CHECK (CASE WHEN answer = 'filled'
                THEN qty IS NOT NULL AND qty > 0 AND qty < 'Infinity'
                     AND price IS NOT NULL AND price > 0 AND price < 'Infinity'
                ELSE qty IS NULL AND price IS NULL END)
);

CREATE TABLE flags (
    market      text PRIMARY KEY,
    stopped     boolean NOT NULL,
    changed_by  text NOT NULL,
    changed_at  timestamptz NOT NULL,
    undo_until  timestamptz,
    expired_ids text[] NOT NULL DEFAULT '{}',  -- the signals that this stop expired
    resumed_at  timestamptz
);

CREATE TABLE messages (
    id        bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market    text NOT NULL,
    kind      text NOT NULL,
    title     text NOT NULL,
    body      text NOT NULL,
    signal_id text REFERENCES signals,
    created   timestamptz NOT NULL DEFAULT now(),
    sent      timestamptz,
    tries     integer NOT NULL DEFAULT 0
);

CREATE TABLE devices (
    installation_id text PRIMARY KEY,
    platform        text NOT NULL CHECK (platform IN ('android', 'ios')),
    last_seen       timestamptz NOT NULL DEFAULT now(),
    removed_at      timestamptz
);

CREATE TABLE revoked_tokens (
    token_hash text PRIMARY KEY CHECK (token_hash ~ '^[0-9a-f]{64}$'),  -- SHA-256 in hex, never the token
    expires_at timestamptz NOT NULL,
    created    timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE capital_limits (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market      text NOT NULL,
    max_capital numeric NOT NULL CHECK (max_capital > 0 AND max_capital <= 1e12),
    set_by      text NOT NULL DEFAULT 'client' CHECK (set_by IN ('client', 'lead')),
    created     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE safety (
    market               text PRIMARY KEY,
    currency             text NOT NULL,
    mode                 text NOT NULL CHECK (mode IN ('off', 'paper', 'alert', 'live')),
    requested_mode       text NOT NULL CHECK (requested_mode IN ('off', 'paper', 'alert', 'live')),
    checks               jsonb NOT NULL,
    daily_loss_limit_pct numeric NOT NULL,
    total_loss_limit_pct numeric NOT NULL,
    stop_value           numeric,
    capital_used         numeric NOT NULL,
    paper_days           integer NOT NULL,
    paper_days_required  integer NOT NULL,
    checked_at           timestamptz
);

CREATE TABLE runs (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    command  text NOT NULL,
    market   text NOT NULL,
    started  timestamptz NOT NULL DEFAULT now(),
    finished timestamptz,
    ok       boolean,
    message  text NOT NULL DEFAULT ''
);

CREATE TABLE equity (
    market       text NOT NULL,
    book         text NOT NULL CHECK (book IN ('paper', 'real')),
    date         date NOT NULL,
    mode         text NOT NULL CHECK (mode IN ('paper', 'alert', 'live')),
    with_news    numeric NOT NULL,
    without_news numeric NOT NULL,
    cash         numeric NOT NULL,
    start_value  numeric NOT NULL,
    PRIMARY KEY (market, book, date)
);

-- Nobody gets DELETE.
GRANT SELECT ON signals, news, suggestions, decisions, confirmations, flags, messages, devices, capital_limits,
    safety, runs, equity TO tradebot_bot, tradebot_server;
GRANT SELECT ON revoked_tokens TO tradebot_server;

GRANT INSERT ON signals TO tradebot_bot;
GRANT UPDATE (state, filled_qty, filled_price, news_result, news_reason, news_checked) ON signals TO tradebot_bot;
GRANT UPDATE (state, filled_qty, filled_price) ON signals TO tradebot_server;

GRANT INSERT, UPDATE ON news, suggestions, decisions, messages, safety, runs, equity TO tradebot_bot;
GRANT UPDATE (sent, tries) ON messages TO tradebot_server;

GRANT INSERT, UPDATE ON flags TO tradebot_bot, tradebot_server;

GRANT INSERT ON devices TO tradebot_server;
GRANT UPDATE (platform, last_seen, removed_at) ON devices TO tradebot_server;

GRANT INSERT (signal_id, answer, qty, price, reason) ON confirmations TO tradebot_server;
GRANT INSERT (market, max_capital) ON capital_limits TO tradebot_server;
GRANT INSERT (market, max_capital, set_by) ON capital_limits TO tradebot_bot;
GRANT INSERT (token_hash, expires_at) ON revoked_tokens TO tradebot_server;
