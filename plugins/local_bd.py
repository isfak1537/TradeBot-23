import os
import time

import pandas as pd

from core.config import path
from plugins.base import MarketPlugin


def clean(df):
    df = df.copy()
    df["date"] = pd.to_datetime(df["date"]).dt.strftime("%Y-%m-%d")
    for c in ["open", "high", "low", "close", "volume"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df = df[(df["close"] > 0) & (df["open"] > 0)].dropna(subset=["open", "high", "low", "close"])
    return df.drop_duplicates("date").sort_values("date").reset_index(drop=True)


class LocalBD(MarketPlugin):
    """DSE through bdshare, CSE through stocksurferbd. Orders: alert now, broker API later."""
    supports_alert = True

    def __init__(self, cfg):
        super().__init__(cfg)
        self.exchange = cfg["exchange"]
        self.cache = path(cfg["cache_dir"])
        os.makedirs(self.cache, exist_ok=True)
        self.z_list = self._read_list(path(cfg["z_list"]))

    @staticmethod
    def _read_list(p):
        if not os.path.exists(p):
            return set()
        with open(p) as f:
            return {l.strip().upper() for l in f if l.strip() and not l.startswith("#")}

    def skip_symbol(self, sym):
        s = sym.upper()
        return s in self.z_list or "MF" in s or "BOND" in s or s.endswith("PB")

    def settle_days(self, date_str):
        return 1 if date_str >= self.cfg["t1_date"] else 2

    def band(self, prev_close):
        for top, pct in self.cfg["price_limits"]:
            if top is None or prev_close <= top:
                return pct
        return self.cfg["price_limits"][-1][1]

    def locked(self, row, prev_close, side):
        if prev_close is None or prev_close <= 0 or row["high"] != row["low"]:
            return False
        change = (row["close"] - prev_close) / prev_close
        limit = self.band(prev_close) * 0.98
        return change >= limit if side == "up" else change <= -limit

    def live_ready(self):
        return False, f"no broker API for {self.exchange} yet; orders stay in alert mode"

    def _cached_symbols(self):
        return sorted(f[:-4] for f in os.listdir(self.cache) if f.endswith(".csv"))

    def symbols(self):
        try:
            if self.exchange == "DSE":
                from bdshare import get_current_trade_data
                syms = sorted(set(get_current_trade_data()["symbol"].astype(str)))
            else:
                from stocksurferbd import PriceData
                end = pd.Timestamp.today()
                df = PriceData(cache_dir=self.cache).get_day_end_range_df((end - pd.Timedelta(days=14)).strftime("%Y-%m-%d"), end.strftime("%Y-%m-%d"), market="CSE", progress=False)
                syms = sorted(set(df["TRADING_CODE"].astype(str)))
        except Exception as e:
            syms = self._cached_symbols()
            print(f"Symbol list from {self.exchange} not available ({type(e).__name__}); using {len(syms)} cached symbols")
        return [s for s in syms if not self.skip_symbol(s)]

    def _fetch_one(self, sym, start, end, use_cache, pause=0.5):
        """The cache file holds the full history for the backtest, so a load without the cache leaves it alone."""
        f = os.path.join(self.cache, f"{sym}.csv")
        if use_cache and os.path.exists(f):
            return clean(pd.read_csv(f))
        if self.exchange == "DSE":
            from bdshare import get_basic_historical_data
            df = get_basic_historical_data(start, end, sym)
            time.sleep(pause)
        else:
            from stocksurferbd import PriceData
            raw = PriceData(cache_dir=self.cache).get_price_history_df(sym, market="CSE", start_date=start, end_date=end)
            df = raw.rename(columns={"DATE": "date", "OPENP": "open", "HIGH": "high", "LOW": "low", "CLOSEP": "close", "VOLUME": "volume"})
            df = df[["date", "open", "high", "low", "close", "volume"]]
        if use_cache:
            df.to_csv(f, index=False)
        return clean(df)

    def load_history(self, start, end, symbols=None, use_cache=True):
        symbols = symbols if symbols is not None else self.symbols()
        data = {}
        for n, s in enumerate(symbols, 1):
            try:
                df = self._fetch_one(s, start, end, use_cache)
                if len(df):
                    data[s] = df
            except Exception as e:
                print(f"{s}: failed ({type(e).__name__}: {e})")
            if n % 50 == 0:
                print(f"  loaded {n}/{len(symbols)}")
        return data


PLUGIN = LocalBD
