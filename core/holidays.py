"""The closed days of DSE and CSE, from config/holidays.json, which the lead may edit by hand. Other markets have their
own calendar or never close. A file that cannot be trusted stops the run."""
import json
import re
from datetime import date

from core.config import path

PLUGIN = "local_bd"  # the markets that read the file
FILE = "config/holidays.json"


def _stop(why):
    raise SystemExit(f"{FILE}: {why}. Correct the file and run again.")


def _object(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        twice = sorted({k for k, _ in pairs if sum(k == other for other, _ in pairs) > 1})
        _stop(f"written twice: {', '.join(twice)}")
    return out


def _read():
    """{market: {year: {date: why}}}. Names that start with "_" are notes."""
    try:
        with open(path("config", "holidays.json"), encoding="utf-8-sig") as f:
            data = json.load(f, object_pairs_hook=_object)
    except OSError:
        _stop("the file cannot be read")
    except ValueError as e:  # also a file that is not UTF-8
        _stop(f"the file is not valid JSON ({e})")
    if not isinstance(data, dict):
        _stop("it must be one object")
    out = {}
    for market, years in data.items():
        if market.startswith("_"):
            continue
        if not isinstance(years, dict):
            _stop(f"{market} must be an object of years")
        out[market] = {}
        for year, days in years.items():
            if year.startswith("_"):
                continue
            if not re.fullmatch(r"\d{4}", year) or not isinstance(days, dict):
                _stop(f'{market}: "{year}" must be a year with one "date": "why" line per closed day')
            for day, why in days.items():
                try:
                    good = date.fromisoformat(day).isoformat() == day
                except ValueError:
                    good = False
                if not good:
                    _stop(f'{market} {year}: "{day}" is not a date written as YYYY-MM-DD')
                if day[:4] != year:
                    _stop(f"{market} {year}: {day} belongs to another year")
                if not isinstance(why, str) or not why.strip():
                    _stop(f"{market} {day}: say why it is closed")
            out[market][year] = days
    return out


def _years(cfg):
    """The lists of this market, or None when it does not read the file."""
    return _read().get(cfg["name"], {}) if cfg.get("plugin") == PLUGIN else None


def closed(cfg):
    """The closed days of the market as ISO dates."""
    return {day for days in (_years(cfg) or {}).values() for day in days}


def has_list(cfg, day):
    """False when the market reads the file and it has no list for the year of `day`."""
    years = _years(cfg)
    return years is None or day[:4] in years
