import pandas as pd
from core.strategy import Strategy


class SmaCross(Strategy):
    name = "sma_20_50"
    fast, slow = 20, 50

    def prepare(self, df):
        df = df.copy()
        df["fast"] = df["close"].rolling(self.fast).mean()
        df["slow"] = df["close"].rolling(self.slow).mean()
        return df

    def signal(self, df, i, holding):
        if i < 1:
            return None
        cur, prv = df.iloc[i], df.iloc[i - 1]
        if pd.isna(cur["slow"]) or pd.isna(prv["slow"]):
            return None
        if not holding and prv["fast"] <= prv["slow"] and cur["fast"] > cur["slow"]:
            return ("BUY", "20-day average crossed above 50-day")
        if holding and cur["close"] < cur["fast"]:
            return ("SELL", "close fell below 20-day average")
        return None


STRATEGY = SmaCross()
