"""Bonus shares of DSE and CSE (task L11): what an event must look like, the file of events, and the earlier prices
adjusted for them. Nothing here reads or writes the database. A wrong value is refused, never guessed."""
import json
import math
import re
from datetime import date

from core.config import path

MARKETS = ("dse", "cse")  # US shares get theirs from the broker, and crypto has none
FIELDS = ("market", "symbol", "kind", "percent", "first_day", "credit_date", "link")
NOT_BUILT = ("cash", "rights", "split")


class Refused(ValueError):
    pass


def _day(raw, name):
    value = raw.get(name)
    try:
        if date.fromisoformat(value).isoformat() == value:
            return value
    except (TypeError, ValueError):
        pass
    raise Refused(f"{name} must be a date written as YYYY-MM-DD, not {value!r}")


def check(raw):
    """One event as the lead writes it -> the event as it is stored. The percent is the one in the DSE news (12.5),
    stored as a ratio (0.125). Names that start with "_" are notes."""
    if not isinstance(raw, dict):
        raise Refused("an event must be an object")
    unknown = sorted(k for k in raw if k not in FIELDS and not k.startswith("_"))
    if unknown:
        raise Refused(f"unknown name: {', '.join(unknown)}")
    market, symbol, kind = raw.get("market"), raw.get("symbol"), raw.get("kind")
    if market not in MARKETS:
        raise Refused(f"events are for dse and cse only, not {market!r}")
    if not isinstance(symbol, str) or not re.fullmatch(r"[A-Z0-9&()\-]+", symbol):
        raise Refused(f"symbol must be the trading code in capital letters, not {symbol!r}")
    if kind in NOT_BUILT:
        raise Refused(f"{symbol}: {kind} is not built. Nothing was recorded for it")
    if kind not in ("bonus", "none"):
        raise Refused(f"kind must be bonus (or none, to say there is no event), not {kind!r}")
    out = {"market": market, "symbol": symbol, "kind": kind, "ratio": None, "first_day": _day(raw, "first_day"),
           "credit_date": None, "link": raw.get("link")}
    if kind == "none":
        for name in ("percent", "credit_date"):
            if raw.get(name) is not None:
                raise Refused(f"{symbol}: {name} belongs to a bonus only")
    else:
        percent = raw.get("percent")
        if type(percent) not in (int, float) or not math.isfinite(percent) or not 0 < percent <= 100:
            raise Refused(f"{symbol}: percent must be a number above 0 and at most 100, as in the DSE news, not {percent!r}")
        out["ratio"] = percent / 100
        if raw.get("credit_date") is not None:
            out["credit_date"] = _day(raw, "credit_date")
            if out["credit_date"] < out["first_day"]:
                raise Refused(f"{symbol}: credit_date is before first_day")
    if kind == "bonus" or out["link"] is not None:
        if not isinstance(out["link"], str) or not out["link"].startswith("https://"):
            raise Refused(f"{symbol}: link must be the https:// address of the DSE news")
    return out


def _object(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise Refused("a name is written twice in one object")
    return out


def load(file=None):
    """The events of a file {"events": [...]}, all checked. One bad event refuses the whole file."""
    file = file or path("config", "events.json")
    try:
        with open(file, encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_object)
    except OSError:
        raise Refused(f"{file}: the file cannot be read") from None
    except Refused as e:
        raise Refused(f"{file}: {e}") from None
    except ValueError as e:  # also a file that is not UTF-8
        raise Refused(f"{file}: the file is not valid JSON ({e})") from None
    if not isinstance(data, dict) or not isinstance(data.get("events"), list):
        raise Refused(f'{file}: it must be one object with a list "events"')
    out, seen = [], set()
    for n, raw in enumerate(data["events"], 1):
        try:
            event = check(raw)
        except Refused as e:
            raise Refused(f"{file}: event {n}: {e}") from None
        key = (event["market"], event["symbol"], event["first_day"], event["kind"])
        if key in seen:
            raise Refused(f"{file}: event {n}: {event['symbol']} {event['first_day']} is in the file twice")
        seen.add(key)
        out.append(event)
    return out


def adjust(df, found, symbol):
    """The prices of one share as signals and backtests must see them: before the first day of a bonus, prices are
    divided by 1 + ratio and volume is multiplied by it. `found` holds the events of one market that are not cancelled.
    Orders, fills and price limits use the real prices. The input is not changed; without an event it comes back as it is."""
    mine = [e for e in found if e["symbol"] == symbol and e["kind"] == "bonus"]
    if not mine:
        return df
    out = df.copy()
    columns = ["open", "high", "low", "close", "volume"]
    out[columns] = out[columns].astype(float)
    for e in mine:
        if e["market"] == "cse":
            # CSE may list the record date itself with the new price and no trade. It is not a day of trading.
            earlier = out.index[out["date"] < e["first_day"]]
            if len(earlier) and out.at[earlier[-1], "volume"] == 0:
                out = out.drop(earlier[-1])
        before = out["date"] < e["first_day"]
        out.loc[before, ["open", "high", "low", "close"]] /= 1 + e["ratio"]
        out.loc[before, "volume"] *= 1 + e["ratio"]
    return out.reset_index(drop=True)
