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

    def live_ready(self):
        return False, "no live order route built"
