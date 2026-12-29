"""Which news counts, the decision rule, and the steps that use them (task L7). Claude only reports: the rule here
decides, and no code reads a suggestion. A sell is never blocked."""
import re
import unicodedata
from datetime import date, datetime, time, timedelta, timezone
from urllib.parse import urlsplit

from core import gate, news_client, notify
from core.config import _load
from core.records import BOOK_MODES, NEWS_DIRECTIONS, NEWS_EVENTS, SEVERE_EVENTS, STANCES

DAYS = 7  # older news does not count
RANK = {"buy": 0, "warn": 1, "block": 2}
NOT_CHECKED = "News was not checked"
NO_CALLS = "News: not checked, no API key or no allowed sites for this market"


def connect(market):
    return news_client.connect(_load("news.json"), market)


# ---- what counts


def allowed_url(url, domains):
    """https, on an allowed host or its subdomain. A browser may read an odd URL differently, so odd ones are refused."""
    try:
        parts = urlsplit(url)
        host, port = parts.hostname or "", parts.port
    except (ValueError, TypeError, AttributeError):
        return False
    return (parts.scheme == "https" and parts.username is None and port in (None, 443)
            and re.fullmatch(r"[a-z0-9.-]+", host) is not None and "\\" not in url
            and any(host == d or host.endswith("." + d) for d in domains))


