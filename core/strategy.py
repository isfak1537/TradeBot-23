import hashlib
import importlib
import inspect


class Strategy:
    name = "base"
    practice = False  # a practice strategy never helps to reach alert or live

    def prepare(self, df):
        return df

    def signal(self, df, i, holding):
        return None


def load(name):
    return importlib.import_module(f"strategies.{name}").STRATEGY


def name_for(cfg):
    """The strategy a market runs now. "rehearsal_strategy" only in `paper` with `paper_confirm`."""
    if cfg.get("rehearsal_strategy") and cfg.get("mode") == "paper" and cfg.get("paper_confirm"):
        return cfg["rehearsal_strategy"]
    return cfg.get("strategy", "sma_20_50")


def is_practice(name):
    try:
        return bool(getattr(load(name), "practice", False))
    except ModuleNotFoundError as e:
        if e.name != f"strategies.{name}":
            raise
        return False  # no such strategy: no run could have used it


def code_hash(name):
    src = inspect.getsourcefile(importlib.import_module(f"strategies.{name}"))
    with open(src, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]
