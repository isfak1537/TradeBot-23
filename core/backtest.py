import json
import os
from datetime import date

import pandas as pd

from core import events
from core.book import Book
from core.config import path


def pick_universe(data, dates, n, select_days):
    window = set(dates[:select_days])
    scores = []
    for s, df in data.items():
        w = df[df["date"].isin(window)]
        if len(w) >= select_days * 0.8:
            scores.append((float((w["close"] * w["volume"]).mean()), s))
    scores.sort(reverse=True)
    return [s for _, s in scores[:n]]


def simulate(cfg, plugin, strategy, data, universe, dates, found=()):
    """found: the bonus events. Signals see adjusted prices; the book fills at the real ones."""
    frames = {s: strategy.prepare(events.adjust(data[s], found, s)).set_index("date") for s in universe}
    prices = {s: events.trading_days(data[s], found, s).set_index("date") for s in universe}
    book = Book(cfg, plugin, events=found)
    trades, curve = [], []
    for d in dates:
        bars = {s: prices[s].loc[d] for s in universe if d in prices[s].index}
        _, t, ev = book.step(d, bars, frames, universe, strategy)
        trades += t
        curve.append((d, book.equity_prev))
        for e in ev:
            if e.startswith("KILL"):
                print(f"{d}: {e}")
    return pd.DataFrame(trades, columns=["symbol", "entry", "exit", "entry_px", "exit_px", "ret", "reason"]), pd.DataFrame(curve, columns=["date", "equity"])


def seg_stats(t, curve):
    r = t["ret"] if not t.empty else pd.Series(dtype=float)
    loss = -r[r < 0].sum()
    pf = float(r[r > 0].sum() / loss) if loss > 0 else (float("inf") if len(r) else 0.0)
    eq = curve["equity"]
    profit = float(eq.iloc[-1] / eq.iloc[0] - 1) if len(eq) > 1 else 0.0
    dd = float((eq / eq.cummax() - 1).min()) if len(eq) else 0.0
    return {"trades": int(len(r)), "win%": round(float((r > 0).mean()) * 100, 1) if len(r) else 0.0, "pf": round(pf, 2),
            "profit%": round(profit * 100, 2), "maxdd%": round(dd * 100, 2)}


def buy_hold(data, universe, fee, d0, d1):
    rets = []
    for s in universe:
        df = data[s]
        a, b = df[df["date"] >= d0].head(1), df[df["date"] <= d1].tail(1)
        if len(a) and len(b):
            rets.append(float(b["close"].iloc[0]) * (1 - fee) / (float(a["open"].iloc[0]) * (1 + fee)) - 1)
    return round(sum(rets) / len(rets) * 100, 2) if rets else 0.0


def run(cfg, plugin, strategy, h, records):
    data = plugin.load_history(cfg["history_start"], date.today().isoformat())
    if not data:
        raise SystemExit("No data loaded")
    dates = sorted({d for df in data.values() for d in df["date"]})
    sd = cfg["select_days"]
    if len(dates) < sd + 120:
        raise SystemExit("Not enough history")
    universe = pick_universe(data, dates, cfg["universe_size"], sd)
    test_dates = dates[sd:]
    found = events.bonuses(records, cfg["name"])
    trades, curve = simulate(cfg, plugin, strategy, data, universe, test_dates, found)
    held = {s: events.adjust(df, found, s) for s, df in data.items()}  # holding a share through a bonus loses nothing
    cutoff = test_dates[int(len(test_dates) * cfg["split"])]
    t_in = trades[trades["exit"] < cutoff]
    t_out = trades[trades["exit"] >= cutoff]
    c_in = curve[curve["date"] < cutoff]
    c_out = pd.concat([c_in.tail(1), curve[curve["date"] >= cutoff]])
    fee = cfg["fee"]
    s = {
        "market": cfg["name"], "strategy": strategy.name, "strategy_hash": h,
        "select_window": [dates[0], dates[sd - 1]], "test_period": [test_dates[0], test_dates[-1]], "unseen_from": cutoff,
        "universe": universe,
        "whole": seg_stats(trades, curve), "in_sample": seg_stats(t_in, c_in), "out_of_sample": seg_stats(t_out, c_out),
        "hold_whole%": buy_hold(held, universe, fee, test_dates[0], test_dates[-1]),
        "hold_in%": buy_hold(held, universe, fee, test_dates[0], c_in["date"].iloc[-1]),
        "hold_out%": buy_hold(held, universe, fee, cutoff, test_dates[-1]),
    }
    i, o = s["in_sample"], s["out_of_sample"]
    s["gate1"] = i["trades"] >= 30 and i["pf"] > 1.3 and i["maxdd%"] > -20 and i["profit%"] > 0
    s["gate2"] = o["trades"] > 0 and o["pf"] > 1 and o["profit%"] > 0
    s["gate3"] = o["profit%"] > s["hold_out%"]
    practice = getattr(strategy, "practice", False)
    s["passed"] = bool(s["gate1"] and s["gate2"] and s["gate3"]) and not practice
    notes = [plugin.backtest_note, "Practice strategy: its backtest never counts as passed." if practice else None]
    if any(notes):
        s["note"] = " ".join(n for n in notes if n)
    out = path("records", cfg["name"])
    os.makedirs(out, exist_ok=True)
    trades.to_csv(os.path.join(out, "backtest_trades.csv"), index=False)
    curve.to_csv(os.path.join(out, "backtest_equity.csv"), index=False)
    with open(os.path.join(out, "universe.json"), "w") as f:
        json.dump(universe, f)
    records.save_report(cfg["name"], strategy.name, h, s["passed"], s)
    return s


def print_report(s):
    print(f"Market {s['market']} · strategy {s['strategy']} ({s['strategy_hash']})")
    print(f"Universe chosen from {s['select_window'][0]} to {s['select_window'][1]} only: {', '.join(s['universe'])}")
    print(f"Test period {s['test_period'][0]} to {s['test_period'][1]}, unseen part from {s['unseen_from']}")
    print("Whole period :", s["whole"], "| hold:", s["hold_whole%"], "%")
    print("In-sample    :", s["in_sample"], "| hold:", s["hold_in%"], "%")
    print("Out-of-sample:", s["out_of_sample"], "| hold:", s["hold_out%"], "%")
    print("Gate 1, in-sample (>=30 trades, PF>1.3, DD<20%, profit>0):", "PASS" if s["gate1"] else "FAIL")
    print("Gate 2, unseen (PF>1, profit>0):", "PASS" if s["gate2"] else "FAIL")
    print("Gate 3, unseen beats holding:", "PASS" if s["gate3"] else "FAIL")
    print("RESULT:", "PASS" if s["passed"] else "FAIL")
    if "note" in s:
        print("Note:", s["note"])