def _age(published, today):
    """Days, or None when it is not a date written as 2026-12-14."""
    if not isinstance(published, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", published):
        return None
    try:
        return (date.fromisoformat(today) - date.fromisoformat(published)).days
    except ValueError:
        return None


def _fresh(published, today):
    age = _age(published, today)
    return age is not None and 0 <= age <= DAYS


def _old_page(page_age, today):
    """True when the search result itself shows a date that is too old. Its form is not fixed, so others are ignored."""
    try:
        shown = datetime.strptime(page_age, "%B %d, %Y").date()
    except (ValueError, TypeError):
        return False
    return (date.fromisoformat(today) - shown).days > DAYS


def _clean(headline):
    """One line without control characters; PostgreSQL refuses a NUL, and a page must not be able to stop a run."""
    if not isinstance(headline, str):
        return ""
    return " ".join("".join(c for c in headline if c.isprintable() or c.isspace()).split())[:300]


def usable(items, results, domains, today):
    """(the items that count, how many were dropped). results is {url of a real search result: its page date}."""
    kept = []
    for i in items:
        ok = (isinstance(i, dict) and isinstance(i.get("url"), str) and i["url"] in results
              and allowed_url(i["url"], domains)
              and i.get("event") in NEWS_EVENTS and i.get("direction") in NEWS_DIRECTIONS and _clean(i.get("headline"))
              and _fresh(i.get("published"), today) and not _old_page(results[i["url"]], today))
        if ok:
            kept.append(dict({k: i[k] for k in ("event", "direction", "url", "published")},
                             headline=_clean(i["headline"])))
    return kept, len(items) - len(kept)


def _nfc(text):
    """Some Bangla letters can be written as one character or as two. Both become the same form."""
    return unicodedata.normalize("NFC", text)


# Words that drop a suggestion, all in this one place. A list like this cannot catch everything.
# Matched at the start of a word, so that the endings of a verb are caught too.
BANNED_STARTS = [_nfc(w) for w in (
    # a forecast
    "বাড়ব", "বাড়তে", "বাড়বে", "কমবে", "কমতে", "কমে যা", "পড়বে", "পড়তে", "পড়ে যা", "উঠবে", "উঠতে", "নামবে", "নামতে",
    "সম্ভাবনা", "পূর্বাভাস", "আশা কর",
    # a promise
    "নিশ্চিত", "গ্যারান্টি", "গ্যারান্টী", "অবশ্যই", "লাভ হবে", "লাভবান", "ঝুঁকি নেই",
    # an order to buy, sell or hold
    "কিনুন", "কিনে", "কিনবেন", "কেনা উচিত", "বেচুন", "বেচে", "বেচবেন", "বিক্রি কর", "ধরে রাখ", "বিনিয়োগ কর",
    "খরচ কর", "buy", "sell", "hold", "profit", "guarantee", "double",
)]
# A number written as a word: the whole word, or the word with one of these endings. "একটি" means "a" and stays.
NUMBER_ENDINGS = ("", "টি", "টা", "টির", "টার", "টিই", "শ", "শো", "শত", "গুণ", "গুন", "ই", "ও", "র", "ের", "এর")
NUMBER_WORDS = {_nfc(w) for w in """
    শূন্য দুই তিন চার পাঁচ ছয় সাত আট দশ এগারো বারো তেরো চৌদ্দ পনেরো ষোল সতেরো আঠারো উনিশ বিশ কুড়ি
    একুশ বাইশ তেইশ চব্বিশ পঁচিশ ছাব্বিশ সাতাশ আটাশ ঊনত্রিশ ত্রিশ
    একত্রিশ বত্রিশ তেত্রিশ চৌত্রিশ পঁয়ত্রিশ ছত্রিশ সাঁইত্রিশ আটত্রিশ ঊনচল্লিশ চল্লিশ
    একচল্লিশ বিয়াল্লিশ তেতাল্লিশ চুয়াল্লিশ পঁয়তাল্লিশ ছেচল্লিশ সাতচল্লিশ আটচল্লিশ ঊনপঞ্চাশ পঞ্চাশ
    একান্ন বায়ান্ন তিপ্পান্ন চুয়ান্ন পঞ্চান্ন ছাপ্পান্ন সাতান্ন আটান্ন ঊনষাট ষাট
    একষট্টি বাষট্টি তেষট্টি চৌষট্টি পঁয়ষট্টি ছেষট্টি সাতষট্টি আটষট্টি ঊনসত্তর সত্তর
    একাত্তর বাহাত্তর তিয়াত্তর চুয়াত্তর পঁচাত্তর ছিয়াত্তর সাতাত্তর আটাত্তর ঊনআশি আশি
    একাশি বিরাশি তিরাশি চুরাশি পঁচাশি ছিয়াশি সাতাশি আটাশি ঊননব্বই নব্বই
    একানব্বই বিরানব্বই তিরানব্বই চুরানব্বই পঁচানব্বই ছিয়ানব্বই সাতানব্বই আটানব্বই নিরানব্বই
    একশ একশো শত হাজার লাখ লক্ষ কোটি মিলিয়ন বিলিয়ন অর্ধেক দ্বিগুণ দ্বিগুন তিনগুণ চারগুণ বহুগুণ শতাংশ শতভাগ
    """.split()} | {_nfc("নয়টি"), _nfc("নয়টা")}  # "নয়" alone also means "is not"
ONE = _nfc("এক")  # only alone


def _banned(text):
    words = re.findall("[\u0980-\u09ff]+|[a-z]+", _nfc(text).lower())
    joined = " " + " ".join(words)
    return (any(" " + start in joined for start in BANNED_STARTS)
            or any(w == ONE or (w.startswith(n) and w[len(n):] in NUMBER_ENDINGS) for w in words for n in NUMBER_WORDS))


def good_suggestion(s, links):
    """At most two short Bangla sentences that name saved links only, with no number, no word for money, and none of
    the words above, so that no price forecast, promise, order or amount passes."""
    text, urls = s.get("text"), s.get("urls")
    return (s.get("stance") in STANCES and isinstance(text, str) and len(text) <= 300 and text.isprintable()
            and re.search("[\u0980-\u09ff]", text) is not None
            and re.search(r"\d|%|৳|টাকা|taka|BDT", text, re.IGNORECASE) is None and not _banned(text)
            and 0 < len([p for p in re.split("[।!?.]+", text) if p.strip()]) <= 2
            and isinstance(urls, list) and bool(urls) and all(isinstance(u, str) and u in links for u in urls))


# ---- the rule


def _severity(item):
    if item["direction"] != "bad":
        return 0
    return 2 if item["event"] in SEVERE_EVENTS else 1


def decide(cfg, side, mode, checked, items):
    """(news_result, news_reason). items is the news of this share only: news of the whole market never blocks.
    Saved bad news counts also when today's check failed."""
    worst = max(items, key=_severity, default=None)
    level = _severity(worst) if worst else 0
    reason = worst["headline"] if level else (None if checked else NOT_CHECKED)
    if side == "SELL":
        return "sell", reason
    result = ("buy", "warn", "block")[level]
    if not checked:
        unchecked = "warn" if mode == "paper" else cfg.get("news_unchecked", "block")
        result = max(result, unchecked if unchecked in RANK else "block", key=RANK.get)
    return result, reason


# ---- asking


class Findings:
    """What one news step brought back. It is filled outside any transaction and saved later."""

    def __init__(self, claude, today):
        self.claude, self.today = claude, today
        self.found = {}  # subject that was checked -> its items; None is the whole market
        self.unchecked, self.dropped, self.suggestions = [], 0, {}

    def lines(self):
        if self.claude is None:
            return [NO_CALLS]
        u = self.claude.usage()
        out = [f"News: {u['calls']} calls, {u['searches']} searches, {u['input_tokens']} input tokens, "
               f"{u['output_tokens']} output tokens"]
        shares = len([s for s in self.unchecked if s is not None])
        parts = ([f"{shares} shares"] if shares else []) + (["the whole market"] if None in self.unchecked else [])
        if parts:
            out.append(f"News not checked: {' and '.join(parts)}")
        if self.claude.stopped:
            out.append(f"News calls ended early: {self.claude.stopped}")
        if self.dropped:
            out.append(f"News items dropped (link, site or date): {self.dropped}")
        return out


def saved_news(records, market, symbol, domains, today):
    """The saved items that still count."""
    since = (date.fromisoformat(today) - timedelta(days=DAYS)).isoformat()
    return [n for n in records.recent_news(market, symbol, since)
            if _fresh(n["published"], today) and (domains is None or allowed_url(n["url"], domains))]


def gather(claude, records, market, buys, held, today):
    """Ask: new buys first, then held shares, then the whole market, then one call for all suggestions."""
    f = Findings(claude, today)
    if claude is None:
        return f
    symbols = list(dict.fromkeys(list(buys) + list(held)))
    for subject in symbols + [None]:
        try:
            items, results = claude.news(subject or news_client.MARKET, market, today)
        except news_client.NotChecked:
            f.unchecked.append(subject)
            continue
        f.found[subject], dropped = usable(items, results, claude.domains, today)
        f.dropped += dropped
    if f.dropped:
        print(f"[{market.upper()}] {f.dropped} news items dropped: link, site or date")

    def known(symbol):
        return f.found.get(symbol, []) + [{k: n[k] for k in ("headline", "event", "direction", "url", "published")}
                                          for n in saved_news(records, market, symbol, claude.domains, today)]

    asked = []
    for symbol in symbols:
        news = list({n["url"]: n for n in known(symbol) + known(None)}.values())
        if news:
            asked.append({"symbol": symbol, "news": news})
    if asked:
        try:
            answers = claude.suggest(asked)
        except news_client.NotChecked:
            answers = []
        links = {a["symbol"]: {n["url"] for n in a["news"]} for a in asked}
        f.suggestions = {s["symbol"]: s for s in answers
                         if isinstance(s, dict) and isinstance(s.get("symbol"), str) and s["symbol"] in links
                         and good_suggestion(s, links[s["symbol"]])}
    return f


# ---- saving. Call these inside the transaction that saves the books.


def save_found(records, market, findings, now):
    for symbol, items in findings.found.items():
        for i in items:
            records.save_news(market, symbol, i, now)


def mark(records, cfg, findings, row, mode):
    """Put the news result on a row that is not saved yet. Returns the ids of the news behind it."""
    market, symbol, today = cfg["name"], row["symbol"], findings.today
    domains = findings.claude.domains if findings.claude else None
    checked = symbol in findings.found
    share = saved_news(records, market, symbol, domains, today)
    row["news_result"], row["news_reason"] = decide(cfg, row["side"], mode, checked, share)
    row["news_checked"] = checked
    return [n["id"] for n in share + saved_news(records, market, None, domains, today)]


def blocked_message(box, symbol, signal_id):
    box.add("warning", "সতর্কতা", f"খারাপ খবরের জন্য {symbol} কেনার order আটকানো হলো। App খুলে দেখুন।", signal_id=signal_id)


def stricter(records, box, row, new, news_ids):
    """A saved row takes the new result, with its reason and decision, only when that is stricter. row is the saved row;
    new holds news_result, news_reason and news_checked. Returns the saved row as it now is."""
    if RANK.get(new["news_result"], 0) <= RANK.get(row["news_result"], 0):
        return row
    records.set_news(row["id"], new["news_result"], new["news_reason"], new["news_checked"])
    records.put_decision(row["id"], new["news_result"], new["news_reason"], news_ids)
    if new["news_result"] == "block":
        blocked_message(box, row["symbol"], row["id"])
    return dict(row, **new)


def save_suggestions(records, market, findings, rows, held):
    for symbol, s in findings.suggestions.items():
        for signal_id in [r["id"] for r in rows if r["symbol"] == symbol] + ([None] if symbol in held else []):
            records.add_suggestion(market, symbol, signal_id, s["stance"], s["text"], s["urls"])


# ---- run.py news <market>


def recheck(cfg, appr, plugin, strategy, h, records, claude, now=None):
    """Check waiting buys and held shares again. A result only gets stricter. Returns the printed report."""
    run_id = records.start_run("news", cfg["name"])
    try:
        text = _recheck(cfg, appr, plugin, strategy, h, records, claude, now)
    except BaseException as e:
        records.finish_run(run_id, False, f"খবর দেখা হয়নি ({type(e).__name__})")
        raise
    records.finish_run(run_id, True)
    return text


def _recheck(cfg, appr, plugin, strategy, h, records, claude, now):
    market = cfg["name"]
    head = f"[{market.upper()}] News check"
    mode, _ = gate.resolve_mode(cfg, appr, records, strategy.name, h, plugin)
    if mode == "off":
        notify.show(f"{head}: mode is off; nothing to do")
        return f"{head}: mode is off; nothing to do"
    book_name = "real" if mode in ("alert", "live") else "paper"
    opens = time.fromisoformat(cfg["opens"]) if "opens" in cfg else None

    def clock():  # read at each use: the news step and the wait for the market lock may pass the opening
        return now or datetime.now(timezone.utc)

    started = clock()
    today = notify.local_time(cfg, started).date().isoformat()

    def open_buys():
        """Buys that news can still stop. In paper the book fills at the open, so later news would be hindsight."""
        local = notify.local_time(cfg, clock())
        day = local.date().isoformat()
        rows = records.open_buys(market, BOOK_MODES[book_name], day)
        if mode != "paper" or plugin.has_broker:  # an order at a broker can still be cancelled
            return rows
        return [r for r in rows if r["trade_date"] > day or (opens is not None and local.time() < opens.replace(tzinfo=None))]

    def held_shares():
        return list((records.get_state(market, book_name) or {}).get("positions", {}))

    def stop_is_on():
        flag = records.flags(market)
        return bool(flag and flag["stopped"])

    box = notify.Outbox(records, cfg, paper=mode == "paper")
    if stop_is_on():
        notify.show(f"{head}: Stop is on; no news check")
        return f"{head}: Stop is on; no news check"
    findings = gather(claude, records, market, [r["symbol"] for r in open_buys()], held_shares(), today)
    lines = [f"{head} · mode {mode.upper()}"] + findings.lines()
    records.lock_market(market, wait=True)  # an execute, a daily run or a repair finishes first
    try:
        text = _apply(cfg, records, claude, findings, lines, box, mode, book_name, today, started, open_buys, held_shares,
                      plugin)
    finally:
        records.unlock_market(market)
    box.flush()
    return text


def _apply(cfg, records, claude, findings, lines, box, mode, book_name, today, now, open_buys, held_shares, plugin):
    """Save what the news changes, in one transaction. Returns the report."""
    market = cfg["name"]
    with records.transaction():
        records.lock_book(market)  # a daily run of this market waits, or this waits for it
        records.lock_flags()
        save_found(records, market, findings, now)
        rows, blocked = open_buys(), []
        domains = claude.domains if claude else None
        for row in rows:
            symbol = row["symbol"]
            share = saved_news(records, market, symbol, domains, today)
            result, reason = decide(cfg, "BUY", mode, True, share)  # saved news only: a failed check changes nothing
            if row["state"] == "placed" and not plugin.has_broker:  # with a broker the executor cancels it
                body = f"{symbol} নিয়ে খারাপ খবর এসেছে। আপনি এর কেনার order দিয়েছেন। App খুলে খবরটি দেখুন।"
                if result == "block" and not records.sent_today(market, "warning", body):
                    box.add("warning", "সতর্কতা", body, signal_id=row["id"])
                    lines.append(f"  BUY {symbol} is already placed: {reason}")
                continue
            new = {"news_result": result, "news_reason": reason,
                   "news_checked": row["news_checked"] or symbol in findings.found}
            ids = [n["id"] for n in share + saved_news(records, market, None, domains, today)]
            now_row = stricter(records, box, row, new, ids)
            if now_row is row:
                continue
            lines.append(f"  BUY {symbol}: {row['news_result']} -> {result}: {reason}")
            if result == "block":
                blocked.append(symbol)
        state = records.get_state(market, book_name)
        if state and blocked:
            state["pending"] = [o for o in state["pending"] if not (o["side"] == "BUY" and o["sym"] in blocked)]
            records.put_state(market, state, book_name)
        save_suggestions(records, market, findings, rows, held_shares())
        text = "\n".join(lines)
        box.report(text, "খবর যাচাই")
    return text
