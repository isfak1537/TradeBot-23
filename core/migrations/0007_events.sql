-- Bonus shares of DSE and CSE (task L11). The lead enters an event after the BSEC consent; it is never deleted, only
-- cancelled. A row of kind 'none' says that a share has no event on that day.

CREATE TABLE events (
    id          bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    market      text NOT NULL CHECK (market IN ('dse', 'cse')),
    symbol      text NOT NULL,
    kind        text NOT NULL CHECK (kind IN ('bonus', 'none')),
    ratio       numeric,        -- bonus shares per share: 12.5% is 0.125
    first_day   date NOT NULL,  -- the first trading day at the new price
    credit_date date,           -- when the shares reach the account; null while it is not known
    link        text,           -- the DSE news
    entered     timestamptz NOT NULL DEFAULT now(),
    cancelled   timestamptz,
    CHECK ((kind = 'bonus' AND ratio IS NOT NULL AND ratio > 0 AND ratio <= 1 AND link IS NOT NULL)
           OR (kind = 'none' AND ratio IS NULL AND credit_date IS NULL)),
    CHECK (credit_date IS NULL OR credit_date >= first_day)
);

CREATE UNIQUE INDEX events_once ON events (market, symbol, first_day, kind) WHERE cancelled IS NULL;

-- The client or the lead says that bonus shares have arrived. qty is the total that has arrived for that event in
-- that book, so the same report twice changes nothing.
CREATE TABLE event_arrivals (
    id       bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    event_id bigint NOT NULL REFERENCES events (id),
    book     text NOT NULL CHECK (book IN ('paper', 'real')),
    qty      numeric NOT NULL CHECK (qty > 0 AND qty < 'Infinity' AND qty = trunc(qty)),
    entered  timestamptz NOT NULL DEFAULT now()
);

GRANT SELECT, INSERT ON events, event_arrivals TO tradebot_bot;
GRANT UPDATE (credit_date, cancelled) ON events TO tradebot_bot;
GRANT SELECT ON events, event_arrivals TO tradebot_server;
GRANT INSERT (event_id, book, qty) ON event_arrivals TO tradebot_server;
