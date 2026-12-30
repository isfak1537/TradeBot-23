"""PRACTICE STRATEGY, for the rehearsal only (task J1). It is not meant to earn money: it trades often, so that there is
something to confirm in the app on each of a few days, and the fees alone make it lose over time.

It runs only when a market names it as "rehearsal_strategy" and is in `paper` with `paper_confirm`. Its days never count
as paper days and its backtest never passes.

Buy: the close is more than 1% above the day before, and that day had closed lower than the one before it.
Sell: the share is held and none of the last 3 trading days gave that buy signal."""
from core.strategy import Strategy


class Rehearsal(Strategy):
    name = "rehearsal"
    practice = True
    rise, hold = 0.01, 3

    def prepare(self, df):
        df = df.copy()
        before = df["close"].shift(1)
        df["buy"] = (df["close"] > before * (1 + self.rise)) & (before < df["close"].shift(2))
        return df

    def signal(self, df, i, holding):
        if not holding:
            return ("BUY", "practice: rose more than 1% after a fall") if df["buy"].iat[i] else None
        if i >= self.hold - 1 and not df["buy"].iloc[i - self.hold + 1:i + 1].any():
            return ("SELL", f"practice: no buy signal for {self.hold} trading days")
        return None


STRATEGY = Rehearsal()
