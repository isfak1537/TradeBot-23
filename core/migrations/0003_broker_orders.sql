-- Orders that the bot sends to a broker itself (core/executor.py). docs/DATA.md says who writes them.

CREATE TABLE broker_orders (
    client_order_id text PRIMARY KEY REFERENCES signals,  -- the signal id: one signal, one order
    market          text NOT NULL,
    mode            text NOT NULL CHECK (mode IN ('paper', 'live')),
    symbol          text NOT NULL,
    side            text NOT NULL CHECK (side IN ('BUY', 'SELL')),
    qty             numeric NOT NULL CHECK (qty > 0 AND qty < 'Infinity'),
    limit_price     numeric NOT NULL CHECK (limit_price > 0 AND limit_price < 'Infinity'),
    state           text NOT NULL CHECK (state IN ('sending', 'open', 'partially_filled', 'filled', 'cancelled',
                                                   'rejected', 'expired', 'unknown', 'not_sent')),
    acknowledged    boolean NOT NULL DEFAULT false,  -- the broker has answered about this order at least once
    filled_qty      numeric NOT NULL DEFAULT 0 CHECK (filled_qty >= 0 AND filled_qty <= qty),
    filled_price    numeric CHECK (filled_price > 0 AND filled_price < 'Infinity'),
    created         timestamptz NOT NULL DEFAULT now(),
    updated         timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE broker_blocks (
    market  text NOT NULL,
    kind    text NOT NULL CHECK (kind IN ('unknown', 'mismatch')),
    symbols text[] NOT NULL DEFAULT '{}',  -- empty: not blocked
    since   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (market, kind)
);

-- Only the bot. Nobody gets DELETE.
GRANT SELECT, INSERT, UPDATE ON broker_orders, broker_blocks TO tradebot_bot;
