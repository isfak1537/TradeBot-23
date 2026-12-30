"""The price cache holds the full history that the backtest reads. A short load must leave it alone."""
import os
import shutil
import sys
import tempfile
import types
import unittest
from unittest import mock

import pandas as pd

from core import config
from plugins.local_bd import LocalBD

DAYS = [d.strftime("%Y-%m-%d") for d in pd.bdate_range("2026-01-01", "2026-12-18")]
FIRST, SHORT, LAST = DAYS[0], DAYS[-20], DAYS[-1]
MARKETS = ("dse", "cse")  # two sources, two paths in the plug-in


def prices(start, end):
    days = [d for d in DAYS if start <= d <= end]
    return pd.DataFrame({"date": days, "open": 10.0, "high": 11.0, "low": 9.0, "close": 10.5, "volume": 1000})


class FakeCSE:
    """stocksurferbd.PriceData, with its column names."""

    def __init__(self, cache_dir=None):
        pass

    def get_price_history_df(self, symbol, market="DSE", start_date=None, end_date=None):
        return prices(start_date, end_date).rename(columns={"date": "DATE", "open": "OPENP", "high": "HIGH",
                                                            "low": "LOW", "close": "CLOSEP", "volume": "VOLUME"})


class PriceCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp)
        source = {"bdshare": types.SimpleNamespace(get_basic_historical_data=lambda start, end, sym: prices(start, end)),
                  "stocksurferbd": types.SimpleNamespace(PriceData=FakeCSE)}
        for patch in (mock.patch.dict(sys.modules, source), mock.patch("time.sleep")):
            patch.start()
            self.addCleanup(patch.stop)

    def make(self, market):
        folder = os.path.join(self.tmp, market)
        return LocalBD(dict(config.market(market), cache_dir=folder)), os.path.join(folder, "GP.csv")

    def load(self, plugin, start, **kw):
        return plugin.load_history(start, LAST, symbols=["GP"], **kw)["GP"]

    def test_short_load_leaves_the_full_history_in_the_cache(self):
        for market in MARKETS:
            with self.subTest(market):
                plugin, _ = self.make(market)
                self.assertEqual(len(self.load(plugin, FIRST)), len(DAYS))
                short = self.load(plugin, SHORT, use_cache=False)
                self.assertEqual(list(short["date"]), DAYS[-20:])  # from the source, not from the cache
                self.assertEqual(len(self.load(plugin, FIRST)), len(DAYS))

    def test_short_load_creates_no_file(self):
        for market in MARKETS:
            with self.subTest(market):
                plugin, file = self.make(market)
                self.load(plugin, SHORT, use_cache=False)
                self.assertFalse(os.path.exists(file))

    def test_backtest_load_creates_the_file_and_reads_it_next_time(self):
        for market in MARKETS:
            with self.subTest(market):
                plugin, file = self.make(market)
                self.load(plugin, FIRST)
                self.assertEqual(len(pd.read_csv(file)), len(DAYS))
                self.assertEqual(len(self.load(plugin, SHORT)), len(DAYS))  # the source is not asked again
