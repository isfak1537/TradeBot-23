"""Holdings and cash with the client's answers, for whoever needs them between two runs. It writes nothing."""
from core import events
from core.book import Book
from core.records import BOOK_MODES


def view(cfg, records, book="paper"):
    """{"cash", "funded", "positions"} of a book ("paper" or "real") of the market cfg, or None before its first run.
    Answers that no daily run has taken in yet are included."""
    state = records.get_state(cfg["name"], book)
    if state is None:
        return None
    b = Book(cfg, None, state, confirm=bool(state.get("confirm")), broker=bool(state.get("broker")),
             events=events.bonuses(records, cfg["name"]), arrivals=events.totals(records.arrivals(cfg["name"]), book))
    if b.fed:
        ignore = set(b.kept.get("ignore", [])) | set(b.kept.get("counted", []))
        rows = records.broker_rows if b.broker else records.signal_rows
        b.take([r for r in rows(cfg["name"], BOOK_MODES[book]) if r["id"] not in ignore])
    return {"cash": b.cash, "funded": state.get("funded", cfg.get("start_cash")) if not b.fed else b.funded,
            "positions": b.positions}
