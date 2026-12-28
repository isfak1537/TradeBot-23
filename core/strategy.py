import hashlib
import importlib
import inspect


class Strategy:
    name = "base"

    def prepare(self, df):
        return df

    def signal(self, df, i, holding):
        return None


def load(name):
    return importlib.import_module(f"strategies.{name}").STRATEGY


def code_hash(name):
    src = inspect.getsourcefile(importlib.import_module(f"strategies.{name}"))
    with open(src, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()[:16]
