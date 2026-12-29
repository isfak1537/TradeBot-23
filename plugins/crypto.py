"""Crypto: daily prices from Binance public market data, which needs no account and no key. The money is fake and stays
in our own book: there is no broker and no order code. Days are UTC days and coins trade every day.

API: https://developers.binance.com/docs/binance-spot-api-docs/rest-api/market-data-endpoints"""
from datetime import date, datetime, time, timedelta, timezone

import httpx
import pandas as pd

from plugins.base import MarketPlugin
from plugins.local_bd import clean

HOST = "https://data-api.binance.vision"  # public market data only
PAGE = 1000  # the most candles of one request
DAY_MS = 86_400_000
WHOLE_CLIENT = (403, 418, 429, 451)  # blocked, too fast or a restricted location: no further request is made
COLUMNS = ["date", "open", "high", "low", "close", "volume"]


class Refused(RuntimeError):
    """Binance refuses this computer, not just one symbol."""


def _ms(day):
    return int(datetime.combine(date.fromisoformat(day), time(), timezone.utc).timestamp() * 1000)


class Crypto(MarketPlugin):
    supports_alert = False  # nobody places these orders

    def __init__(self, cfg):
        super().__init__(cfg)
        self.transport = None  # a test puts its own here
        self.clock = lambda: datetime.now(timezone.utc)

    def symbols(self):
        return list(self.cfg["symbols"])

    def today(self, now):
        return now.astimezone(timezone.utc).date().isoformat()

    def counted_day(self, today):
        """The last finished day: its prices count as a paper day."""
        return (date.fromisoformat(today) - timedelta(days=1)).isoformat()

    def live_ready(self):
        return False, "crypto runs on fake money only; there is no order code"

    def _candles(self, client, symbol, start, end):
        """Every finished daily candle that opened from start to end."""
        since, until = _ms(start), _ms(end) + DAY_MS - 1
        now = int(self.clock().timestamp() * 1000)
        rows = []
        while since <= until:
            reply = client.get("/api/v3/klines", params={"symbol": symbol, "interval": "1d", "startTime": since,
                                                         "endTime": until, "limit": PAGE})
            if reply.status_code in WHOLE_CLIENT:
                raise Refused(f"Binance refused the request with HTTP {reply.status_code}")
            reply.raise_for_status()
            page = reply.json()
            rows += [c for c in page if c[6] < now]  # c[6] is the close time: the current day has not closed
            if len(page) < PAGE:
                break
            since = page[-1][0] + DAY_MS
        return [[datetime.fromtimestamp(c[0] / 1000, timezone.utc).date().isoformat(), *c[1:6]] for c in rows]

    def load_history(self, start, end, symbols=None, use_cache=True):
        """Nothing is cached."""
        data = {}
        with httpx.Client(base_url=HOST, transport=self.transport, timeout=30) as client:
            for symbol in symbols if symbols is not None else self.symbols():
                try:
                    rows = self._candles(client, symbol, start, end)
                    if rows:
                        data[symbol] = clean(pd.DataFrame(rows, columns=COLUMNS))
                except Refused:
                    raise
                except Exception as e:
                    print(f"{symbol}: failed ({type(e).__name__})")
        return data


PLUGIN = Crypto
