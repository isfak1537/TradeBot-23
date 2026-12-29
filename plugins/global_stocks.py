"""US shares: prices and the calendar from Alpaca, orders on an Alpaca paper account. Times are New York times.

Prices are of all US exchanges (the SIP feed), adjusted for splits and dividends, finished days only. When Alpaca
refuses them the run stops: no other source is ever used by itself.

API: https://docs.alpaca.markets/reference/stockbars and https://docs.alpaca.markets/reference/getcalendar-1"""
import os
import time
from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pandas as pd

from core import broker as br
from plugins import alpaca_paper
from plugins.base import MarketPlugin
from plugins.local_bd import clean

KEY_ID, SECRET = "ALPACA_PAPER_KEY_ID", "ALPACA_PAPER_SECRET"
AFTER_CLOSE = timedelta(minutes=15)  # the free plan holds back the newest 15 minutes
LOOKBACK = 15  # days searched for the last finished one
PAGE = 10000  # the most bars of one request, over all symbols
COLUMNS = ["date", "open", "high", "low", "close", "volume"]


class GlobalStocks(MarketPlugin):
    supports_alert = False  # nobody places these orders
    has_broker = True
    report_note = "Alpaca paper pays no dividends and charges no regulatory fees; the results leave both out."
    backtest_note = ("The list of shares was written today, so it favours what survived: the backtest looks better than "
                     "it should.")

    def __init__(self, cfg):
        super().__init__(cfg)
        self.zone = ZoneInfo(cfg["zone"])
        self.transport, self.sleep = None, time.sleep  # a test puts its own here
        self.clock = lambda: datetime.now(timezone.utc)
        self._broker = None
        self._sessions, self._covered = {}, set()

    def symbols(self):
        return list(self.cfg["symbols"])

    def _keys(self):
        key, secret = os.environ.get(KEY_ID), os.environ.get(SECRET)
        return (key, secret) if key and secret else None

    def _client(self, base_url):
        keys = self._keys()
        if not keys:
            raise SystemExit(f"[{self.cfg['name'].upper()}] not connected: {KEY_ID} and {SECRET} are not set. "
                             "Nothing was done.")
        return alpaca_paper.Client(base_url, *keys, transport=self.transport, sleep=self.sleep)

    def broker(self):
        keys = self._keys()
        if not keys:
            return br.NotConnected(self.cfg["name"])
        if self._broker is None:  # one per run, so margin is switched off once
            self._broker = alpaca_paper.AlpacaPaper(*keys, transport=self.transport, sleep=self.sleep)
        return self._broker

    def live_ready(self):
        return False, "US shares run on a paper account only"

    def settle_days(self, date_str):
        return 1

    # ---- the calendar

    def session(self, day):
        if day not in self._covered:
            middle = date.fromisoformat(day)
            first, last = middle - timedelta(days=20), middle + timedelta(days=40)
            days = self._client(alpaca_paper.TRADING).get("/v2/calendar",
                                                          params={"start": first.isoformat(), "end": last.isoformat()})
            try:
                for d in days:
                    self._sessions[d["date"]] = tuple(
                        datetime.fromisoformat(f"{d['date']}T{d[k]}").replace(tzinfo=self.zone) for k in ("open", "close"))
            except (KeyError, TypeError, ValueError):
                raise br.BrokerError("Alpaca's calendar cannot be understood") from None
            self._covered.update((first + timedelta(days=n)).isoformat() for n in range((last - first).days + 1))
        return self._sessions.get(day)

    def today(self, now):
        """The last finished day: its close is at least 15 minutes past."""
        day = now.astimezone(self.zone).date()
        for _ in range(LOOKBACK):
            session = self.session(day.isoformat())
            if session and session[1] + AFTER_CLOSE <= now:
                return day.isoformat()
            day -= timedelta(days=1)
        raise SystemExit(f"[{self.cfg['name'].upper()}] the calendar has no finished day. Nothing was done.")

    # ---- prices

    def load_history(self, start, end, symbols=None, use_cache=True):
        """Finished days only, of all the symbols in one request. Nothing is cached."""
        client = self._client(alpaca_paper.DATA)
        now = self.clock()
        end = min(end, self.today(now))
        if start > end:
            return {}
        until = min(datetime.fromisoformat(f"{end}T23:59:59+00:00"), now - AFTER_CLOSE - timedelta(minutes=1))
        params = {"symbols": ",".join(symbols if symbols is not None else self.symbols()), "timeframe": "1Day",
                  "start": start, "end": until.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                  "limit": PAGE, "adjustment": "split,dividend", "feed": "sip"}
        rows = {}
        while True:
            status, body = client.request("GET", "/v2/stocks/bars", params=params)
            if status == 403:
                raise SystemExit("Alpaca refused the historical prices of all US exchanges (HTTP 403). Stop and tell the "
                                 "lead: no other source is used. Nothing was done.")
            if status != 200 or body is None:
                raise SystemExit(f"Alpaca answered HTTP {status} for the prices. Nothing was done.")
            for symbol, bars in (body.get("bars") or {}).items():
                for b in bars:
                    day = datetime.fromisoformat(b["t"].replace("Z", "+00:00")).astimezone(self.zone).date().isoformat()
                    if day <= end:
                        rows.setdefault(symbol, []).append([day, b["o"], b["h"], b["l"], b["c"], b["v"]])
            if not body.get("next_page_token"):
                break
            params["page_token"] = body["next_page_token"]
        return {s: clean(pd.DataFrame(r, columns=COLUMNS)) for s, r in rows.items()}


PLUGIN = GlobalStocks
