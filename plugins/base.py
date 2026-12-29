from datetime import date, timedelta

from core import notify
from core.broker import NotConnected


class MarketPlugin:
    supports_alert = False
    report_note = backtest_note = None  # a line that the daily report or the backtest report always says
    has_broker = False  # the bot sends the orders itself and the book takes the broker's fills, key or no key

    def __init__(self, cfg):
        self.cfg = cfg

    def symbols(self):
        raise NotImplementedError

    def load_history(self, start, end, symbols=None, use_cache=True):
        raise NotImplementedError

    def today(self, now):
        """The market's date of a run at the time `now`. Without its own calendar, the date in the market's `zone`,
        or else of this computer."""
        if self.cfg.get("zone"):
            return notify.local_time(self.cfg, now).date().isoformat()
        return date.today().isoformat()

    def counted_day(self, today):
        """The price date that counts as a paper day in a run on `today`."""
        return today

    def session(self, day):
        """(open, close) of the trading day `day` as aware times, or None. Only a market with a broker has a calendar."""
        return None

    def trade_date(self, signal_date, now=None):
        """The first session after signal_date whose open has not passed at `now`."""
        day = date.fromisoformat(signal_date) + timedelta(days=1)
        if now is not None:
            today = notify.local_time(self.cfg, now).date()
            session = self.session(today.isoformat())
            day = max(day, today if session and now < session[0] else today + timedelta(days=1))
        for _ in range(30):
            if self.session(day.isoformat()):
                return day.isoformat()
            day += timedelta(days=1)
        raise SystemExit(f"[{self.cfg['name']}] the calendar has no trading day after {signal_date}. Nothing was done.")

    def settle_days(self, date_str):
        return 0

    def locked(self, row, prev_close, side):
        return False

    def broker(self):
        """The broker that takes this market's orders. None is built yet."""
        return NotConnected(self.cfg["name"])

    def live_ready(self):
        return False, "no live order route built"
