from datetime import date

from core.broker import NotConnected


class MarketPlugin:
    supports_alert = False

    def __init__(self, cfg):
        self.cfg = cfg

    def symbols(self):
        raise NotImplementedError

    def load_history(self, start, end, symbols=None, use_cache=True):
        raise NotImplementedError

    def today(self, now):
        """The market's date of a run at the time `now`. Without its own calendar, the date of this computer."""
        return date.today().isoformat()

    def counted_day(self, today):
        """The price date that counts as a paper day in a run on `today`."""
        return today

    def settle_days(self, date_str):
        return 0

    def locked(self, row, prev_close, side):
        return False

    def broker(self):
        """The broker that takes this market's orders. None is built yet."""
        return NotConnected(self.cfg["name"])

    def live_ready(self):
        return False, "no live order route built"
