import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def path(*parts):
    p = os.path.join(*parts)
    return p if os.path.isabs(p) else os.path.normpath(os.path.join(ROOT, p))


def _load(name):
    with open(path("config", name)) as f:
        return json.load(f)


def market(name):
    cfg = _load("markets.json")
    if name not in cfg or name.startswith("_"):
        raise SystemExit(f"Unknown market '{name}'. Known: {', '.join(k for k in cfg if not k.startswith('_'))}")
    m = dict(cfg[name])
    m["name"] = name
    return m


def markets():
    return [k for k in _load("markets.json") if not k.startswith("_")]


def approvals(name):
    return dict(_load("approvals.json").get(name, {}))
