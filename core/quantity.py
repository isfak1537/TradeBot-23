"""Shares and coins. A market with `qty_decimals` in config/markets.json trades fractions; without it, whole shares.

A quantity is only ever rounded down. Sums go through Decimal, so 0.1 + 0.2 is 0.3 and selling all leaves exactly 0."""
from decimal import ROUND_DOWN, Decimal
from numbers import Integral


def _exact(x):
    """x as a Decimal. Prices come from pandas, so x may be a numpy number: its repr() is not a number."""
    return Decimal(int(x)) if isinstance(x, Integral) else Decimal(repr(float(x)))


def _number(d):
    """int when whole, float otherwise: the same as a number read from the database."""
    return int(d) if d == d.to_integral_value() else float(d)


def add(a, b):
    if isinstance(a, int) and isinstance(b, int):
        return a + b
    return _number(_exact(a) + _exact(b))


def sub(a, b):
    return add(a, -b)


def down(x, decimals):
    """x cut off after this many decimals."""
    return _number(_exact(x).quantize(Decimal(1).scaleb(-decimals), rounding=ROUND_DOWN))


def text(q):
    """A quantity as written for a person: never with an exponent, never rounded."""
    return str(q) if isinstance(q, Integral) else format(_exact(q), "f")
