from core.broker import NotConnected


class MarketPlugin:
    supports_alert = False

    def __init__(self, cfg):
        self.cfg = cfg

    def symbols(self):
        raise NotImplementedError

    def load_history(self, start, end, symbols=None, use_cache=True):
        raise NotImplementedError

    def settle_days(self, date_str):
        return 0

    def locked(self, row, prev_close, side):
        return False

    def broker(self):
        """The broker that takes this market's orders. None is built yet."""
        return NotConnected(self.cfg["name"])

    def live_ready(self):
        return False, "no live order route built"
